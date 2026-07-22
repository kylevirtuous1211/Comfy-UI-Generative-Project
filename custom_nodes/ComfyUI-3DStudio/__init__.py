import json
import math

import torch
from typing_extensions import override

import comfy.utils
from comfy_api.latest import ComfyExtension, io

_MASK_THRESHOLD = 0.5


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


class ThreeDStudioExtension(ComfyExtension):
    @override
    async def get_node_list(self) -> list[type[io.ComfyNode]]:
        return [CropSubjects]


async def comfy_entrypoint() -> ThreeDStudioExtension:
    return ThreeDStudioExtension()
