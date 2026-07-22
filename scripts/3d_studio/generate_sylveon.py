import math
from pathlib import Path

import bpy
from mathutils import Vector


ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = ROOT / "output" / "3d_studio" / "approved"
GLB_PATH = OUTPUT_DIR / "sylveon_stylized.glb"
PREVIEW_PATH = OUTPUT_DIR / "sylveon_stylized_preview.png"

MODEL_OBJECTS = []
MODEL_ROOT = None


def clear_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for data in (bpy.data.meshes, bpy.data.curves, bpy.data.materials, bpy.data.cameras, bpy.data.lights):
        for item in list(data):
            data.remove(item)


def make_material(name, color, roughness=0.62, metallic=0.0):
    material = bpy.data.materials.new(name)
    material.diffuse_color = (*color, 1.0)
    material.use_nodes = True
    shader = material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1.0)
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metallic
    return material


def add_model_object(obj):
    obj.parent = MODEL_ROOT
    MODEL_OBJECTS.append(obj)
    return obj


def smooth_mesh(obj):
    for polygon in obj.data.polygons:
        polygon.use_smooth = True


def apply_modifier(obj, modifier):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.modifier_apply(modifier=modifier.name)


def uv_sphere(name, location, scale, material, rotation=(0.0, 0.0, 0.0), segments=40, rings=24):
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=segments,
        ring_count=rings,
        location=location,
        rotation=rotation,
    )
    obj = bpy.context.object
    obj.name = name
    obj.scale = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(material)
    smooth_mesh(obj)
    return add_model_object(obj)


def make_ear(side, location, rotation, outer_material, inner_material):
    height = 1.38
    width = 0.64
    thickness = 0.15
    outline = [
        (-0.40 * width, 0.0),
        (-0.55 * width, 0.27 * height),
        (-0.31 * width, 0.72 * height),
        (0.0, height),
        (0.31 * width, 0.72 * height),
        (0.55 * width, 0.27 * height),
        (0.40 * width, 0.0),
    ]
    front = [(-thickness / 2, y, z) for y, z in outline]
    back = [(thickness / 2, y, z) for y, z in outline]
    count = len(outline)
    faces = [tuple(reversed(range(count))), tuple(range(count, count * 2))]
    faces.extend((i, (i + 1) % count, (i + 1) % count + count, i + count) for i in range(count))

    mesh = bpy.data.meshes.new(f"Ear.{side}.Mesh")
    mesh.from_pydata(front + back, [], faces)
    mesh.materials.append(outer_material)
    ear = bpy.data.objects.new(f"Ear.{side}", mesh)
    bpy.context.collection.objects.link(ear)
    ear.location = location
    ear.rotation_euler = rotation
    bevel = ear.modifiers.new("Soft ear edges", "BEVEL")
    bevel.width = 0.055
    bevel.segments = 3
    apply_modifier(ear, bevel)
    add_model_object(ear)

    inner_outline = [
        (-0.24 * width, 0.13 * height),
        (-0.29 * width, 0.31 * height),
        (-0.15 * width, 0.66 * height),
        (0.0, 0.84 * height),
        (0.15 * width, 0.66 * height),
        (0.29 * width, 0.31 * height),
        (0.24 * width, 0.13 * height),
    ]
    inset_mesh = bpy.data.meshes.new(f"EarInset.{side}.Mesh")
    inset_mesh.from_pydata([(-thickness / 2 - 0.035, y, z) for y, z in inner_outline], [], [tuple(reversed(range(7)))])
    inset_mesh.materials.append(inner_material)
    inset = bpy.data.objects.new(f"EarInset.{side}", inset_mesh)
    bpy.context.collection.objects.link(inset)
    inset.location = location
    inset.rotation_euler = rotation
    solidify = inset.modifiers.new("Inset thickness", "SOLIDIFY")
    solidify.thickness = 0.025
    inset_bevel = inset.modifiers.new("Inset edge", "BEVEL")
    inset_bevel.width = 0.028
    inset_bevel.segments = 3
    apply_modifier(inset, solidify)
    apply_modifier(inset, inset_bevel)
    add_model_object(inset)


def catmull_rom(points, samples_per_span=5):
    points = [Vector(point) for point in points]
    result = []
    for index in range(len(points) - 1):
        p0 = points[max(0, index - 1)]
        p1 = points[index]
        p2 = points[index + 1]
        p3 = points[min(len(points) - 1, index + 2)]
        for sample in range(samples_per_span):
            t = sample / samples_per_span
            t2 = t * t
            t3 = t2 * t
            result.append(
                0.5
                * (
                    2.0 * p1
                    + (-p0 + p2) * t
                    + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * t2
                    + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * t3
                )
            )
    result.append(points[-1])
    return result


def make_ribbon(name, controls, pink, blue, cream):
    path = catmull_rom(controls, 6)
    view_normal = Vector((-0.65, -0.65, 0.35)).normalized()
    vertices = []
    for index, point in enumerate(path):
        previous = path[max(0, index - 1)]
        following = path[min(len(path) - 1, index + 1)]
        tangent = (following - previous).normalized()
        side = tangent.cross(view_normal).normalized()
        width = 0.145 - 0.025 * (index / (len(path) - 1))
        vertices.extend((point - side * width, point + side * width))

    faces = [(index * 2, index * 2 + 1, index * 2 + 3, index * 2 + 2) for index in range(len(path) - 1)]
    mesh = bpy.data.meshes.new(f"{name}.Mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.materials.append(pink)
    mesh.materials.append(blue)
    mesh.materials.append(cream)
    for index, polygon in enumerate(mesh.polygons):
        progress = index / max(1, len(mesh.polygons) - 1)
        polygon.material_index = 0 if progress < 0.48 else 1 if progress < 0.74 else 2

    ribbon = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(ribbon)
    solidify = ribbon.modifiers.new("Ribbon thickness", "SOLIDIFY")
    solidify.thickness = 0.035
    bevel = ribbon.modifiers.new("Soft ribbon edges", "BEVEL")
    bevel.width = 0.025
    bevel.segments = 3
    apply_modifier(ribbon, solidify)
    apply_modifier(ribbon, bevel)
    smooth_mesh(ribbon)
    return add_model_object(ribbon)


def bezier_points(p0, p1, p2, p3, samples=28):
    p0, p1, p2, p3 = (Vector(point) for point in (p0, p1, p2, p3))
    result = []
    for index in range(samples):
        t = index / (samples - 1)
        s = 1.0 - t
        result.append(s**3 * p0 + 3.0 * s * s * t * p1 + 3.0 * s * t * t * p2 + t**3 * p3)
    return result


def make_poly_curve(name, splines, materials, bevel_depth):
    curve = bpy.data.curves.new(f"{name}.Curve", "CURVE")
    curve.dimensions = "3D"
    curve.resolution_u = 2
    curve.bevel_depth = bevel_depth
    curve.bevel_resolution = 4
    curve.resolution_u = 8
    for material in materials:
        curve.materials.append(material)
    for material_index, points in splines:
        spline = curve.splines.new("POLY")
        spline.points.add(len(points) - 1)
        for index, point in enumerate(points):
            spline.points[index].co = (*point, 1.0)
            spline.points[index].radius = 1.0 - 0.18 * index / max(1, len(points) - 1)
        spline.material_index = material_index
    obj = bpy.data.objects.new(name, curve)
    bpy.context.collection.objects.link(obj)
    return add_model_object(obj)


def build_sylveon():
    global MODEL_ROOT

    cream = make_material("Sylveon White", (0.94, 0.94, 0.97))
    warm_white = make_material("Warm White", (1.0, 0.98, 0.98))
    pink = make_material("Ribbon Pink", (0.93, 0.35, 0.55))
    pale_pink = make_material("Pale Pink", (1.0, 0.62, 0.72))
    cyan = make_material("Feelers Cyan", (0.24, 0.78, 0.91))
    navy = make_material("Eye Navy", (0.035, 0.075, 0.16), roughness=0.36)
    eye_blue = make_material("Eye Blue", (0.19, 0.66, 0.95), roughness=0.3)
    highlight = make_material("Eye Highlight", (1.0, 1.0, 1.0), roughness=0.25)
    mouth = make_material("Mouth", (0.16, 0.06, 0.10), roughness=0.55)

    MODEL_ROOT = bpy.data.objects.new("SylveonStylized", None)
    bpy.context.collection.objects.link(MODEL_ROOT)

    uv_sphere("Body", (0.15, 0.0, 1.45), (1.52, 0.70, 0.78), cream)
    uv_sphere("Chest", (-0.92, -0.01, 1.58), (0.72, 0.66, 0.78), warm_white)
    uv_sphere("Head", (-1.46, 0.0, 2.28), (0.88, 0.74, 0.79), cream)
    uv_sphere("Muzzle.Left", (-2.13, -0.16, 2.16), (0.32, 0.28, 0.24), warm_white)
    uv_sphere("Muzzle.Right", (-2.13, 0.16, 2.16), (0.32, 0.28, 0.24), warm_white)
    uv_sphere("Nose", (-2.39, 0.0, 2.22), (0.10, 0.12, 0.085), pink, segments=32, rings=18)

    make_ear("Left", (-1.52, -0.34, 2.74), (math.radians(13), math.radians(5), 0.0), pale_pink, cyan)
    make_ear("Right", (-1.52, 0.34, 2.74), (math.radians(-13), math.radians(5), 0.0), pale_pink, cyan)
    uv_sphere("ForeheadMark", (-2.20, 0.0, 2.61), (0.045, 0.31, 0.20), pink, segments=32, rings=18)

    for side, y in (("Left", -0.285), ("Right", 0.285)):
        uv_sphere(f"Eye.{side}", (-2.28, y, 2.46), (0.055, 0.14, 0.22), navy, segments=32, rings=20)
        uv_sphere(f"EyeIris.{side}", (-2.33, y - 0.006, 2.435), (0.026, 0.085, 0.13), eye_blue, segments=24, rings=16)
        uv_sphere(f"EyeHighlight.{side}", (-2.36, y - 0.02, 2.515), (0.018, 0.04, 0.05), highlight, segments=20, rings=12)

    left_smile = bezier_points((-2.40, -0.01, 2.15), (-2.43, -0.05, 2.05), (-2.40, -0.17, 2.03), (-2.35, -0.21, 2.08), 14)
    right_smile = bezier_points((-2.40, 0.01, 2.15), (-2.43, 0.05, 2.05), (-2.40, 0.17, 2.03), (-2.35, 0.21, 2.08), 14)
    make_poly_curve("Mouth.Left", [(0, left_smile)], [mouth], 0.018)
    make_poly_curve("Mouth.Right", [(0, right_smile)], [mouth], 0.018)

    legs = (
        ("FrontLeft", -0.72, -0.53, -0.12),
        ("FrontRight", -0.72, 0.53, -0.12),
        ("HindLeft", 0.93, -0.53, 0.11),
        ("HindRight", 0.93, 0.53, 0.11),
    )
    for name, x, y, paw_offset in legs:
        uv_sphere(f"Leg.{name}", (x, y, 0.76), (0.29, 0.28, 0.66), cream)
        uv_sphere(f"Paw.{name}", (x + paw_offset, y - 0.035, 0.24), (0.39, 0.33, 0.23), pale_pink)

    for index, location in enumerate(((-1.03, -0.06, 1.58), (-0.92, -0.30, 1.51), (-0.91, 0.28, 1.51))):
        uv_sphere(f"ChestFluff.{index + 1}", location, (0.34, 0.31, 0.42), warm_white)

    bow_center = (-1.17, -0.72, 1.72)
    uv_sphere("Bow.LeftLoop", (-1.48, -0.70, 1.76), (0.38, 0.12, 0.24), pink, rotation=(0.0, math.radians(-17), 0.0))
    uv_sphere("Bow.RightLoop", (-0.86, -0.70, 1.69), (0.38, 0.12, 0.24), pink, rotation=(0.0, math.radians(17), 0.0))
    uv_sphere("Bow.Center", bow_center, (0.19, 0.15, 0.19), cyan, segments=32, rings=18)

    make_ribbon(
        "RibbonFeeler.Left",
        [
            (-1.14, -0.76, 1.67),
            (-0.82, -0.96, 1.50),
            (-0.27, -1.03, 1.23),
            (0.30, -0.96, 1.04),
            (0.83, -0.84, 1.17),
        ],
        pink,
        cyan,
        warm_white,
    )
    make_ribbon(
        "RibbonFeeler.Right",
        [
            (-1.16, -0.76, 1.73),
            (-1.48, -0.94, 1.56),
            (-1.78, -1.01, 1.34),
            (-1.61, -1.00, 1.13),
            (-1.17, -0.92, 1.16),
        ],
        pink,
        cyan,
        warm_white,
    )

    tail_points = bezier_points(
        (1.43, 0.10, 1.48),
        (1.94, 0.10, 1.60),
        (2.78, -0.10, 2.38),
        (2.12, -0.14, 2.73),
        34,
    )
    split = 24
    make_poly_curve("Tail", [(0, tail_points[: split + 1]), (1, tail_points[split:])], [cream, pink], 0.18)


def convert_model_curves():
    for obj in list(MODEL_OBJECTS):
        if obj.type != "CURVE":
            continue
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.convert(target="MESH")
        smooth_mesh(obj)


def model_bounds(objects):
    corners = [obj.matrix_world @ Vector(corner) for obj in objects if obj.type == "MESH" for corner in obj.bound_box]
    minimum = Vector((min(point.x for point in corners), min(point.y for point in corners), min(point.z for point in corners)))
    maximum = Vector((max(point.x for point in corners), max(point.y for point in corners), max(point.z for point in corners)))
    return minimum, maximum


def validate_anatomy():
    names = {obj.name for obj in MODEL_OBJECTS}
    ears = sorted(name for name in names if name.startswith("Ear."))
    legs = sorted(name for name in names if name.startswith("Leg."))
    tails = sorted(name for name in names if name == "Tail")
    feelers = sorted(name for name in names if name.startswith("RibbonFeeler."))
    assert ears == ["Ear.Left", "Ear.Right"], ears
    assert legs == ["Leg.FrontLeft", "Leg.FrontRight", "Leg.HindLeft", "Leg.HindRight"], legs
    assert tails == ["Tail"], tails
    assert feelers == ["RibbonFeeler.Left", "RibbonFeeler.Right"], feelers
    _, ribbon_maximum = model_bounds([obj for obj in MODEL_OBJECTS if obj.name.startswith("RibbonFeeler.")])
    assert ribbon_maximum.z < 1.95, ribbon_maximum.z


def add_area_light(name, location, energy, color, size, target):
    data = bpy.data.lights.new(name, "AREA")
    data.energy = energy
    data.color = color
    data.shape = "DISK"
    data.size = size
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.location = location
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()
    return obj


def render_preview():
    floor_material = make_material("Preview Floor", (0.78, 0.86, 0.91), roughness=0.88)
    bpy.ops.mesh.primitive_plane_add(size=24, location=(0.0, 0.0, 0.0))
    floor = bpy.context.object
    floor.name = "Preview Floor"
    floor.data.materials.append(floor_material)

    camera_data = bpy.data.cameras.new("Preview Camera")
    camera = bpy.data.objects.new("Preview Camera", camera_data)
    bpy.context.collection.objects.link(camera)
    camera.location = (-9.0, -3.2, 4.2)
    camera.rotation_euler = (Vector((0.0, 0.0, 1.85)) - camera.location).to_track_quat("-Z", "Y").to_euler()
    camera_data.lens = 58
    bpy.context.scene.camera = camera

    add_area_light("Key", (-5.0, -5.5, 7.2), 1250, (1.0, 0.82, 0.79), 5.0, (0.0, 0.0, 1.5))
    add_area_light("Fill", (3.5, -4.0, 4.5), 850, (0.70, 0.86, 1.0), 4.0, (0.0, 0.0, 1.5))
    add_area_light("Rim", (3.5, 4.0, 6.5), 1150, (0.92, 0.75, 1.0), 4.0, (0.0, 0.0, 1.9))

    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = 768
    scene.render.resolution_y = 768
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(PREVIEW_PATH)
    scene.render.film_transparent = False
    scene.render.image_settings.color_mode = "RGBA"
    scene.world.color = (0.06, 0.08, 0.11)
    scene.world.use_nodes = True
    background = scene.world.node_tree.nodes.get("Background")
    background.inputs["Color"].default_value = (0.15, 0.20, 0.29, 1.0)
    background.inputs["Strength"].default_value = 0.5
    bpy.ops.render.render(write_still=True)


def export_glb():
    bpy.ops.object.select_all(action="DESELECT")
    MODEL_ROOT.select_set(True)
    for obj in MODEL_OBJECTS:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = MODEL_ROOT
    bpy.ops.export_scene.gltf(
        filepath=str(GLB_PATH),
        export_format="GLB",
        use_selection=True,
        export_apply=True,
        export_yup=True,
    )


def validate_glb_import():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.import_scene.gltf(filepath=str(GLB_PATH))
    imported = list(bpy.context.scene.objects)
    names = {obj.name for obj in imported}
    assert {"Ear.Left", "Ear.Right", "Tail", "RibbonFeeler.Left", "RibbonFeeler.Right"}.issubset(names), sorted(names)
    assert len([name for name in names if name.startswith("Leg.")]) == 4
    mesh_count = len([obj for obj in imported if obj.type == "MESH"])
    material_names = {slot.material.name for obj in imported if obj.type == "MESH" for slot in obj.material_slots if slot.material}
    assert mesh_count >= 25, mesh_count
    assert len(material_names) >= 7, sorted(material_names)
    assert GLB_PATH.stat().st_size > 100_000
    assert PREVIEW_PATH.stat().st_size > 20_000
    print(f"Validated GLB import: {mesh_count} meshes, {len(material_names)} materials")


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    clear_scene()
    build_sylveon()
    convert_model_curves()
    validate_anatomy()
    render_preview()
    export_glb()
    validate_glb_import()
    print(f"GLB: {GLB_PATH}")
    print(f"Preview: {PREVIEW_PATH}")


if __name__ == "__main__":
    main()
