from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import importlib.util
import json
import logging
import math
import re
import secrets
import shutil
import subprocess
import textwrap
import time
import unicodedata
import uuid
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse

import aiohttp


PACKAGE_DIR = Path(__file__).resolve().parent
COMFY_ROOT = PACKAGE_DIR.parents[2]
CUSTOM_NODES_FILE = COMFY_ROOT / "custom_nodes" / "ComfyUI-FantasyReelStudio" / "nodes.py"
EXPECTED_TIMELINE = [
    ("hook", 0.0, 1.2),
    ("choice_1", 1.2, 5.5),
    ("choice_2", 5.5, 9.8),
    ("choice_3", 9.8, 14.1),
    ("choice_4", 14.1, 18.4),
    ("cta_loop", 18.4, 22.0),
]
FILE_EXTENSIONS = {
    "image": {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"},
    "video": {".mp4", ".webm", ".mov", ".mkv", ".avi"},
    "audio": {".mp3", ".wav", ".flac", ".opus", ".ogg", ".m4a", ".aac"},
}
IMAGE_QC_SCORE_FIELDS = {
    "geometry",
    "subject_visibility",
    "concept_clarity",
    "composition",
    "technical_stability",
    "appeal",
}
VIDEO_QC_SCORE_FIELDS = {
    "geometry",
    "subject_visibility",
    "concept_clarity",
    "motion_control",
    "technical_stability",
    "appeal",
}
FINAL_QC_SCORE_FIELDS = {
    "timeline",
    "choice_clarity",
    "motion_control",
    "technical_stability",
    "loop",
}
STAGE_REQUIRED_BINDINGS = {
    "planning": {"prompt", "seed"},
    "image": {"prompt", "negative_prompt", "seed", "width", "height", "filename_prefix"},
    "image_qc": {"prompt", "image", "seed"},
    "comparison_qc": {"prompt", "image_1", "image_2", "image_3", "image_4", "seed"},
    "video": {
        "prompt",
        "negative_prompt",
        "image",
        "seed",
        "width",
        "height",
        "fps",
        "duration_seconds",
        "frame_count",
        "filename_prefix",
    },
    "video_qc": {"prompt", "image", "seed"},
    "temporal_cleanup": {"video", "filename_prefix"},
    "interpolation": {"video", "target_fps", "filename_prefix"},
    "upscale": {"video", "width", "height", "filename_prefix"},
    "music": {"prompt", "seed", "duration_seconds", "filename_prefix"},
    "sound_effect": {"prompt", "seed", "duration_seconds", "filename_prefix"},
    "cover": {"prompt", "negative_prompt", "seed", "width", "height", "filename_prefix"},
    "final_qc": {"prompt", "image", "seed"},
}


class PipelineError(RuntimeError):
    pass


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as error:
        raise PipelineError(f"Required file was not found: {path}") from error
    except json.JSONDecodeError as error:
        raise PipelineError(
            f"Invalid JSON in {path} at line {error.lineno}, column {error.colno}: {error.msg}"
        ) from error


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def atomic_text(path: Path, value: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    temporary.write_text(value, encoding="utf-8")
    temporary.replace(path)


def sha256_file(path: Path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def slugify(value: str):
    slug = re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")
    return slug[:48] or "topic"


def root_path(value):
    path = Path(str(value))
    return path if path.is_absolute() else COMFY_ROOT / path


def backend_path(value, backend_file: Path):
    path = Path(str(value))
    return path if path.is_absolute() else backend_file.parent / path


def render_template(path: Path, values):
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError as error:
        raise PipelineError(f"Prompt template was not found: {path}") from error
    for key, value in values.items():
        text = text.replace(f"<<{key}>>", str(value))
    unresolved = sorted(set(re.findall(r"<<([A-Z0-9_]+)>>", text)))
    if unresolved:
        raise PipelineError(f"Unresolved template fields in {path.name}: {', '.join(unresolved)}")
    return text.strip()


def load_choose_one_nodes():
    if not CUSTOM_NODES_FILE.is_file():
        raise PipelineError(f"Fantasy Reel Studio custom nodes were not found: {CUSTOM_NODES_FILE}")
    spec = importlib.util.spec_from_file_location("fantasy_choose_one_nodes", CUSTOM_NODES_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_config(config):
    if config.get("schema_version") != 1:
        raise PipelineError("config schema_version must be 1.")
    project = config.get("project")
    if not isinstance(project, dict):
        raise PipelineError("config.project must be an object.")
    topic = project.get("topic")
    if not isinstance(topic, str) or not topic.strip():
        raise PipelineError("project.topic must be a non-empty string.")
    if len(topic.strip()) > 80:
        raise PipelineError("project.topic may contain at most 80 characters for mobile captions.")
    if project.get("number_of_choices") != 4:
        raise PipelineError("project.number_of_choices must be exactly 4.")
    if project.get("generate_choices_dynamically") is not True:
        raise PipelineError("project.generate_choices_dynamically must be true.")
    if project.get("hook_style") not in ("identity", "commitment", "auto"):
        raise PipelineError("project.hook_style must be identity, commitment, or auto.")
    if project.get("cta_mode") != "comment_choice_name":
        raise PipelineError("project.cta_mode must be comment_choice_name.")
    if project.get("aspect_ratio") != "9:16":
        raise PipelineError("project.aspect_ratio must be 9:16.")
    if project.get("final_resolution") != [1080, 1920]:
        raise PipelineError("project.final_resolution must be [1080, 1920].")
    duration = project.get("duration_seconds")
    if not isinstance(duration, (int, float)) or not 20.0 <= float(duration) <= 24.0:
        raise PipelineError("project.duration_seconds must be between 20 and 24 seconds.")
    if not math.isclose(float(duration), 22.0, abs_tol=1e-6):
        raise PipelineError("Choose One schema v1 uses the required 22.0-second timeline.")
    if not isinstance(project.get("final_fps"), int) or not 24 <= project["final_fps"] <= 60:
        raise PipelineError("project.final_fps must be a whole number from 24 to 60.")
    for field in ("seeds_per_choice", "video_candidates_per_choice", "cover_candidates"):
        value = project.get(field)
        if not isinstance(value, int) or not 1 <= value <= 16:
            raise PipelineError(f"project.{field} must be a whole number from 1 to 16.")
    base_seed = project.get("base_seed")
    if base_seed is not None and (not isinstance(base_seed, int) or base_seed < 0):
        raise PipelineError("project.base_seed must be null or a non-negative integer.")

    timeline = config.get("timeline")
    if not isinstance(timeline, list) or len(timeline) != len(EXPECTED_TIMELINE):
        raise PipelineError("config.timeline must contain the six required timeline slots.")
    for actual, expected in zip(timeline, EXPECTED_TIMELINE):
        slot_id, start, end = expected
        if actual.get("id") != slot_id:
            raise PipelineError(f"timeline slot must be '{slot_id}'.")
        if not math.isclose(float(actual.get("start_seconds", -1)), start, abs_tol=1e-6):
            raise PipelineError(f"timeline {slot_id} must start at {start:.1f}s.")
        if not math.isclose(float(actual.get("end_seconds", -1)), end, abs_tol=1e-6):
            raise PipelineError(f"timeline {slot_id} must end at {end:.1f}s.")

    creative = config.get("creative", {})
    if creative.get("character_policy") != "mystical_nonhuman_or_cute_anime":
        raise PipelineError("creative.character_policy must be mystical_nonhuman_or_cute_anime.")
    if creative.get("allow_people_only_when_topic_requires") is not True:
        raise PipelineError("creative.allow_people_only_when_topic_requires must remain true.")
    for field in (
        "forbid_photorealistic_humans",
        "forbid_copyrighted_characters",
        "forbid_embedded_text",
        "forbid_default_choices",
    ):
        if creative.get(field) is not True:
            raise PipelineError(f"creative.{field} must remain true for this project.")

    quality = config.get("quality_control", {})
    if quality.get("enabled") is not True:
        raise PipelineError("quality_control.enabled must remain true for production runs.")
    if not isinstance(quality.get("max_regeneration_rounds"), int) or quality["max_regeneration_rounds"] < 1:
        raise PipelineError("quality_control.max_regeneration_rounds must be at least 1.")
    minimum_score = quality.get("minimum_total_score")
    if not isinstance(minimum_score, (int, float)) or not 0.0 <= float(minimum_score) <= 1.0:
        raise PipelineError("quality_control.minimum_total_score must be from 0.0 to 1.0.")
    if not isinstance(quality.get("hard_failures"), list) or not quality["hard_failures"]:
        raise PipelineError("quality_control.hard_failures must be a non-empty array.")

    generation = config.get("generation", {})
    for field in ("keyframe_width", "keyframe_height", "video_width", "video_height"):
        value = generation.get(field)
        if not isinstance(value, int) or value < 64 or value % 2:
            raise PipelineError(f"generation.{field} must be an even whole number of at least 64.")
    if not isinstance(generation.get("video_fps"), int) or not 8 <= generation["video_fps"] <= 60:
        raise PipelineError("generation.video_fps must be a whole number from 8 to 60.")
    transition = generation.get("transition_seconds")
    if not isinstance(transition, (int, float)) or not 0.0 <= float(transition) <= 1.0:
        raise PipelineError("generation.transition_seconds must be from 0.0 to 1.0.")

    paths = config.get("paths")
    if not isinstance(paths, dict):
        raise PipelineError("config.paths must be an object.")
    for field in (
        "backend_file",
        "runs_directory",
        "controller_workflow",
        "planner_prompt",
        "keyframe_suffix",
        "motion_suffix",
        "image_qc_prompt",
        "video_qc_prompt",
        "comparison_qc_prompt",
        "final_qc_prompt",
    ):
        if not isinstance(paths.get(field), str) or not paths[field].strip():
            raise PipelineError(f"paths.{field} must be a non-empty path string.")
    return config


def enabled_stages(config, has_plan=False):
    stages = []
    if not has_plan:
        stages.append("planning")
    stages.extend(("image", "image_qc"))
    if config["quality_control"].get("comparison_enabled", False):
        stages.append("comparison_qc")
    stages.extend(("video", "video_qc"))
    features = config["features"]
    if features.get("enable_temporal_cleanup"):
        stages.append("temporal_cleanup")
    if features.get("enable_interpolation"):
        stages.append("interpolation")
    if features.get("enable_upscaling"):
        stages.append("upscale")
    if features.get("enable_audio"):
        stages.append("music")
        if features.get("enable_sound_effects"):
            stages.append("sound_effect")
    stages.append("cover")
    if config["quality_control"].get("final_video_enabled", False):
        stages.append("final_qc")
    return stages


def load_backend(config, override_path=None):
    configured = override_path or root_path(config["paths"]["backend_file"])
    configured = Path(configured).resolve()
    backend = load_json(configured)
    if backend.get("schema_version") != 1 or not isinstance(backend.get("profiles"), dict):
        raise PipelineError("backend schema_version must be 1 and profiles must be an object.")
    profile_name = config["project"].get("backend_profile")
    profile = backend["profiles"].get(profile_name)
    if not isinstance(profile, dict):
        raise PipelineError(f"Backend profile '{profile_name}' was not found in {configured}.")
    return configured, profile


def load_api_graph(path: Path):
    payload = load_json(path)
    graph = payload.get("prompt", payload)
    if not isinstance(graph, dict) or not graph:
        raise PipelineError(f"API workflow must contain a non-empty prompt graph: {path}")
    for node_id, node in graph.items():
        if not isinstance(node_id, str) or not isinstance(node, dict):
            raise PipelineError(f"API workflow has an invalid node entry in {path}.")
        if not isinstance(node.get("class_type"), str) or not isinstance(node.get("inputs"), dict):
            raise PipelineError(f"API workflow node {node_id} needs class_type and inputs: {path}")
    return graph


def graph_has_input(graph, target):
    node = graph.get(str(target.get("node_id", "")))
    if node is None:
        return False
    current = node["inputs"]
    for part in str(target.get("input", "")).split("."):
        if not isinstance(current, dict) or part not in current:
            return False
        current = current[part]
    return True


def prepare_adapters(config, backend_file: Path, profile, has_plan=False):
    adapters = {}
    errors = []
    for stage in enabled_stages(config, has_plan=has_plan):
        adapter = profile.get(stage)
        if not isinstance(adapter, dict):
            errors.append(f"missing enabled stage '{stage}'")
            continue
        workflow_value = adapter.get("api_workflow")
        if not isinstance(workflow_value, str) or not workflow_value.strip():
            errors.append(f"stage '{stage}' has no api_workflow")
            continue
        workflow_path = backend_path(workflow_value, backend_file).resolve()
        if "REPLACE" in str(workflow_path).upper():
            errors.append(f"stage '{stage}' still has a REPLACE_* workflow path")
            continue
        if not workflow_path.is_file():
            errors.append(f"stage '{stage}' workflow was not found: {workflow_path}")
            continue
        graph = load_api_graph(workflow_path)
        ui_workflow = None
        ui_workflow_path = None
        ui_workflow_sha256 = None
        if adapter.get("ui_workflow"):
            ui_path = backend_path(adapter["ui_workflow"], backend_file).resolve()
            if not ui_path.is_file():
                errors.append(f"stage '{stage}' UI workflow was not found: {ui_path}")
                continue
            ui_workflow = load_json(ui_path)
            ui_workflow_path = ui_path
            ui_workflow_sha256 = sha256_file(ui_path)
        bindings = adapter.get("bindings")
        output = adapter.get("output")
        if not isinstance(bindings, dict) or not bindings:
            errors.append(f"stage '{stage}' has no bindings")
            continue
        missing_bindings = sorted(STAGE_REQUIRED_BINDINGS[stage] - set(bindings))
        if missing_bindings:
            errors.append(f"stage '{stage}' is missing bindings: {', '.join(missing_bindings)}")
            continue
        if not isinstance(output, dict) or not isinstance(output.get("node_id"), str):
            errors.append(f"stage '{stage}' has no valid output mapping")
            continue
        if "REPLACE" in json.dumps(adapter, ensure_ascii=True).upper():
            errors.append(f"stage '{stage}' still contains REPLACE placeholders")
            continue
        invalid_targets = []
        for semantic_name, target in bindings.items():
            node = graph.get(str(target.get("node_id", "")))
            if node is None:
                invalid_targets.append(f"{semantic_name} references a missing node")
                continue
            expected_class = target.get("class_type")
            if expected_class and node["class_type"] != expected_class:
                invalid_targets.append(f"{semantic_name} expects {expected_class}, found {node['class_type']}")
                continue
            if not graph_has_input(graph, target):
                invalid_targets.append(f"{semantic_name} references missing input {target.get('input')}")
            if target.get("kind") == "model" and semantic_name not in adapter.get("values", {}):
                invalid_targets.append(f"{semantic_name} is a model binding without a configured value")
        if invalid_targets:
            errors.extend(f"stage '{stage}' {detail}" for detail in invalid_targets)
            continue
        adapters[stage] = {
            "name": stage,
            "workflow_path": workflow_path,
            "workflow_sha256": sha256_file(workflow_path),
            "graph": graph,
            "ui_workflow": ui_workflow,
            "ui_workflow_path": ui_workflow_path,
            "ui_workflow_sha256": ui_workflow_sha256,
            "values": copy.deepcopy(adapter.get("values", {})),
            "bindings": copy.deepcopy(bindings),
            "output": copy.deepcopy(output),
        }
    if errors:
        raise PipelineError("Backend configuration is incomplete:\n- " + "\n- ".join(errors))
    return adapters


def set_nested_input(inputs, input_path, value):
    parts = str(input_path).split(".")
    current = inputs
    for part in parts[:-1]:
        existing = current.get(part)
        if existing is None:
            existing = {}
            current[part] = existing
        if not isinstance(existing, dict):
            raise PipelineError(f"Cannot set nested input '{input_path}'; '{part}' is not an object.")
        current = existing
    current[parts[-1]] = value


def resolved_graph(adapter, runtime_values):
    graph = copy.deepcopy(adapter["graph"])
    values = dict(adapter["values"])
    values.update(runtime_values)
    for semantic_name, target in adapter["bindings"].items():
        if semantic_name not in values:
            raise PipelineError(
                f"Stage '{adapter['name']}' needs runtime value '{semantic_name}' for its configured binding."
            )
        node_id = str(target.get("node_id", ""))
        node = graph.get(node_id)
        if node is None:
            raise PipelineError(f"Stage '{adapter['name']}' binding references missing node {node_id}.")
        expected_class = target.get("class_type")
        if expected_class and node["class_type"] != expected_class:
            raise PipelineError(
                f"Stage '{adapter['name']}' node {node_id} is {node['class_type']}, expected {expected_class}."
            )
        input_name = target.get("input")
        if not isinstance(input_name, str) or not input_name:
            raise PipelineError(f"Stage '{adapter['name']}' binding '{semantic_name}' has no input name.")
        set_nested_input(node["inputs"], input_name, values[semantic_name])
    return graph


def derive_seed(base_seed, stage, choice_id="run", candidate_index=0, attempt=0):
    material = f"{base_seed}:{stage}:{choice_id}:{candidate_index}:{attempt}".encode("utf-8")
    return int.from_bytes(hashlib.sha256(material).digest()[:8], "big") & 0x7FFFFFFFFFFFFFFF


def video_frame_count(duration_seconds, fps, multiple, offset):
    target = max(1, int(math.ceil(duration_seconds * fps)))
    if multiple <= 1:
        return target
    return int(math.ceil(max(0, target - offset) / multiple) * multiple + offset)


class ComfyClient:
    def __init__(self, server_config):
        self.base_url = str(server_config["url"]).rstrip("/")
        parsed = urlparse(self.base_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise PipelineError("server.url must be a valid http:// or https:// ComfyUI address.")
        if parsed.hostname not in ("127.0.0.1", "localhost", "::1") and not server_config.get(
            "allow_remote", False
        ):
            raise PipelineError("Remote ComfyUI servers require server.allow_remote=true.")
        websocket_scheme = "wss" if parsed.scheme == "https" else "ws"
        self.websocket_url = parsed._replace(scheme=websocket_scheme, path="/ws", query="").geturl()
        self.client_id = str(uuid.uuid4())
        self.request_timeout = float(server_config.get("request_timeout_seconds", 120))
        self.stage_timeout = float(server_config.get("stage_timeout_seconds", 3600))
        self.poll_interval = float(server_config.get("poll_interval_seconds", 1.0))
        self.session = None

    async def __aenter__(self):
        timeout = aiohttp.ClientTimeout(total=self.request_timeout)
        self.session = aiohttp.ClientSession(timeout=timeout)
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        if self.session is not None:
            await self.session.close()

    async def get_json(self, route):
        try:
            async with self.session.get(f"{self.base_url}{route}") as response:
                payload = await response.text()
                if response.status >= 400:
                    raise PipelineError(f"ComfyUI GET {route} failed ({response.status}): {payload}")
                return json.loads(payload)
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            raise PipelineError(f"Could not reach ComfyUI at {self.base_url}: {error}") from error

    async def post_json(self, route, payload):
        try:
            async with self.session.post(f"{self.base_url}{route}", json=payload) as response:
                body = await response.text()
                if response.status >= 400:
                    raise PipelineError(f"ComfyUI POST {route} failed ({response.status}): {body}")
                return json.loads(body) if body else {}
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            raise PipelineError(f"ComfyUI request to {route} failed: {error}") from error

    async def preflight(self, adapters):
        await self.get_json("/system_stats")
        object_info = await self.get_json("/object_info")
        errors = []
        for stage, adapter in adapters.items():
            graph = adapter["graph"]
            for node_id, node in graph.items():
                class_type = node["class_type"]
                if class_type not in object_info:
                    errors.append(f"{stage}: missing node class {class_type} (node {node_id})")
            for semantic_name, target in adapter["bindings"].items():
                node_id = str(target.get("node_id", ""))
                node = graph.get(node_id)
                if node is None:
                    errors.append(f"{stage}: binding {semantic_name} references missing node {node_id}")
                    continue
                expected_class = target.get("class_type")
                if expected_class and node["class_type"] != expected_class:
                    errors.append(
                        f"{stage}: node {node_id} is {node['class_type']}, binding expects {expected_class}"
                    )
                    continue
                schema = object_info.get(node["class_type"], {}).get("input", {})
                available = {}
                available.update(schema.get("required", {}))
                available.update(schema.get("optional", {}))
                root_input = str(target.get("input", "")).split(".")[0]
                if root_input not in available:
                    errors.append(
                        f"{stage}: {node['class_type']} node {node_id} has no input '{root_input}'"
                    )
                    continue
                configured_value = adapter["values"].get(semantic_name)
                options = available[root_input][0] if isinstance(available[root_input], list) else None
                if configured_value is not None and isinstance(options, list) and configured_value not in options:
                    label = "model" if target.get("kind") == "model" else "option"
                    errors.append(
                        f"{stage}: configured {label} '{configured_value}' is unavailable for "
                        f"{node['class_type']}.{root_input}"
                    )
                if "." in str(target.get("input", "")) and not graph_has_input(graph, target):
                    errors.append(
                        f"{stage}: {node['class_type']} node {node_id} has no nested input "
                        f"'{target.get('input')}'"
                    )
            output_node = str(adapter["output"].get("node_id", ""))
            if output_node not in graph:
                errors.append(f"{stage}: output references missing node {output_node}")
        if errors:
            raise PipelineError("ComfyUI preflight failed:\n- " + "\n- ".join(errors))
        return object_info

    async def history(self, prompt_id):
        payload = await self.get_json(f"/history/{quote(prompt_id)}")
        return payload.get(prompt_id)

    async def cancel(self, prompt_id):
        try:
            await self.post_json(f"/api/jobs/{quote(prompt_id)}/cancel", {})
        except PipelineError as error:
            logging.warning("Could not cancel timed-out prompt %s: %s", prompt_id, error)

    async def execute(self, graph, extra_pnginfo, stage_name):
        prompt_id = str(uuid.uuid4())
        deadline = time.monotonic() + self.stage_timeout
        websocket_url = f"{self.websocket_url}?{urlencode({'clientId': self.client_id})}"
        request_payload = {
            "prompt": graph,
            "client_id": self.client_id,
            "prompt_id": prompt_id,
            "extra_data": {"extra_pnginfo": extra_pnginfo},
        }
        queued = False
        logging.info("Queueing %s as prompt %s", stage_name, prompt_id)
        try:
            async with self.session.ws_connect(websocket_url, heartbeat=30) as websocket:
                response = await self.post_json("/prompt", request_payload)
                queued = True
                prompt_id = response.get("prompt_id", prompt_id)
                if response.get("node_errors"):
                    logging.warning("%s queued with node warnings: %s", stage_name, response["node_errors"])

                while time.monotonic() < deadline:
                    try:
                        message = await websocket.receive(timeout=max(2.0, self.poll_interval * 2.0))
                    except asyncio.TimeoutError:
                        entry = await self.history(prompt_id)
                        if entry and entry.get("status", {}).get("completed"):
                            break
                        continue
                    if message.type == aiohttp.WSMsgType.TEXT:
                        event = json.loads(message.data)
                        event_type = event.get("type")
                        data = event.get("data", {})
                        event_prompt_id = data.get("prompt_id")
                        if event_prompt_id and event_prompt_id != prompt_id:
                            continue
                        if event_type in ("progress", "progress_state"):
                            value = data.get("value")
                            maximum = data.get("max")
                            if value is not None and maximum:
                                logging.info("%s progress: %s/%s", stage_name, value, maximum)
                        elif event_type == "execution_error":
                            logging.error("%s execution error: %s", stage_name, data.get("exception_message"))
                        elif event_type == "executing" and data.get("node") is None:
                            break
                    elif message.type in (
                        aiohttp.WSMsgType.CLOSED,
                        aiohttp.WSMsgType.CLOSE,
                        aiohttp.WSMsgType.ERROR,
                    ):
                        break
                else:
                    raise PipelineError(f"Stage '{stage_name}' timed out after {self.stage_timeout:.0f}s.")
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            logging.warning("%s websocket ended early; checking history: %s", stage_name, error)
            if not queued:
                response = await self.post_json("/prompt", request_payload)
                queued = True
                prompt_id = response.get("prompt_id", prompt_id)
        except BaseException:
            if queued:
                await self.cancel(prompt_id)
            raise

        try:
            entry = None
            while time.monotonic() < deadline:
                entry = await self.history(prompt_id)
                if entry and entry.get("status", {}).get("completed"):
                    break
                await asyncio.sleep(self.poll_interval)
            if not entry or not entry.get("status", {}).get("completed"):
                raise PipelineError(f"Stage '{stage_name}' did not complete before its timeout ({prompt_id}).")
            status = entry.get("status", {})
            if status.get("status_str") != "success":
                details = []
                for message in status.get("messages", []):
                    if isinstance(message, (list, tuple)) and len(message) > 1:
                        payload = message[1]
                        if isinstance(payload, dict) and payload.get("exception_message"):
                            details.append(payload["exception_message"])
                detail = "; ".join(details) or json.dumps(status, ensure_ascii=False)
                raise PipelineError(f"Stage '{stage_name}' failed: {detail}")
            logging.info("Completed %s (%s)", stage_name, prompt_id)
            return prompt_id, entry
        except BaseException:
            if queued:
                await self.cancel(prompt_id)
            raise

    async def download(self, descriptor, destination: Path):
        params = urlencode(
            {
                "filename": descriptor["filename"],
                "subfolder": descriptor.get("subfolder", ""),
                "type": descriptor.get("type", "output"),
            }
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_suffix(destination.suffix + ".part")
        try:
            async with self.session.get(f"{self.base_url}/view?{params}") as response:
                if response.status >= 400:
                    body = await response.text()
                    raise PipelineError(f"Could not download {descriptor['filename']}: {body}")
                with temporary.open("wb") as handle:
                    async for block in response.content.iter_chunked(1024 * 1024):
                        handle.write(block)
            temporary.replace(destination)
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            if temporary.exists():
                temporary.unlink()
            raise PipelineError(f"Could not download {descriptor['filename']}: {error}") from error
        return destination

    async def upload(self, source: Path, subfolder):
        try:
            with source.open("rb") as handle:
                form = aiohttp.FormData()
                form.add_field(
                    "image",
                    handle,
                    filename=source.name,
                    content_type="application/octet-stream",
                )
                form.add_field("type", "input")
                form.add_field("subfolder", subfolder)
                form.add_field("overwrite", "true")
                async with self.session.post(f"{self.base_url}/upload/image", data=form) as response:
                    body = await response.text()
                    if response.status >= 400:
                        raise PipelineError(f"Could not upload {source.name}: {body}")
                    result = json.loads(body)
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            raise PipelineError(f"Could not upload {source.name}: {error}") from error
        descriptor = {
            "filename": result["name"],
            "subfolder": result.get("subfolder", ""),
            "type": result.get("type", "input"),
        }
        descriptor["kind"] = descriptor_kind(descriptor)
        descriptor["comfy_path"] = annotated_comfy_path(descriptor)
        return descriptor


def json_pointer(value, pointer):
    if pointer in (None, "", "/"):
        return value
    current = value
    for raw_part in str(pointer).lstrip("/").split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(current, list):
            try:
                current = current[int(part)]
            except (ValueError, IndexError) as error:
                raise PipelineError(f"History pointer '{pointer}' did not match a list item.") from error
        elif isinstance(current, dict) and part in current:
            current = current[part]
        else:
            raise PipelineError(f"History pointer '{pointer}' did not match the stage output.")
    return current


def find_descriptors(value):
    found = []
    if isinstance(value, dict):
        if isinstance(value.get("filename"), str) and isinstance(value.get("type"), str):
            found.append(value)
        else:
            for item in value.values():
                found.extend(find_descriptors(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(find_descriptors(item))
    return found


def descriptor_kind(descriptor):
    suffix = Path(descriptor["filename"]).suffix.lower()
    for kind, extensions in FILE_EXTENSIONS.items():
        if suffix in extensions:
            return kind
    return "file"


def annotated_comfy_path(descriptor):
    relative = "/".join(
        part.strip("/\\")
        for part in (descriptor.get("subfolder", ""), descriptor["filename"])
        if part
    )
    return f"{relative} [{descriptor.get('type', 'output')}]"


def extract_stage_output(entry, adapter):
    output = adapter["output"]
    node_id = str(output["node_id"])
    node_output = entry.get("outputs", {}).get(node_id)
    if node_output is None:
        raise PipelineError(f"Stage '{adapter['name']}' history has no output for node {node_id}.")
    kind = output.get("kind", "file")
    if kind == "text":
        value = json_pointer(node_output, output.get("history_pointer", "/text/0"))
        if not isinstance(value, str) or not value.strip():
            raise PipelineError(f"Stage '{adapter['name']}' returned empty text.")
        return value.strip()
    descriptors = find_descriptors(node_output)
    if kind in FILE_EXTENSIONS:
        descriptors = [item for item in descriptors if descriptor_kind(item) == kind]
    index = int(output.get("index", 0))
    if index < 0 or index >= len(descriptors):
        raise PipelineError(
            f"Stage '{adapter['name']}' returned {len(descriptors)} matching {kind} files; index {index} is unavailable."
        )
    descriptor = copy.deepcopy(descriptors[index])
    descriptor["kind"] = descriptor_kind(descriptor)
    descriptor["comfy_path"] = annotated_comfy_path(descriptor)
    return descriptor


def parse_qc_response(
    raw_response,
    expected_id,
    expected_seed,
    minimum_score,
    hard_failures,
    expected_score_fields,
):
    try:
        result = json.loads(str(raw_response).strip())
    except json.JSONDecodeError as error:
        raise PipelineError(
            f"QC returned invalid JSON at line {error.lineno}, column {error.colno}: {error.msg}"
        ) from error
    required = {"choice_id", "candidate_seed", "decision", "hard_failures", "scores", "corrective_prompt"}
    if not isinstance(result, dict) or set(result) != required:
        raise PipelineError("QC response has an invalid field set.")
    if result["choice_id"] != expected_id:
        raise PipelineError(f"QC response choice_id must be '{expected_id}'.")
    if result["candidate_seed"] != expected_seed:
        raise PipelineError(f"QC response candidate_seed must be {expected_seed}.")
    if result["decision"] not in ("accept", "reject"):
        raise PipelineError("QC decision must be accept or reject.")
    failures = result["hard_failures"]
    if not isinstance(failures, list) or any(not isinstance(item, str) for item in failures):
        raise PipelineError("QC hard_failures must be an array of strings.")
    scores = result["scores"]
    if not isinstance(scores, dict) or set(scores) != set(expected_score_fields):
        raise PipelineError("QC scores do not match the required scoring dimensions.")
    normalized_scores = {}
    for key, value in scores.items():
        if not isinstance(key, str) or not isinstance(value, (int, float)) or not 0.0 <= float(value) <= 1.0:
            raise PipelineError("Every QC score must be a number from 0.0 to 1.0.")
        normalized_scores[key] = float(value)
    result["scores"] = normalized_scores
    result["total_score"] = sum(normalized_scores.values()) / len(normalized_scores)
    configured_failures = set(hard_failures)
    result["accepted"] = (
        result["decision"] == "accept"
        and not failures
        and result["total_score"] >= float(minimum_score)
        and not configured_failures.intersection(failures)
    )
    if not isinstance(result["corrective_prompt"], str):
        raise PipelineError("QC corrective_prompt must be a string.")
    return result


def parse_comparison_response(raw_response, maximum_similarity, hard_failures):
    try:
        result = json.loads(str(raw_response).strip())
    except json.JSONDecodeError as error:
        raise PipelineError(
            f"Comparison QC returned invalid JSON at line {error.lineno}, column {error.colno}: {error.msg}"
        ) from error
    required = {
        "decision",
        "hard_failures",
        "maximum_similarity",
        "similar_pairs",
        "regenerate_choice_ids",
        "corrective_prompt",
    }
    if not isinstance(result, dict) or set(result) != required:
        raise PipelineError("Comparison QC response has an invalid field set.")
    if result["decision"] not in ("accept", "reject"):
        raise PipelineError("Comparison QC decision must be accept or reject.")
    failures = result["hard_failures"]
    if not isinstance(failures, list) or any(not isinstance(item, str) for item in failures):
        raise PipelineError("Comparison QC hard_failures must be an array of strings.")
    similarity = result["maximum_similarity"]
    if not isinstance(similarity, (int, float)) or not 0.0 <= float(similarity) <= 1.0:
        raise PipelineError("Comparison QC maximum_similarity must be from 0.0 to 1.0.")
    valid_ids = {f"choice_{index}" for index in range(1, 5)}
    regenerate = result["regenerate_choice_ids"]
    if not isinstance(regenerate, list) or any(item not in valid_ids for item in regenerate):
        raise PipelineError("Comparison QC regenerate_choice_ids contains an invalid choice id.")
    if not isinstance(result["similar_pairs"], list):
        raise PipelineError("Comparison QC similar_pairs must be an array.")
    for pair in result["similar_pairs"]:
        if not isinstance(pair, list) or len(pair) != 2 or any(item not in valid_ids for item in pair):
            raise PipelineError("Every Comparison QC similar pair must contain two valid choice ids.")
    if not isinstance(result["corrective_prompt"], str):
        raise PipelineError("Comparison QC corrective_prompt must be a string.")
    result["accepted"] = (
        result["decision"] == "accept"
        and not failures
        and float(similarity) <= float(maximum_similarity)
        and not set(hard_failures).intersection(failures)
    )
    return result


def render_cover_overlay(source: Path, destination: Path, text: str, safe_zone: str):
    from PIL import Image, ImageDraw, ImageFont

    with Image.open(source) as image:
        image = image.convert("RGB")
        scale = max(1080 / image.width, 1920 / image.height)
        resized = image.resize(
            (int(math.ceil(image.width * scale)), int(math.ceil(image.height * scale))),
            Image.Resampling.LANCZOS,
        )
        left = (resized.width - 1080) // 2
        top = (resized.height - 1920) // 2
        canvas = resized.crop((left, top, left + 1080, top + 1920))

    font_path = COMFY_ROOT / "custom_nodes" / "ComfyUI-FantasyReelStudio" / "fonts" / "ArchivoBlack-Regular.ttf"
    if not font_path.is_file():
        raise PipelineError(f"Bundled cover font was not found: {font_path}")
    draw = ImageDraw.Draw(canvas, "RGBA")
    text = wrap_caption(text, 20)
    font_size = 112
    while font_size >= 40:
        font = ImageFont.truetype(str(font_path), font_size)
        box = draw.multiline_textbbox(
            (0, 0), text, font=font, spacing=10, align="center", stroke_width=5
        )
        if box[2] - box[0] <= 920:
            break
        font_size -= 4
    text_width = box[2] - box[0]
    text_height = box[3] - box[1]
    x = (1080 - text_width) / 2 - box[0]
    anchors = {"top": 210, "center": 960 - text_height / 2, "bottom": 1690 - text_height}
    y = anchors[safe_zone] - box[1]
    gradient_top = max(0, int(y - 90))
    gradient_bottom = min(1920, int(y + text_height + 90))
    draw.rounded_rectangle(
        (55, gradient_top, 1025, gradient_bottom),
        radius=36,
        fill=(8, 9, 20, 118),
    )
    draw.multiline_text(
        (x + 5, y + 8),
        text,
        font=font,
        fill=(0, 0, 0, 205),
        spacing=10,
        align="center",
        stroke_width=7,
        stroke_fill=(0, 0, 0, 205),
    )
    draw.multiline_text(
        (x, y),
        text,
        font=font,
        fill=(255, 246, 218, 255),
        spacing=10,
        align="center",
        stroke_width=4,
        stroke_fill=(24, 16, 38, 255),
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(destination, format="PNG", optimize=True)
    return destination


def render_video_contact_sheet(source: Path, destination: Path, sample_times):
    try:
        import av
        from PIL import Image, ImageDraw
    except ImportError as error:
        raise PipelineError("PyAV and Pillow are required to render video QC contact sheets.") from error

    panel_width = 360
    panel_height = 640
    columns = 3
    frames = []
    with av.open(str(source)) as container:
        streams = [stream for stream in container.streams if stream.type == "video"]
        if len(streams) != 1:
            raise PipelineError(f"Video QC source must have exactly one video stream: {source}")
        stream = streams[0]
        if stream.time_base is None:
            raise PipelineError(f"Video QC source has no time base: {source}")
        time_base = float(stream.time_base)
        for sample_time in sample_times:
            container.seek(max(0, int(float(sample_time) / time_base)), stream=stream, backward=True)
            selected = None
            for frame in container.decode(stream):
                selected = frame
                if frame.time is None or float(frame.time) >= float(sample_time):
                    break
            if selected is None:
                raise PipelineError(f"Could not decode the {float(sample_time):.2f}s QC frame from {source}.")
            image = selected.to_image().convert("RGB")
            scale = max(panel_width / image.width, panel_height / image.height)
            resized = image.resize(
                (int(math.ceil(image.width * scale)), int(math.ceil(image.height * scale))),
                Image.Resampling.LANCZOS,
            )
            left = (resized.width - panel_width) // 2
            top = (resized.height - panel_height) // 2
            panel = resized.crop((left, top, left + panel_width, top + panel_height))
            draw = ImageDraw.Draw(panel, "RGBA")
            draw.rounded_rectangle((8, 8, 82, 34), radius=7, fill=(0, 0, 0, 190))
            draw.text((15, 13), f"{float(sample_time):.2f}s", fill=(255, 255, 255, 255))
            frames.append(panel)

    rows = int(math.ceil(len(frames) / columns))
    sheet = Image.new("RGB", (panel_width * columns, panel_height * rows), (8, 8, 12))
    for index, frame in enumerate(frames):
        sheet.paste(frame, ((index % columns) * panel_width, (index // columns) * panel_height))
    destination.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(destination, format="PNG", optimize=True)
    return destination


def ass_time(seconds):
    centiseconds = int(round(seconds * 100))
    hours, remainder = divmod(centiseconds, 360000)
    minutes, remainder = divmod(remainder, 6000)
    whole_seconds, centiseconds = divmod(remainder, 100)
    return f"{hours}:{minutes:02d}:{whole_seconds:02d}.{centiseconds:02d}"


def ass_text(value):
    return str(value).replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")


def wrap_caption(value, width):
    text = " ".join(str(value).split())
    if any(unicodedata.east_asian_width(character) in ("W", "F") for character in text):
        width = max(8, width // 2)
    return "\n".join(
        textwrap.wrap(
            text,
            width=width,
            break_long_words=True,
            break_on_hyphens=False,
        )
    )


def write_ass_captions(path: Path, plan):
    events = [
        (0.0, 1.2, "Hook", plan["selected_hook"]["text"]),
        (1.2, 5.5, "Choice", plan["choices"][0]["display_name"]),
        (5.5, 9.8, "Choice", plan["choices"][1]["display_name"]),
        (9.8, 14.1, "Choice", plan["choices"][2]["display_name"]),
        (14.1, 18.4, "Choice", plan["choices"][3]["display_name"]),
        (18.4, 22.0, "CTA", plan["comment_cta"]["text"]),
    ]
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
        "Style: Hook,Cinzel Decorative,76,&H00EAF7FF,&H00EAF7FF,&H00130C20,&H90000000,-1,0,0,0,100,100,1,0,1,5,3,8,70,70,180,1",
        "Style: Choice,Cinzel Decorative,78,&H00DDF5FF,&H00DDF5FF,&H00130C20,&H90000000,-1,0,0,0,100,100,1,0,1,5,3,2,70,70,250,1",
        "Style: CTA,Archivo Black,70,&H00EAF7FF,&H00EAF7FF,&H00130C20,&H90000000,-1,0,0,0,100,100,0,0,1,5,3,2,70,70,230,1",
        "",
        "[Events]",
        "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text",
    ]
    wrap_widths = {"Hook": 28, "Choice": 22, "CTA": 28}
    for start, end, style, text in events:
        text = wrap_caption(text, wrap_widths[style])
        lines.append(
            f"Dialogue: 0,{ass_time(start)},{ass_time(end)},{style},,0,0,0,,{{\\fad(140,140)}}{ass_text(text)}"
        )
    atomic_text(path, "\n".join(lines) + "\n")
    return path


def ffmpeg_filter_path(path: Path):
    return path.resolve().as_posix().replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def find_ffmpeg(config):
    configured = config["post_processing"].get("ffmpeg_path")
    if configured:
        path = root_path(configured)
        if path.is_file():
            return path
        raise PipelineError(f"Configured FFmpeg executable was not found: {path}")
    executable = shutil.which("ffmpeg")
    if executable:
        return Path(executable)
    try:
        import imageio_ffmpeg

        return Path(imageio_ffmpeg.get_ffmpeg_exe())
    except (ImportError, RuntimeError) as error:
        raise PipelineError(
            "FFmpeg was not found. Set post_processing.ffmpeg_path or install imageio-ffmpeg in the ComfyUI environment."
        ) from error


def build_ffmpeg_command(config, plan, videos, music, sound_effects, ass_path, output_path):
    ffmpeg = find_ffmpeg(config)
    command = [str(ffmpeg), "-hide_banner", "-y"]
    for choice_id in ("choice_1", "choice_2", "choice_3", "choice_4"):
        command.extend(["-i", str(videos[choice_id])])
    music_index = None
    if music is not None:
        music_index = 4
        command.extend(["-stream_loop", "-1", "-i", str(music)])
    for effect in sound_effects:
        command.extend(["-i", str(effect["path"])])

    transition = float(config["generation"]["transition_seconds"])
    fps = int(config["project"]["final_fps"])
    hook_choice_index = int(plan["loop_instructions"]["hook_visual_choice_id"].rsplit("_", 1)[1]) - 1
    choice_durations = [4.3 + transition, 4.3 + transition, 4.3 + transition, 7.9]
    filters = []
    for index, duration in enumerate(choice_durations):
        filters.append(
            f"[{index}:v]scale=1080:1920:force_original_aspect_ratio=increase,"
            f"crop=1080:1920,fps={fps},setsar=1,settb=AVTB,tpad=stop_mode=clone:stop_duration=15,"
            f"trim=duration={duration:.6f},setpts=PTS-STARTPTS[n{index}pre]"
        )
        if index == hook_choice_index:
            filters.append(f"[n{index}pre]split=3[n{index}][hooksrc][anchorsrc]")
        else:
            filters.append(f"[n{index}pre]null[n{index}]")
    filters.append(
        f"[hooksrc]trim=duration={1.2 + transition:.6f},setpts=PTS-STARTPTS,fps={fps}[s0]"
    )
    for index, duration in enumerate(choice_durations, start=1):
        filters.append(
            f"[n{index - 1}]trim=duration={duration:.6f},setpts=PTS-STARTPTS,fps={fps}[s{index}]"
        )
    if transition > 0:
        current = "s0"
        offsets = [1.2, 5.5, 9.8, 14.1]
        for index, offset in enumerate(offsets, start=1):
            output_label = f"x{index}"
            filters.append(
                f"[{current}][s{index}]xfade=transition=fade:duration={transition:.6f}:"
                f"offset={offset:.6f}[{output_label}]"
            )
            current = output_label
    else:
        filters.append("[s0][s1][s2][s3][s4]concat=n=5:v=1:a=0[concatenated]")
        current = "concatenated"

    loop_crossfade = float(config["post_processing"]["loop_crossfade_seconds"])
    loop_method = plan["loop_instructions"].get("transition_method", "crossfade")
    if config["features"].get("enable_loop") and loop_crossfade > 0 and loop_method == "crossfade":
        one_frame = 1.0 / fps
        filters.append(
            f"[anchorsrc]trim=duration={one_frame:.6f},setpts=PTS-STARTPTS,fps={fps},"
            f"tpad=stop_mode=clone:stop_duration={loop_crossfade:.6f},"
            f"trim=duration={loop_crossfade:.6f},fps={fps}[loopanchor]"
        )
        filters.append(
            f"[{current}][loopanchor]xfade=transition=fade:duration={loop_crossfade:.6f}:"
            f"offset={22.0 - loop_crossfade:.6f}[looped]"
        )
        current = "looped"
    else:
        filters.append("[anchorsrc]nullsink")

    fonts_dir = COMFY_ROOT / "custom_nodes" / "ComfyUI-FantasyReelStudio" / "fonts"
    filters.append(
        f"[{current}]subtitles='{ffmpeg_filter_path(ass_path)}':"
        f"fontsdir='{ffmpeg_filter_path(fonts_dir)}'[captioned]"
    )
    current = "captioned"
    if config["features"].get("enable_color_correction"):
        color = config["post_processing"]["color"]
        filters.append(
            f"[{current}]eq=contrast={float(color['contrast']):.4f}:"
            f"saturation={float(color['saturation']):.4f}:gamma={float(color['gamma']):.4f}[graded]"
        )
        current = "graded"
    filters.append(f"[{current}]format=yuv420p[vout]")

    audio_output = None
    if music_index is not None:
        music_gain = float(config["audio"]["music_gain_db"])
        filters.append(
            f"[{music_index}:a]aresample=48000,atrim=duration=22,asetpts=PTS-STARTPTS,"
            f"volume={music_gain:.3f}dB[music]"
        )
        audio_labels = ["music"]
        first_sfx_input = music_index + 1
        for index, effect in enumerate(sound_effects):
            input_index = first_sfx_input + index
            delay_ms = int(round(float(effect["start_seconds"]) * 1000))
            gain = float(config["audio"]["sound_effect_gain_db"])
            filters.append(
                f"[{input_index}:a]aresample=48000,atrim=duration=2,asetpts=PTS-STARTPTS,"
                f"volume={gain:.3f}dB,adelay={delay_ms}:all=1[sfx{index}]"
            )
            audio_labels.append(f"sfx{index}")
        mixed_inputs = "".join(f"[{label}]" for label in audio_labels)
        target_lufs = float(config["audio"]["target_lufs"])
        true_peak = float(config["audio"]["true_peak_dbtp"])
        filters.append(
            f"{mixed_inputs}amix=inputs={len(audio_labels)}:duration=first:normalize=0,"
            f"loudnorm=I={target_lufs:.2f}:TP={true_peak:.2f}:LRA=11[aout]"
        )
        audio_output = "aout"

    command.extend(["-filter_complex", ";".join(filters), "-map", "[vout]"])
    if audio_output:
        command.extend(["-map", f"[{audio_output}]", "-c:a", "aac", "-b:a", config["audio"]["bitrate"], "-ar", "48000"])
    command.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            config["post_processing"]["h264_preset"],
            "-crf",
            str(config["post_processing"]["h264_crf"]),
            "-pix_fmt",
            config["post_processing"]["pixel_format"],
            "-r",
            str(fps),
            "-t",
            "22.0",
        ]
    )
    if config["post_processing"].get("faststart"):
        command.extend(["-movflags", "+faststart"])
    command.append(str(output_path))
    return command


def probe_delivery(path: Path):
    try:
        import av
    except ImportError as error:
        raise PipelineError("PyAV is required to verify the final video.") from error
    with av.open(str(path)) as container:
        video_streams = [stream for stream in container.streams if stream.type == "video"]
        audio_streams = [stream for stream in container.streams if stream.type == "audio"]
        if len(video_streams) != 1:
            raise PipelineError("Final export must contain exactly one video stream.")
        video = video_streams[0]
        container_duration = float(container.duration / av.time_base) if container.duration is not None else 0.0
        video_duration = (
            float(video.duration * video.time_base)
            if video.duration is not None and video.time_base is not None
            else container_duration
        )
        audio_duration = None
        if audio_streams:
            audio = audio_streams[0]
            if audio.duration is not None and audio.time_base is not None:
                audio_duration = float(audio.duration * audio.time_base)
        fps = float(video.average_rate) if video.average_rate is not None else 0.0
        return {
            "container_format": container.format.name,
            "duration_seconds": container_duration,
            "video_duration_seconds": video_duration,
            "video_frames": video.frames,
            "width": video.width,
            "height": video.height,
            "fps": fps,
            "video_codec": video.codec_context.name,
            "pixel_format": video.codec_context.format.name if video.codec_context.format else None,
            "audio_streams": len(audio_streams),
            "audio_duration_seconds": audio_duration,
            "audio_codec": audio_streams[0].codec_context.name if audio_streams else None,
        }


def validate_delivery(probe, audio_expected):
    if "mp4" not in str(probe["container_format"]).split(","):
        raise PipelineError("Final export is not an MP4 container.")
    if probe["width"] != 1080 or probe["height"] != 1920:
        raise PipelineError("Final export is not 1080x1920.")
    if not math.isclose(probe["video_duration_seconds"], 22.0, abs_tol=0.12):
        raise PipelineError(
            f"Final video track duration is {probe['video_duration_seconds']:.3f}s, expected 22.0s."
        )
    if probe["video_codec"] != "h264" or probe["pixel_format"] != "yuv420p":
        raise PipelineError("Final export must be H.264 with yuv420p pixel format.")
    if audio_expected and probe["audio_streams"] != 1:
        raise PipelineError("Audio is enabled but the final export has no audio stream.")
    if audio_expected and probe["audio_codec"] != "aac":
        raise PipelineError("Final audio stream must use AAC.")
    if audio_expected and (
        probe["audio_duration_seconds"] is None
        or not math.isclose(probe["audio_duration_seconds"], 22.0, abs_tol=0.12)
    ):
        raise PipelineError("Final audio track must span the complete 22.0-second reel.")


class ChooseOnePipeline:
    def __init__(self, config, adapters, client, run_dir, controller_workflow, reel_nodes):
        self.config = config
        self.adapters = adapters
        self.client = client
        self.run_dir = run_dir
        self.controller_workflow = controller_workflow
        self.reel_nodes = reel_nodes
        self.run_id = run_dir.name
        self.job_counter = 0
        self.plan = None
        self.base_seed = config["project"].get("base_seed")
        if self.base_seed is None:
            self.base_seed = secrets.randbits(63)
        self.manifest = {
            "schema_version": 1,
            "run_id": self.run_id,
            "status": "running",
            "created_at_unix": time.time(),
            "topic": config["project"]["topic"],
            "base_seed": self.base_seed,
            "config": config,
            "controller_workflow_sha256": sha256_file(root_path(config["paths"]["controller_workflow"])),
            "backend_workflows": {
                name: {
                    "path": str(adapter["workflow_path"]),
                    "sha256": adapter["workflow_sha256"],
                    "ui_path": str(adapter["ui_workflow_path"]) if adapter["ui_workflow_path"] else None,
                    "ui_sha256": adapter["ui_workflow_sha256"],
                    "models": {
                        semantic_name: adapter["values"].get(semantic_name)
                        for semantic_name, target in adapter["bindings"].items()
                        if target.get("kind") == "model"
                    },
                }
                for name, adapter in adapters.items()
            },
            "jobs": [],
            "planning_attempts": [],
            "image_candidates": {},
            "video_candidates": {},
            "video_qc_inputs": [],
            "selected_images": {},
            "selected_videos": {},
            "comparison_qc": [],
            "qc_parse_failures": [],
            "audio": {},
            "cover": {},
        }
        self.keyframe_suffix = root_path(config["paths"]["keyframe_suffix"]).read_text(
            encoding="utf-8-sig"
        ).strip()
        self.motion_suffix = root_path(config["paths"]["motion_suffix"]).read_text(
            encoding="utf-8-sig"
        ).strip()
        self.save_manifest()

    def save_manifest(self):
        atomic_json(self.run_dir / "run_manifest.json", self.manifest)

    def stage_extra_pnginfo(self, stage, seed, label):
        metadata = {
            "schema_version": 1,
            "run_id": self.run_id,
            "stage": stage,
            "label": label,
            "topic": self.config["project"]["topic"],
            "seed": seed,
            "base_seed": self.base_seed,
        }
        if self.plan is not None:
            metadata["plan"] = self.plan
        workflow = self.adapters[stage].get("ui_workflow") or self.controller_workflow
        return {"workflow": workflow, "choose_one": metadata}

    async def run_stage(self, stage, runtime_values, label, seed):
        adapter = self.adapters[stage]
        graph = resolved_graph(adapter, runtime_values)
        self.job_counter += 1
        stem = f"{self.job_counter:03d}_{stage}_{slugify(label)}"
        workflow_path = self.run_dir / "queued_workflows" / f"{stem}.json"
        atomic_json(workflow_path, {"prompt": graph})
        prompt_id, history = await self.client.execute(
            graph,
            self.stage_extra_pnginfo(stage, seed, label),
            f"{stage}:{label}",
        )
        history_path = self.run_dir / "history" / f"{stem}.json"
        atomic_json(history_path, {prompt_id: history})
        output = extract_stage_output(history, adapter)
        self.manifest["jobs"].append(
            {
                "stage": stage,
                "label": label,
                "seed": seed,
                "prompt_id": prompt_id,
                "workflow": str(workflow_path.relative_to(self.run_dir)),
                "history": str(history_path.relative_to(self.run_dir)),
                "workflow_sha256": sha256_file(workflow_path),
                "output": output,
            }
        )
        self.save_manifest()
        return output

    async def run_qc_stage(self, stage, runtime_values, label, seed, parser):
        correction = ""
        attempts = self.config["quality_control"]["max_regeneration_rounds"]
        for attempt in range(attempts):
            attempt_seed = seed
            if attempt:
                attempt_seed = derive_seed(
                    self.base_seed,
                    f"{stage}_parse_retry",
                    label,
                    attempt=attempt,
                )
            values = dict(runtime_values)
            values["seed"] = attempt_seed
            if correction:
                values["prompt"] = (
                    runtime_values["prompt"]
                    + "\n\nYour previous response failed strict validation: "
                    + correction
                    + " Return exactly the requested JSON object and no prose."
                )
            attempt_label = label if not attempt else f"{label}_parse_retry_{attempt + 1}"
            raw_response = await self.run_stage(
                stage,
                values,
                attempt_label,
                attempt_seed,
            )
            try:
                return parser(raw_response)
            except PipelineError as error:
                correction = str(error)
                self.manifest["qc_parse_failures"].append(
                    {
                        "stage": stage,
                        "label": label,
                        "attempt": attempt + 1,
                        "seed": attempt_seed,
                        "error": correction,
                    }
                )
                self.save_manifest()
                logging.warning(
                    "%s:%s returned invalid QC JSON (%d/%d): %s",
                    stage,
                    label,
                    attempt + 1,
                    attempts,
                    error,
                )
        raise PipelineError(
            f"{stage}:{label} returned invalid QC JSON after {attempts} attempts: {correction}"
        )

    async def preserve_artifact(self, descriptor, category, stem):
        suffix = Path(descriptor["filename"]).suffix.lower() or ".bin"
        destination = self.run_dir / "artifacts" / category / f"{slugify(stem)}{suffix}"
        if destination.exists():
            destination = destination.with_name(f"{destination.stem}_{uuid.uuid4().hex[:8]}{suffix}")
        await self.client.download(descriptor, destination)
        saved = copy.deepcopy(descriptor)
        saved["local_path"] = str(destination)
        saved["sha256"] = sha256_file(destination)
        saved["bytes"] = destination.stat().st_size
        return saved

    def validate_plan_mode(self, plan):
        configured_topic = " ".join(self.config["project"]["topic"].split()).casefold()
        planned_topic = " ".join(plan["topic"].split()).casefold()
        if planned_topic != configured_topic:
            raise ValueError(
                f"plan.topic must match the configured topic '{self.config['project']['topic']}', "
                f"got '{plan['topic']}'."
            )
        configured_style = self.config["project"]["hook_style"]
        selected_style = plan["selected_hook"]["style"]
        if configured_style != "auto" and selected_style != configured_style:
            raise ValueError(
                f"selected_hook.style must be '{configured_style}' for this configured run, got '{selected_style}'."
            )

    async def generate_plan(self, plan_path=None):
        if plan_path is not None:
            raw_response = Path(plan_path).read_text(encoding="utf-8-sig")
            try:
                plan = self.reel_nodes.parse_choose_one_plan(raw_response)
                self.validate_plan_mode(plan)
            except ValueError as error:
                raise PipelineError(f"Supplied plan is invalid: {error}") from error
            self.manifest["planning_attempts"].append(
                {"source": str(Path(plan_path).resolve()), "accepted": True}
            )
        else:
            prompt_path = root_path(self.config["paths"]["planner_prompt"])
            base_prompt = render_template(
                prompt_path,
                {
                    "TOPIC": self.config["project"]["topic"],
                    "HOOK_STYLE": self.config["project"]["hook_style"],
                    "VISUAL_DIRECTION": self.config["creative"]["visual_direction"],
                },
            )
            correction = ""
            plan = None
            for attempt in range(self.config["quality_control"]["max_regeneration_rounds"]):
                seed = derive_seed(self.base_seed, "planning", attempt=attempt)
                prompt = base_prompt + correction
                raw_response = await self.run_stage(
                    "planning",
                    {"prompt": prompt, "seed": seed},
                    f"attempt_{attempt + 1}",
                    seed,
                )
                raw_path = self.run_dir / "planning" / f"raw_attempt_{attempt + 1}.txt"
                atomic_text(raw_path, raw_response + "\n")
                attempt_record = {
                    "attempt": attempt + 1,
                    "seed": seed,
                    "raw_response": str(raw_path.relative_to(self.run_dir)),
                }
                try:
                    plan = self.reel_nodes.parse_choose_one_plan(raw_response)
                    self.validate_plan_mode(plan)
                except ValueError as error:
                    plan = None
                    attempt_record["accepted"] = False
                    attempt_record["validation_error"] = str(error)
                    correction = (
                        "\n\nYour previous response failed validation: "
                        + str(error)
                        + " Return a fully corrected JSON object only."
                    )
                else:
                    attempt_record["accepted"] = True
                    self.manifest["planning_attempts"].append(attempt_record)
                    break
                self.manifest["planning_attempts"].append(attempt_record)
                self.save_manifest()
            if plan is None:
                raise PipelineError("LLM planning exhausted all validation attempts.")

        self.plan = plan
        self.manifest["plan"] = plan
        self.manifest["captions"] = self.reel_nodes.choose_one_captions(plan)
        atomic_json(self.run_dir / "plan.json", plan)
        atomic_json(self.run_dir / "captions.json", self.manifest["captions"])
        self.save_manifest()
        return plan

    def qc_settings(self):
        quality = self.config["quality_control"]
        return (
            quality["minimum_total_score"],
            quality["hard_failures"],
            quality["max_regeneration_rounds"],
        )

    async def generate_image_choice(self, choice, comparison_round=0, comparison_feedback=""):
        minimum_score, hard_failures, max_rounds = self.qc_settings()
        seeds_per_choice = self.config["project"]["seeds_per_choice"]
        candidates = []
        correction = comparison_feedback.strip()
        choice_id = choice["id"]
        for attempt in range(max_rounds):
            accepted = []
            round_candidates = []
            for candidate_index in range(seeds_per_choice):
                seed_attempt = comparison_round * max_rounds + attempt
                seed = derive_seed(self.base_seed, "image", choice_id, candidate_index, seed_attempt)
                prompt_parts = [choice["keyframe_prompt"], self.keyframe_suffix]
                if correction:
                    prompt_parts.append(f"QC correction: {correction}")
                prompt = "\n\n".join(prompt_parts)
                label = f"{choice_id}_r{comparison_round + 1}_a{attempt + 1}_c{candidate_index + 1}"
                descriptor = await self.run_stage(
                    "image",
                    {
                        "prompt": prompt,
                        "negative_prompt": self.plan["negative_prompt"],
                        "seed": seed,
                        "width": self.config["generation"]["keyframe_width"],
                        "height": self.config["generation"]["keyframe_height"],
                        "filename_prefix": f"ChooseOne/{self.run_id}/images/{label}",
                    },
                    label,
                    seed,
                )
                artifact = await self.preserve_artifact(descriptor, "image_candidates", label)
                qc_seed = derive_seed(self.base_seed, "image_qc", choice_id, candidate_index, seed_attempt)
                qc_prompt = render_template(
                    root_path(self.config["paths"]["image_qc_prompt"]),
                    {
                        "CHOICE_ID": choice_id,
                        "DISPLAY_NAME": choice["display_name"],
                        "CORE_CONCEPT": choice["core_concept"],
                        "SEED": seed,
                    },
                )
                qc = await self.run_qc_stage(
                    "image_qc",
                    {"prompt": qc_prompt, "image": descriptor["comfy_path"], "seed": qc_seed},
                    label,
                    qc_seed,
                    lambda raw_response: parse_qc_response(
                        raw_response,
                        choice_id,
                        seed,
                        minimum_score,
                        hard_failures,
                        IMAGE_QC_SCORE_FIELDS,
                    ),
                )
                candidate = {
                    "seed": seed,
                    "attempt": attempt + 1,
                    "candidate_index": candidate_index + 1,
                    "prompt": prompt,
                    "artifact": artifact,
                    "qc": qc,
                }
                candidates.append(candidate)
                round_candidates.append(candidate)
                if qc["accepted"]:
                    accepted.append(candidate)
            self.manifest["image_candidates"].setdefault(choice_id, []).extend(round_candidates)
            self.save_manifest()
            if accepted:
                selected = max(accepted, key=lambda item: item["qc"]["total_score"])
                self.manifest["selected_images"][choice_id] = selected
                self.save_manifest()
                return selected
            best = max(round_candidates, key=lambda item: item["qc"]["total_score"])
            correction = best["qc"]["corrective_prompt"].strip()
        raise PipelineError(f"No image candidate passed QC for {choice_id}.")

    async def generate_all_images(self):
        selected = {}
        for choice in self.plan["choices"]:
            selected[choice["id"]] = await self.generate_image_choice(choice)

        if not self.config["quality_control"].get("comparison_enabled", False):
            return selected
        max_rounds = self.config["quality_control"]["max_regeneration_rounds"]
        for comparison_round in range(max_rounds + 1):
            seed = derive_seed(self.base_seed, "comparison_qc", attempt=comparison_round)
            prompt = render_template(
                root_path(self.config["paths"]["comparison_qc_prompt"]),
                {"TOPIC": self.config["project"]["topic"]},
            )
            runtime = {"prompt": prompt, "seed": seed}
            for index in range(1, 5):
                runtime[f"image_{index}"] = selected[f"choice_{index}"]["artifact"]["comfy_path"]
            qc = await self.run_qc_stage(
                "comparison_qc",
                runtime,
                f"round_{comparison_round + 1}",
                seed,
                lambda raw_response: parse_comparison_response(
                    raw_response,
                    self.config["quality_control"]["maximum_cross_choice_similarity"],
                    self.config["quality_control"]["hard_failures"],
                ),
            )
            self.manifest["comparison_qc"].append(qc)
            self.save_manifest()
            if qc["accepted"]:
                return selected
            if comparison_round == max_rounds:
                break
            regenerate_ids = list(dict.fromkeys(qc["regenerate_choice_ids"]))
            if not regenerate_ids:
                raise PipelineError("Cross-choice QC rejected the set without naming choices to regenerate.")
            choice_by_id = {choice["id"]: choice for choice in self.plan["choices"]}
            for choice_id in regenerate_ids:
                selected[choice_id] = await self.generate_image_choice(
                    choice_by_id[choice_id],
                    comparison_round=comparison_round + 1,
                    comparison_feedback=qc["corrective_prompt"],
                )
        raise PipelineError("Cross-choice QC exhausted all regeneration rounds.")

    def choice_video_duration(self, choice_id):
        index = int(choice_id.rsplit("_", 1)[1])
        if index == 4:
            return 22.0 - 14.1
        return 4.3 + float(self.config["generation"]["transition_seconds"])

    async def generate_video_choice(self, choice, selected_image):
        minimum_score, hard_failures, max_rounds = self.qc_settings()
        candidate_count = self.config["project"]["video_candidates_per_choice"]
        choice_id = choice["id"]
        candidates = []
        correction = ""
        duration = self.choice_video_duration(choice_id)
        source_fps = self.config["generation"]["video_fps"]
        frame_count = video_frame_count(
            duration,
            source_fps,
            self.config["generation"]["video_frame_multiple"],
            self.config["generation"]["video_frame_offset"],
        )
        for attempt in range(max_rounds):
            accepted = []
            for candidate_index in range(candidate_count):
                seed = derive_seed(self.base_seed, "video", choice_id, candidate_index, attempt)
                animation = choice["animation"]
                secondary = "; ".join(animation["secondary_motions"]) or "none"
                prompt_parts = [
                    choice["image_to_video_prompt"],
                    (
                        f"Exact motion contract: camera movement: {animation['camera_movement']}. "
                        f"Primary action: {animation['primary_action']}. "
                        f"Secondary motions, maximum two: {secondary}. "
                        f"Signature motion: {choice['signature_motion']}."
                    ),
                    (
                        "Use only those planned motions for this end transition cue, with no new action or scene: "
                        + choice["transition_description"]
                    ),
                    self.motion_suffix,
                ]
                if choice_id == self.plan["loop_instructions"]["hook_visual_choice_id"]:
                    prompt_parts.append(
                        "Begin on this exact opening visual anchor: "
                        + self.plan["loop_instructions"]["opening_visual_anchor"]
                    )
                if choice_id == "choice_4":
                    prompt_parts.append(
                        "During the final CTA portion, use a "
                        + self.plan["loop_instructions"]["transition_method"]
                        + " loop and follow these instructions: "
                        + self.plan["loop_instructions"]["closing_action"]
                        + ". "
                        + self.plan["loop_instructions"]["transition_description"]
                    )
                if correction:
                    prompt_parts.append(f"QC correction: {correction}")
                prompt = "\n\n".join(prompt_parts)
                label = f"{choice_id}_a{attempt + 1}_c{candidate_index + 1}"
                descriptor = await self.run_stage(
                    "video",
                    {
                        "prompt": prompt,
                        "negative_prompt": self.plan["negative_prompt"],
                        "image": selected_image["artifact"]["comfy_path"],
                        "seed": seed,
                        "width": self.config["generation"]["video_width"],
                        "height": self.config["generation"]["video_height"],
                        "fps": source_fps,
                        "duration_seconds": duration,
                        "frame_count": frame_count,
                        "filename_prefix": f"ChooseOne/{self.run_id}/video/{label}",
                    },
                    label,
                    seed,
                )
                artifact = await self.preserve_artifact(descriptor, "video_candidates", label)
                sample_times = [
                    round(max(0.0, min(duration - 0.05, duration * fraction)), 3)
                    for fraction in (0.02, 0.25, 0.5, 0.75, 0.98)
                ]
                contact_sheet_path = render_video_contact_sheet(
                    Path(artifact["local_path"]),
                    self.run_dir / "artifacts" / "video_qc_inputs" / f"{label}.png",
                    sample_times,
                )
                qc_input = await self.client.upload(
                    contact_sheet_path,
                    f"ChooseOne/{self.run_id}/video_qc",
                )
                qc_input_record = {
                    "choice_id": choice_id,
                    "label": label,
                    "local_path": str(contact_sheet_path),
                    "sha256": sha256_file(contact_sheet_path),
                    "sample_times": sample_times,
                }
                self.manifest["video_qc_inputs"].append(qc_input_record)
                self.save_manifest()
                qc_seed = derive_seed(self.base_seed, "video_qc", choice_id, candidate_index, attempt)
                qc_prompt = render_template(
                    root_path(self.config["paths"]["video_qc_prompt"]),
                    {
                        "CHOICE_ID": choice_id,
                        "DISPLAY_NAME": choice["display_name"],
                        "MOTION_PROMPT": prompt,
                        "SEED": seed,
                        "SAMPLE_TIMES": ", ".join(f"{value:.2f}s" for value in sample_times),
                    },
                )
                qc = await self.run_qc_stage(
                    "video_qc",
                    {"prompt": qc_prompt, "image": qc_input["comfy_path"], "seed": qc_seed},
                    label,
                    qc_seed,
                    lambda raw_response: parse_qc_response(
                        raw_response,
                        choice_id,
                        seed,
                        minimum_score,
                        hard_failures,
                        VIDEO_QC_SCORE_FIELDS,
                    ),
                )
                candidate = {
                    "seed": seed,
                    "attempt": attempt + 1,
                    "candidate_index": candidate_index + 1,
                    "prompt": prompt,
                    "duration_seconds": duration,
                    "frame_count": frame_count,
                    "artifact": artifact,
                    "qc_contact_sheet": qc_input_record,
                    "qc": qc,
                }
                candidates.append(candidate)
                if qc["accepted"]:
                    accepted.append(candidate)
            self.manifest["video_candidates"][choice_id] = candidates
            self.save_manifest()
            if accepted:
                selected = max(accepted, key=lambda item: item["qc"]["total_score"])
                selected = await self.post_process_video(choice_id, selected)
                self.manifest["selected_videos"][choice_id] = selected
                self.save_manifest()
                return selected
            best = max(candidates, key=lambda item: item["qc"]["total_score"])
            correction = best["qc"]["corrective_prompt"].strip()
        raise PipelineError(f"No video candidate passed QC for {choice_id}.")

    async def post_process_video(self, choice_id, selected):
        descriptor = selected["artifact"]
        enabled = []
        features = self.config["features"]
        if features.get("enable_temporal_cleanup"):
            enabled.append("temporal_cleanup")
        if features.get("enable_interpolation"):
            enabled.append("interpolation")
        if features.get("enable_upscaling"):
            enabled.append("upscale")
        intermediates = []
        current_fps = self.config["generation"]["video_fps"]
        for stage_index, stage in enumerate(enabled):
            seed = derive_seed(self.base_seed, stage, choice_id, attempt=stage_index)
            label = f"{choice_id}_{stage}"
            descriptor = await self.run_stage(
                stage,
                {
                    "video": descriptor["comfy_path"],
                    "seed": seed,
                    "source_fps": current_fps,
                    "target_fps": self.config["project"]["final_fps"],
                    "width": 1080,
                    "height": 1920,
                    "filename_prefix": f"ChooseOne/{self.run_id}/post/{label}",
                },
                label,
                seed,
            )
            artifact = await self.preserve_artifact(descriptor, "post_intermediates", label)
            intermediates.append({"stage": stage, "artifact": artifact})
            descriptor = artifact
            if stage == "interpolation":
                current_fps = self.config["project"]["final_fps"]
        final_artifact = descriptor
        if not final_artifact.get("local_path"):
            final_artifact = await self.preserve_artifact(
                final_artifact,
                "selected_videos",
                f"{choice_id}_selected",
            )
        selected = copy.deepcopy(selected)
        selected["post_intermediates"] = intermediates
        selected["artifact"] = final_artifact
        return selected

    async def generate_all_videos(self, selected_images):
        selected = {}
        for choice in self.plan["choices"]:
            selected[choice["id"]] = await self.generate_video_choice(
                choice,
                selected_images[choice["id"]],
            )
        return selected

    async def generate_audio(self):
        if not self.config["features"].get("enable_audio"):
            return None, []
        music_seed = derive_seed(self.base_seed, "music")
        music_prompt = (
            self.plan["music_direction"]
            + " Original instrumental only; no dialogue, speech, singing, lyrics, artist imitation, or recognizable melody. "
            + self.plan["loop_instructions"]["audio_loop_description"]
        )
        music_descriptor = await self.run_stage(
            "music",
            {
                "prompt": music_prompt,
                "seed": music_seed,
                "duration_seconds": 22.0,
                "filename_prefix": f"ChooseOne/{self.run_id}/audio/music",
            },
            "music",
            music_seed,
        )
        music = await self.preserve_artifact(music_descriptor, "audio", "music")
        effects = []
        if self.config["features"].get("enable_sound_effects"):
            for index, choice in enumerate(self.plan["choices"]):
                seed = derive_seed(self.base_seed, "sound_effect", choice["id"])
                prompt = (
                    choice["sound_effect_description"]
                    + " Non-vocal fantasy sound effect only, no dialogue, no voice, no music, clean decay."
                )
                descriptor = await self.run_stage(
                    "sound_effect",
                    {
                        "prompt": prompt,
                        "seed": seed,
                        "duration_seconds": 2.0,
                        "filename_prefix": f"ChooseOne/{self.run_id}/audio/{choice['id']}_sfx",
                    },
                    f"{choice['id']}_sfx",
                    seed,
                )
                artifact = await self.preserve_artifact(descriptor, "audio", f"{choice['id']}_sfx")
                effects.append(
                    {
                        "choice_id": choice["id"],
                        "start_seconds": EXPECTED_TIMELINE[index + 1][1],
                        "seed": seed,
                        "prompt": prompt,
                        "artifact": artifact,
                    }
                )
        self.manifest["audio"] = {"music": music, "sound_effects": effects}
        self.save_manifest()
        return music, effects

    async def generate_cover(self):
        minimum_score, hard_failures, max_rounds = self.qc_settings()
        cover = self.plan["cover"]
        candidates = []
        correction = ""
        for attempt in range(max_rounds):
            accepted = []
            for candidate_index in range(self.config["project"]["cover_candidates"]):
                seed = derive_seed(self.base_seed, "cover", "cover", candidate_index, attempt)
                prompt_parts = [cover["prompt"], self.keyframe_suffix]
                if correction:
                    prompt_parts.append(f"QC correction: {correction}")
                prompt = "\n\n".join(prompt_parts)
                label = f"cover_a{attempt + 1}_c{candidate_index + 1}"
                descriptor = await self.run_stage(
                    "cover",
                    {
                        "prompt": prompt,
                        "negative_prompt": self.plan["negative_prompt"],
                        "seed": seed,
                        "width": self.config["generation"]["keyframe_width"],
                        "height": self.config["generation"]["keyframe_height"],
                        "filename_prefix": f"ChooseOne/{self.run_id}/cover/{label}",
                    },
                    label,
                    seed,
                )
                artifact = await self.preserve_artifact(descriptor, "cover_candidates", label)
                qc_seed = derive_seed(self.base_seed, "cover_qc", "cover", candidate_index, attempt)
                qc_prompt = render_template(
                    root_path(self.config["paths"]["image_qc_prompt"]),
                    {
                        "CHOICE_ID": "cover",
                        "DISPLAY_NAME": cover["text"],
                        "CORE_CONCEPT": cover["prompt"],
                        "SEED": seed,
                    },
                )
                qc = await self.run_qc_stage(
                    "image_qc",
                    {"prompt": qc_prompt, "image": descriptor["comfy_path"], "seed": qc_seed},
                    label,
                    qc_seed,
                    lambda raw_response: parse_qc_response(
                        raw_response,
                        "cover",
                        seed,
                        minimum_score,
                        hard_failures,
                        IMAGE_QC_SCORE_FIELDS,
                    ),
                )
                candidate = {"seed": seed, "prompt": prompt, "artifact": artifact, "qc": qc}
                candidates.append(candidate)
                if qc["accepted"]:
                    accepted.append(candidate)
            self.manifest["cover"] = {"plan": cover, "candidates": candidates}
            self.save_manifest()
            if accepted:
                selected = max(accepted, key=lambda item: item["qc"]["total_score"])
                final_path = render_cover_overlay(
                    Path(selected["artifact"]["local_path"]),
                    self.run_dir / "deliverables" / "cover.png",
                    cover["text"],
                    cover["text_safe_zone"],
                )
                self.manifest["cover"] = {
                    "plan": cover,
                    "candidates": candidates,
                    "selected": selected,
                    "final_path": str(final_path),
                    "sha256": sha256_file(final_path),
                }
                self.save_manifest()
                return final_path
            best = max(candidates, key=lambda item: item["qc"]["total_score"])
            correction = best["qc"]["corrective_prompt"].strip()
        raise PipelineError("No cover candidate passed QC.")

    async def assemble(self, selected_videos, music, sound_effects):
        video_paths = {
            choice_id: Path(selected_videos[choice_id]["artifact"]["local_path"])
            for choice_id in ("choice_1", "choice_2", "choice_3", "choice_4")
        }
        music_path = Path(music["local_path"]) if music else None
        effect_paths = [
            {
                "choice_id": effect["choice_id"],
                "start_seconds": effect["start_seconds"],
                "path": Path(effect["artifact"]["local_path"]),
            }
            for effect in sound_effects
        ]
        ass_path = write_ass_captions(self.run_dir / "post" / "captions.ass", self.plan)
        output_path = self.run_dir / "deliverables" / "choose_one.mp4"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        command = build_ffmpeg_command(
            self.config,
            self.plan,
            video_paths,
            music_path,
            effect_paths,
            ass_path,
            output_path,
        )
        atomic_json(self.run_dir / "post" / "ffmpeg_command.json", command)
        logging.info("Assembling final 1080x1920 H.264 video")
        completed = subprocess.run(
            command,
            cwd=self.run_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        atomic_text(self.run_dir / "post" / "ffmpeg.log", completed.stderr)
        if completed.returncode != 0 or not output_path.is_file():
            tail = "\n".join(completed.stderr.splitlines()[-20:])
            raise PipelineError(f"FFmpeg assembly failed with exit code {completed.returncode}:\n{tail}")
        probe = probe_delivery(output_path)
        validate_delivery(probe, audio_expected=music is not None)
        self.manifest["final"] = {
            "path": str(output_path),
            "sha256": sha256_file(output_path),
            "bytes": output_path.stat().st_size,
            "probe": probe,
            "ffmpeg_command": str((self.run_dir / "post" / "ffmpeg_command.json").relative_to(self.run_dir)),
            "captions": str(ass_path.relative_to(self.run_dir)),
        }
        self.save_manifest()
        return output_path

    async def run_final_qc(self, final_path):
        if not self.config["quality_control"].get("final_video_enabled", False):
            return None
        sample_times = [0.1, 1.3, 5.6, 9.9, 14.2, 18.5, 21.7]
        contact_sheet_path = render_video_contact_sheet(
            final_path,
            self.run_dir / "post" / "final_qc_contact_sheet.png",
            sample_times,
        )
        uploaded = await self.client.upload(
            contact_sheet_path,
            f"ChooseOne/{self.run_id}/final_qc",
        )
        self.manifest["final_qc_input"] = {
            "local_path": str(contact_sheet_path),
            "sha256": sha256_file(contact_sheet_path),
            "sample_times": sample_times,
        }
        self.save_manifest()
        seed = derive_seed(self.base_seed, "final_qc")
        prompt = render_template(
            root_path(self.config["paths"]["final_qc_prompt"]),
            {
                "TOPIC": self.config["project"]["topic"],
                "SEED": seed,
                "SAMPLE_TIMES": ", ".join(f"{value:.2f}s" for value in sample_times),
            },
        )
        qc = await self.run_qc_stage(
            "final_qc",
            {"prompt": prompt, "image": uploaded["comfy_path"], "seed": seed},
            "final_video",
            seed,
            lambda raw_response: parse_qc_response(
                raw_response,
                "final",
                seed,
                self.config["quality_control"]["minimum_total_score"],
                self.config["quality_control"]["hard_failures"],
                FINAL_QC_SCORE_FIELDS,
            ),
        )
        self.manifest["final_qc"] = qc
        self.save_manifest()
        if not qc["accepted"]:
            raise PipelineError(
                "Final video was rejected by QC: "
                + (", ".join(qc["hard_failures"]) or qc["corrective_prompt"] or "score below threshold")
            )
        return qc

    async def run(self, plan_path=None):
        await self.generate_plan(plan_path=plan_path)
        selected_images = await self.generate_all_images()
        selected_videos = await self.generate_all_videos(selected_images)
        music, sound_effects = await self.generate_audio()
        await self.generate_cover()
        final_path = await self.assemble(selected_videos, music, sound_effects)
        await self.run_final_qc(final_path)
        self.manifest["status"] = "complete"
        self.manifest["completed_at_unix"] = time.time()
        self.save_manifest()
        return final_path


def create_run_directory(config):
    runs_root = root_path(config["paths"]["runs_directory"]).resolve()
    runs_root.mkdir(parents=True, exist_ok=True)
    timestamp = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
    run_id = f"{timestamp}_{slugify(config['project']['topic'])}_{uuid.uuid4().hex[:8]}"
    run_dir = runs_root / run_id
    run_dir.mkdir()
    return run_dir


def configure_logging(run_dir=None, verbose=False):
    handlers = [logging.StreamHandler()]
    if run_dir is not None:
        handlers.append(logging.FileHandler(run_dir / "run.log", encoding="utf-8"))
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=handlers,
        force=True,
    )


async def async_main(args):
    config_path = Path(args.config).resolve()
    config = validate_config(load_json(config_path))
    if args.topic:
        config["project"]["topic"] = args.topic.strip()
        validate_config(config)
    if args.base_seed is not None:
        config["project"]["base_seed"] = args.base_seed
        validate_config(config)
    backend_file, profile = load_backend(config, args.backend)
    adapters = prepare_adapters(config, backend_file, profile, has_plan=bool(args.plan))
    controller_path = root_path(config["paths"]["controller_workflow"])
    controller_workflow = load_json(controller_path)
    if not isinstance(controller_workflow.get("nodes"), list) or not isinstance(
        controller_workflow.get("groups"), list
    ):
        raise PipelineError("The controller workflow is not an importable ComfyUI UI workflow.")
    reel_nodes = load_choose_one_nodes()

    if args.dry_run:
        configure_logging(verbose=args.verbose)
        logging.info("Configuration is valid for topic: %s", config["project"]["topic"])
        logging.info("Enabled stages: %s", ", ".join(adapters))
        for stage, adapter in adapters.items():
            logging.info("%s -> %s", stage, adapter["workflow_path"])
        return 0

    run_dir = None
    if not args.validate_only:
        run_dir = create_run_directory(config)
    configure_logging(run_dir=run_dir, verbose=args.verbose)
    async with ComfyClient(config["server"]) as client:
        object_info = await client.preflight(adapters)
        missing_controller_nodes = [
            class_type
            for class_type in ("FantasyChooseOnePrompt", "FantasyChooseOnePlanParser")
            if class_type not in object_info
        ]
        if missing_controller_nodes:
            raise PipelineError(
                "ComfyUI has not loaded the Choose One custom nodes: "
                + ", ".join(missing_controller_nodes)
                + ". Restart the video worktree's ComfyUI server."
            )
        if args.validate_only:
            logging.info("ComfyUI preflight passed for %d enabled stages.", len(adapters))
            return 0
        atomic_json(run_dir / "resolved_config.json", config)
        shutil.copy2(config_path, run_dir / "source_config.json")
        shutil.copy2(backend_file, run_dir / "backend_config.json")
        shutil.copy2(controller_path, run_dir / "controller_workflow.json")
        for stage, adapter in adapters.items():
            if adapter["ui_workflow_path"]:
                destination = run_dir / "ui_workflows" / f"{stage}.json"
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(adapter["ui_workflow_path"], destination)
        pipeline = ChooseOnePipeline(
            config,
            adapters,
            client,
            run_dir,
            controller_workflow,
            reel_nodes,
        )
        try:
            final_path = await pipeline.run(plan_path=args.plan)
        except BaseException as error:
            pipeline.manifest["status"] = "failed"
            pipeline.manifest["failed_at_unix"] = time.time()
            pipeline.manifest["error"] = str(error)
            pipeline.save_manifest()
            raise
        logging.info("Complete video: %s", final_path)
        logging.info("Run manifest: %s", run_dir / "run_manifest.json")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        description="Generate a production-ready four-choice vertical fantasy video through configurable ComfyUI API workflows."
    )
    parser.add_argument("--config", required=True, help="Path to the portable JSON configuration.")
    parser.add_argument("--backend", help="Override the backend adapter JSON path.")
    parser.add_argument("--topic", help="Override project.topic for this run.")
    parser.add_argument("--base-seed", type=int, help="Override the deterministic base seed.")
    parser.add_argument("--plan", help="Use a previously validated planner JSON response for recovery/resume.")
    parser.add_argument("--validate-only", action="store_true", help="Validate workflows, nodes, and models without queueing jobs.")
    parser.add_argument("--dry-run", action="store_true", help="Validate local configuration and workflow files without contacting ComfyUI.")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    return parser


def main():
    args = build_parser().parse_args()
    if args.validate_only and args.dry_run:
        raise SystemExit("--validate-only and --dry-run cannot be used together.")
    try:
        return asyncio.run(async_main(args))
    except KeyboardInterrupt:
        logging.error("Interrupted by user.")
        return 130
    except PipelineError as error:
        logging.error("%s", error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
