import hashlib
import json
import math
import os

import torch
import torch.nn.functional as F
from typing_extensions import override

import comfy.model_management
import comfy.utils
import folder_paths
from comfy_api.latest import ComfyExtension, InputImpl, Types, io, ui

_MASK_THRESHOLD = 0.5
_REVIEW_MANIFEST = "3d_studio/review/latest_review_pair.json"


def _bbox_list(bboxes):
    if isinstance(bboxes, str):
        try:
            bboxes = json.loads(bboxes or "[]")
        except json.JSONDecodeError as error:
            raise ValueError("Subject boxes must be valid JSON.") from error
    if isinstance(bboxes, dict):
        return [bboxes]
    if not isinstance(bboxes, list):
        raise ValueError("Subject boxes must be a bounding box or a list of bounding boxes.")
    if len(bboxes) == 1 and isinstance(bboxes[0], list):
        bboxes = bboxes[0]
    if any(not isinstance(bbox, dict) for bbox in bboxes):
        raise ValueError("Subject boxes must belong to one source image.")
    return bboxes


def _mask_bbox(mask, index):
    foreground = mask > _MASK_THRESHOLD
    rows = torch.nonzero(foreground.any(dim=1), as_tuple=True)[0]
    columns = torch.nonzero(foreground.any(dim=0), as_tuple=True)[0]
    if rows.numel() == 0 or columns.numel() == 0:
        raise ValueError(f"Subject mask {index + 1} is empty.")
    top, bottom = rows[0].item(), rows[-1].item()
    left, right = columns[0].item(), columns[-1].item()
    return {"x": left, "y": top, "width": right - left + 1, "height": bottom - top + 1}


def _square_bounds(bbox, padding, image_width, image_height, index):
    raw_x = bbox.get("x", 0)
    raw_y = bbox.get("y", 0)
    raw_width = bbox.get("width", 0)
    raw_height = bbox.get("height", 0)
    if raw_width <= 0 or raw_height <= 0:
        raise ValueError("Every subject box must have a positive width and height.")

    x = math.floor(raw_x)
    y = math.floor(raw_y)
    right = math.ceil(raw_x + raw_width)
    bottom = math.ceil(raw_y + raw_height)

    x = max(x, 0)
    y = max(y, 0)
    right = min(right, image_width)
    bottom = min(bottom, image_height)
    if x >= right or y >= bottom:
        raise ValueError(f"Subject box {index + 1} is outside the source image.")

    width = right - x
    height = bottom - y
    side = max(width, height) + padding * 2
    center_x = x + width / 2
    center_y = y + height / 2
    left = math.floor(center_x - side / 2)
    top = math.floor(center_y - side / 2)
    return left, top, side, x, y, right, bottom


def _resize_review_image(image, width, height):
    image = image[..., :3]
    if image.shape[1:3] == (height, width):
        return image
    method = "area" if image.shape[1] > height or image.shape[2] > width else "bilinear"
    return comfy.utils.common_upscale(image.movedim(-1, 1), width, height, method, "disabled").movedim(1, -1)


def _repeat_single_image_batch(image, batch_size):
    if image.shape[0] not in (1, batch_size):
        raise ValueError(f"Four-view images must have batch size 1 or {batch_size}.")
    return comfy.utils.repeat_to_batch_size(image, batch_size)


def _vertex_normals(vertices, faces):
    normals = torch.zeros_like(vertices)
    if faces.shape[0] == 0:
        return normals
    triangles = vertices[faces.long()]
    face_normals = torch.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0], dim=1)
    for corner in range(3):
        normals.index_add_(0, faces[:, corner].long(), face_normals)
    normals = F.normalize(normals, dim=1, eps=1e-6)
    centered = vertices - (vertices.amin(dim=0) + vertices.amax(dim=0)) * 0.5
    orientation = torch.where((normals * centered).sum() < 0, normals.new_tensor(-1.0), normals.new_tensor(1.0))
    return normals * orientation


def _sample_view(image, horizontal, vertical, margin):
    height, width = image.shape[:2]
    horizontal = margin + horizontal.clamp(0.0, 1.0) * (1.0 - margin * 2.0)
    vertical = margin + vertical.clamp(0.0, 1.0) * (1.0 - margin * 2.0)
    x = horizontal * (width - 1)
    y = vertical * (height - 1)
    x0 = x.floor().long()
    y0 = y.floor().long()
    x1 = (x0 + 1).clamp(max=width - 1)
    y1 = (y0 + 1).clamp(max=height - 1)
    x_weight = (x - x0).unsqueeze(1)
    y_weight = (y - y0).unsqueeze(1)
    top = image[y0, x0] * (1.0 - x_weight) + image[y0, x1] * x_weight
    bottom = image[y1, x0] * (1.0 - x_weight) + image[y1, x1] * x_weight
    return top * (1.0 - y_weight) + bottom * y_weight


def _srgb_to_linear(color):
    return torch.where(color <= 0.04045, color / 12.92, ((color + 0.055) / 1.055).pow(2.4))


def _review_manifest_path(manifest):
    manifest = manifest.strip().replace("\\", "/")
    if manifest.endswith(" [output]"):
        manifest = manifest[:-9]
    if not manifest or os.path.splitext(manifest)[1].lower() != ".json":
        raise ValueError("The review manifest must be a relative .json path in the output folder.")
    return folder_paths.get_annotated_filepath(f"{manifest} [output]")


def _file_digest(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _saved_relative_path(result):
    return os.path.join(result.subfolder, result.filename).replace("\\", "/")


def _read_review_pair(manifest):
    manifest_path = _review_manifest_path(manifest)
    if not os.path.isfile(manifest_path):
        raise FileNotFoundError("No stage 03 review pair exists. Run stage 03 first.")
    with open(manifest_path, "r", encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict):
        raise ValueError("The stage 03 review manifest is invalid. Run stage 03 again.")
    if data.get("version") != 1:
        raise ValueError("The stage 03 review manifest has an unsupported version.")

    paths = {}
    for key in ("reference", "review_sheet"):
        entry = data.get(key)
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or not isinstance(entry.get("sha256"), str):
            raise ValueError("The stage 03 review manifest is incomplete. Run stage 03 again.")
        path = folder_paths.get_annotated_filepath(f"{entry['path']} [output]")
        if not os.path.isfile(path):
            raise FileNotFoundError("A stage 03 review image is missing. Run stage 03 again.")
        paths[key] = path
    return manifest_path, data, paths


def _load_review_image(path):
    images = InputImpl.VideoFromFile(path).get_components().images
    if images.shape[0] == 0:
        raise ValueError("A stage 03 review image could not be decoded. Run stage 03 again.")
    return images.to(
        device=comfy.model_management.intermediate_device(),
        dtype=comfy.model_management.intermediate_dtype(),
    )


class CropSubjects(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ThreeDStudioCropSubjects",
            display_name="Crop Subjects",
            category="3D Studio/preprocessing",
            description="Crop one subject per bounding box or foreground mask from a single image into a square image batch.",
            inputs=[
                io.Image.Input("image"),
                io.MultiType.Input(
                    io.String.Input("bboxes", multiline=True, default="[]"),
                    [io.BoundingBox, io.Array],
                    tooltip="Draw boxes upstream or enter a JSON list with x, y, width, and height.",
                ),
                io.Mask.Input("subject_masks", optional=True),
                io.Int.Input("output_size", default=512, min=64, max=2048, step=8),
                io.Int.Input("padding", default=32, min=0, max=2048, step=1),
                io.Combo.Input("background", options=["white", "black"], default="white"),
            ],
            outputs=[io.Image.Output(display_name="subjects")],
        )

    @classmethod
    def execute(cls, image, bboxes, output_size, padding, background, subject_masks=None):
        if image.shape[0] != 1:
            raise ValueError("Crop Subjects accepts one source image at a time.")

        masks = subject_masks
        if masks is not None:
            if masks.ndim == 2:
                masks = masks.unsqueeze(0)
            masks = masks.to(device=image.device, dtype=image.dtype)
            if masks.shape[1:3] != image.shape[1:3]:
                masks = comfy.utils.common_upscale(masks.unsqueeze(1), image.shape[2], image.shape[1], "bilinear", "disabled").squeeze(1)
            masks = masks.clamp(0.0, 1.0)

        boxes = _bbox_list(bboxes)
        if not boxes:
            if masks is None:
                raise ValueError("Draw at least one subject box or connect foreground subject masks.")
            boxes = [_mask_bbox(mask, index) for index, mask in enumerate(masks)]
        if not boxes:
            raise ValueError("No subjects were found in the supplied boxes or masks.")

        if masks is not None and masks.shape[0] != len(boxes):
            raise ValueError("Use one foreground mask per subject box. In SAM3, enable individual_masks.")

        source = image[..., :3]
        image_height, image_width = source.shape[1:3]
        fill = 1.0 if background == "white" else 0.0
        subjects = []

        for index, bbox in enumerate(boxes):
            left, top, side, box_left, box_top, box_right, box_bottom = _square_bounds(bbox, padding, image_width, image_height, index)
            right = left + side
            bottom = top + side
            source_left = max(left, 0)
            source_top = max(top, 0)
            source_right = min(right, image_width)
            source_bottom = min(bottom, image_height)

            patch = source[:, source_top:source_bottom, source_left:source_right]
            if masks is not None:
                mask = masks[index]
                if not torch.any(mask[box_top:box_bottom, box_left:box_right] > _MASK_THRESHOLD):
                    raise ValueError(f"Subject mask {index + 1} is empty inside its bounding box.")
                alpha = mask[source_top:source_bottom, source_left:source_right].unsqueeze(0).unsqueeze(-1)
                patch = patch * alpha + fill * (1.0 - alpha)

            scale = output_size / side
            crop_left = min(max(round((source_left - left) * scale), 0), output_size - 1)
            crop_top = min(max(round((source_top - top) * scale), 0), output_size - 1)
            crop_right = min(max(round((source_right - left) * scale), crop_left + 1), output_size)
            crop_bottom = min(max(round((source_bottom - top) * scale), crop_top + 1), output_size)
            crop = source.new_full((1, output_size, output_size, 3), fill)
            method = "area" if patch.shape[1] > crop_bottom - crop_top or patch.shape[2] > crop_right - crop_left else "bilinear"
            patch = comfy.utils.common_upscale(patch.movedim(-1, 1), crop_right - crop_left, crop_bottom - crop_top, method, "disabled").movedim(1, -1)
            crop[:, crop_top:crop_bottom, crop_left:crop_right] = patch
            subjects.append(crop)

        return io.NodeOutput(torch.cat(subjects, dim=0))


class CentralSubjectBox(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ThreeDStudioCentralSubjectBox",
            display_name="Central Subject Box",
            category="3D Studio/preprocessing",
            description="Create a broad centered box for segmenting the main subject.",
            inputs=[
                io.Image.Input("image"),
                io.Float.Input("margin", default=0.08, min=0.0, max=0.45, step=0.01, tooltip="Fraction inset from each image edge."),
            ],
            outputs=[io.BoundingBox.Output("bboxes")],
        )

    @classmethod
    def execute(cls, image, margin):
        height, width = image.shape[1:3]
        inset_x = math.floor(width * margin)
        inset_y = math.floor(height * margin)
        return io.NodeOutput({
            "x": inset_x,
            "y": inset_y,
            "width": width - inset_x * 2,
            "height": height - inset_y * 2,
        })


class ComposeReviewSheet(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ThreeDStudioComposeReviewSheet",
            display_name="Compose Four-View Review Sheet",
            category="3D Studio/review",
            description="Arrange front/left on top and back/right on the bottom of a 2x2 review sheet.",
            inputs=[
                io.Image.Input("front"),
                io.Image.Input("left"),
                io.Image.Input("back"),
                io.Image.Input("right"),
            ],
            outputs=[io.Image.Output("review_sheet")],
        )

    @classmethod
    def execute(cls, front, left, back, right):
        images = [front, left, back, right]
        batch_size = max(image.shape[0] for image in images)
        height = max(image.shape[1] for image in images)
        width = max(image.shape[2] for image in images)
        images = [_repeat_single_image_batch(_resize_review_image(image, width, height), batch_size) for image in images]
        top = torch.cat((images[0], images[1]), dim=2)
        bottom = torch.cat((images[2], images[3]), dim=2)
        return io.NodeOutput(torch.cat((top, bottom), dim=1))


class SplitReviewSheet(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ThreeDStudioSplitReviewSheet",
            display_name="Split Four-View Review Sheet",
            category="3D Studio/review",
            description="Split a 2x2 review sheet ordered front/left on top and back/right on the bottom.",
            inputs=[io.Image.Input("review_sheet")],
            outputs=[
                io.Image.Output("front"),
                io.Image.Output("left"),
                io.Image.Output("back"),
                io.Image.Output("right"),
            ],
        )

    @classmethod
    def execute(cls, review_sheet):
        height, width = review_sheet.shape[1:3]
        if height % 2 != 0 or width % 2 != 0:
            raise ValueError("Four-view review sheets must have even width and height.")
        half_height = height // 2
        half_width = width // 2
        image = review_sheet[..., :3]
        return io.NodeOutput(
            image[:, :half_height, :half_width].clone(),
            image[:, :half_height, half_width:].clone(),
            image[:, half_height:, :half_width].clone(),
            image[:, half_height:, half_width:].clone(),
        )


class PublishReviewPair(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ThreeDStudioPublishReviewPair",
            display_name="Publish Stage 03 Review Pair",
            category="3D Studio/review",
            description="Save one exact reference and multiview pair, then publish it atomically for stage 04.",
            inputs=[
                io.Image.Input("reference"),
                io.Image.Input("review_sheet"),
                io.String.Input(
                    "manifest",
                    default=_REVIEW_MANIFEST,
                    advanced=True,
                    tooltip="Relative output path used for the stage 03 to stage 04 handoff.",
                ),
            ],
            is_output_node=True,
        )

    @classmethod
    def execute(cls, reference, review_sheet, manifest):
        if reference.shape[0] != 1 or review_sheet.shape[0] != 1:
            raise ValueError("Publish Stage 03 Review Pair accepts one reference and one review sheet.")

        reference_results = ui.ImageSaveHelper.save_images(
            reference,
            filename_prefix="3d_studio/review/03_reference",
            folder_type=io.FolderType.output,
            cls=cls,
        )
        review_results = ui.ImageSaveHelper.save_images(
            review_sheet,
            filename_prefix="3d_studio/review/03_multiview",
            folder_type=io.FolderType.output,
            cls=cls,
        )
        reference_path = folder_paths.get_annotated_filepath(f"{_saved_relative_path(reference_results[0])} [output]")
        review_path = folder_paths.get_annotated_filepath(f"{_saved_relative_path(review_results[0])} [output]")
        data = {
            "version": 1,
            "reference": {
                "path": _saved_relative_path(reference_results[0]),
                "sha256": _file_digest(reference_path),
            },
            "review_sheet": {
                "path": _saved_relative_path(review_results[0]),
                "sha256": _file_digest(review_path),
            },
        }

        manifest_path = _review_manifest_path(manifest)
        os.makedirs(os.path.dirname(manifest_path), exist_ok=True)
        temporary_path = f"{manifest_path}.tmp"
        with open(temporary_path, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=2)
        os.replace(temporary_path, manifest_path)
        return io.NodeOutput(ui=ui.SavedImages(reference_results + review_results))


class LoadLatestReviewPair(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ThreeDStudioLoadLatestReviewPair",
            display_name="Load Latest Stage 03 Review Pair",
            category="3D Studio/review",
            description="Load the exact reference and multiview images most recently published by stage 03.",
            inputs=[
                io.String.Input(
                    "manifest",
                    default=_REVIEW_MANIFEST,
                    advanced=True,
                    tooltip="Relative output path published by stage 03.",
                ),
            ],
            outputs=[
                io.Image.Output("reference"),
                io.Image.Output("review_sheet"),
            ],
        )

    @classmethod
    def execute(cls, manifest):
        _, data, paths = _read_review_pair(manifest)
        for key in ("reference", "review_sheet"):
            if _file_digest(paths[key]) != data[key]["sha256"]:
                raise ValueError("A stage 03 review image changed after publication. Run stage 03 again.")
        return io.NodeOutput(
            _load_review_image(paths["reference"]),
            _load_review_image(paths["review_sheet"]),
        )

    @classmethod
    def fingerprint_inputs(cls, manifest):
        try:
            manifest_path, _, paths = _read_review_pair(manifest)
        except (OSError, ValueError, json.JSONDecodeError):
            return "missing-or-invalid"
        digest = hashlib.sha256()
        for path in (manifest_path, paths["reference"], paths["review_sheet"]):
            with open(path, "rb") as file:
                for chunk in iter(lambda: file.read(1024 * 1024), b""):
                    digest.update(chunk)
        return digest.hexdigest()

    @classmethod
    def validate_inputs(cls, manifest):
        try:
            _, data, paths = _read_review_pair(manifest)
            for key in ("reference", "review_sheet"):
                if _file_digest(paths[key]) != data[key]["sha256"]:
                    return "A stage 03 review image changed. Run stage 03 again."
        except (OSError, ValueError, json.JSONDecodeError) as error:
            return str(error)
        return True


class BakeVertexColors(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ThreeDStudioBakeVertexColors",
            display_name="Bake Four-View Vertex Colors",
            category="3D Studio/mesh",
            description="Project approved orthographic views onto a Y-up mesh as vertex colors (+Z front, -X left, -Z back, +X right).",
            inputs=[
                io.Mesh.Input("mesh"),
                io.Image.Input("front"),
                io.Image.Input("left"),
                io.Image.Input("back"),
                io.Image.Input("right"),
                io.Float.Input("view_margin", default=0.08, min=0.0, max=0.45, step=0.01, advanced=True, tooltip="Fraction of each view reserved outside the projected mesh bounds."),
            ],
            outputs=[io.Mesh.Output("mesh")],
        )

    @classmethod
    def execute(cls, mesh, front, left, back, right, view_margin):
        batch_size = mesh.vertices.shape[0]
        views = [
            _repeat_single_image_batch(image[..., :3], batch_size).to(device=mesh.vertices.device, dtype=torch.float32)
            for image in (front, left, back, right)
        ]
        vertex_colors = torch.zeros((*mesh.vertices.shape[:2], 3), device=mesh.vertices.device, dtype=torch.float32)

        for batch_index in range(batch_size):
            vertex_count = int(mesh.vertex_counts[batch_index].item()) if mesh.vertex_counts is not None else mesh.vertices.shape[1]
            face_count = int(mesh.face_counts[batch_index].item()) if mesh.face_counts is not None else mesh.faces.shape[1]
            if vertex_count == 0:
                continue

            vertices = mesh.vertices[batch_index, :vertex_count]
            faces = mesh.faces[batch_index, :face_count]
            normals = _vertex_normals(vertices, faces)
            minimum = vertices.amin(dim=0)
            maximum = vertices.amax(dim=0)
            side = (maximum - minimum).amax().clamp_min(1e-6)
            coordinates = (vertices - (minimum + maximum) * 0.5) / side + 0.5
            vertical = 1.0 - coordinates[:, 1]
            samples = torch.stack((
                _sample_view(views[0][batch_index], coordinates[:, 0], vertical, view_margin),
                _sample_view(views[1][batch_index], coordinates[:, 2], vertical, view_margin),
                _sample_view(views[2][batch_index], 1.0 - coordinates[:, 0], vertical, view_margin),
                _sample_view(views[3][batch_index], 1.0 - coordinates[:, 2], vertical, view_margin),
            ), dim=1)
            weights = torch.stack((
                normals[:, 2].clamp_min(0.0),
                (-normals[:, 0]).clamp_min(0.0),
                (-normals[:, 2]).clamp_min(0.0),
                normals[:, 0].clamp_min(0.0),
            ), dim=1).square()
            no_horizontal_normal = weights.sum(dim=1, keepdim=True) <= 1e-6
            weights = torch.where(no_horizontal_normal, torch.ones_like(weights), weights)
            color = (samples * weights.unsqueeze(2)).sum(dim=1) / weights.sum(dim=1, keepdim=True)
            vertex_colors[batch_index, :vertex_count] = _srgb_to_linear(color.clamp(0.0, 1.0))

        colored_mesh = Types.MESH(
            vertices=mesh.vertices,
            faces=mesh.faces,
            uvs=mesh.uvs,
            vertex_colors=vertex_colors.detach(),
            texture=mesh.texture,
            vertex_counts=mesh.vertex_counts,
            face_counts=mesh.face_counts,
            unlit=mesh.unlit,
        )
        return io.NodeOutput(colored_mesh)


class ThreeDStudioExtension(ComfyExtension):
    @override
    async def get_node_list(self) -> list[type[io.ComfyNode]]:
        return [
            CropSubjects,
            CentralSubjectBox,
            ComposeReviewSheet,
            SplitReviewSheet,
            PublishReviewPair,
            LoadLatestReviewPair,
            BakeVertexColors,
        ]


async def comfy_entrypoint() -> ThreeDStudioExtension:
    return ThreeDStudioExtension()
