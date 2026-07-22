import copy
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


MODULE_PATH = Path(__file__).resolve().parents[1] / "choose_one.py"
SPEC = importlib.util.spec_from_file_location("choose_one_launcher", MODULE_PATH)
choose_one = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(choose_one)
EXAMPLE_CONFIG = Path(__file__).resolve().parents[1] / "config.example.json"


def minimal_plan():
    return {
        "selected_hook": {"text": "Which power fits you?"},
        "choices": [
            {"display_name": "STAR BLOOM"},
            {"display_name": "TIDE STEP"},
            {"display_name": "EMBER WING"},
            {"display_name": "MOON ECHO"},
        ],
        "comment_cta": {"text": "Name your power."},
        "loop_instructions": {
            "hook_visual_choice_id": "choice_2",
            "transition_method": "crossfade",
        },
    }


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(EXAMPLE_CONFIG.read_text(encoding="utf-8"))

    def test_example_config_has_exact_production_timeline(self):
        validated = choose_one.validate_config(copy.deepcopy(self.config))
        self.assertEqual(validated["project"]["final_resolution"], [1080, 1920])
        self.assertEqual(validated["timeline"][-1]["end_seconds"], 22.0)

    def test_rejects_shifted_timeline(self):
        self.config["timeline"][2]["start_seconds"] = 5.6
        with self.assertRaisesRegex(choose_one.PipelineError, "must start at 5.5"):
            choose_one.validate_config(self.config)

    def test_required_stages_follow_feature_flags(self):
        stages = choose_one.enabled_stages(self.config)
        self.assertIn("planning", stages)
        self.assertIn("comparison_qc", stages)
        self.assertNotIn("interpolation", stages)
        self.assertIn("upscale", stages)
        self.assertIn("sound_effect", stages)


class AdapterTests(unittest.TestCase):
    def test_resolves_nested_dynamic_input_without_mutating_template(self):
        adapter = {
            "name": "planning",
            "graph": {
                "3": {
                    "class_type": "TextGenerate",
                    "inputs": {"prompt": "old", "sampling_mode": {"seed": 0}},
                }
            },
            "values": {},
            "bindings": {
                "prompt": {"node_id": "3", "class_type": "TextGenerate", "input": "prompt"},
                "seed": {"node_id": "3", "class_type": "TextGenerate", "input": "sampling_mode.seed"},
            },
        }
        graph = choose_one.resolved_graph(adapter, {"prompt": "new", "seed": 42})
        self.assertEqual(graph["3"]["inputs"]["prompt"], "new")
        self.assertEqual(graph["3"]["inputs"]["sampling_mode"]["seed"], 42)
        self.assertEqual(adapter["graph"]["3"]["inputs"]["prompt"], "old")

    def test_seed_derivation_is_stable_and_stage_specific(self):
        first = choose_one.derive_seed(100, "image", "choice_1", 0, 0)
        self.assertEqual(first, choose_one.derive_seed(100, "image", "choice_1", 0, 0))
        self.assertNotEqual(first, choose_one.derive_seed(100, "video", "choice_1", 0, 0))

    def test_plan_topic_must_match_configured_topic(self):
        pipeline = object.__new__(choose_one.ChooseOnePipeline)
        pipeline.config = {"project": {"topic": "superpowers", "hook_style": "identity"}}
        with self.assertRaisesRegex(ValueError, "must match the configured topic"):
            pipeline.validate_plan_mode(
                {"topic": "magical swords", "selected_hook": {"style": "identity"}}
            )


class QualityTests(unittest.TestCase):
    def test_accepts_well_scored_strict_qc(self):
        raw = json.dumps(
            {
                "choice_id": "choice_1",
                "candidate_seed": 99,
                "decision": "accept",
                "hard_failures": [],
                "scores": {
                    "geometry": 0.9,
                    "subject_visibility": 0.8,
                    "concept_clarity": 0.9,
                    "composition": 0.8,
                    "technical_stability": 0.9,
                    "appeal": 0.8,
                },
                "corrective_prompt": "",
            }
        )
        result = choose_one.parse_qc_response(
            raw,
            "choice_1",
            99,
            0.8,
            ["flicker"],
            choose_one.IMAGE_QC_SCORE_FIELDS,
        )
        self.assertTrue(result["accepted"])
        self.assertAlmostEqual(result["total_score"], 0.85)

    def test_rejects_hard_failure_even_with_high_score(self):
        raw = json.dumps(
            {
                "choice_id": "choice_1",
                "candidate_seed": 99,
                "decision": "accept",
                "hard_failures": ["flicker"],
                "scores": {
                    "geometry": 1.0,
                    "subject_visibility": 1.0,
                    "concept_clarity": 1.0,
                    "composition": 1.0,
                    "technical_stability": 1.0,
                    "appeal": 1.0,
                },
                "corrective_prompt": "remove flicker",
            }
        )
        result = choose_one.parse_qc_response(
            raw,
            "choice_1",
            99,
            0.8,
            ["flicker"],
            choose_one.IMAGE_QC_SCORE_FIELDS,
        )
        self.assertFalse(result["accepted"])

    def test_rejects_missing_score_dimensions(self):
        raw = json.dumps(
            {
                "choice_id": "choice_1",
                "candidate_seed": 99,
                "decision": "accept",
                "hard_failures": [],
                "scores": {"appeal": 1.0},
                "corrective_prompt": "",
            }
        )
        with self.assertRaisesRegex(choose_one.PipelineError, "scoring dimensions"):
            choose_one.parse_qc_response(
                raw,
                "choice_1",
                99,
                0.8,
                ["flicker"],
                choose_one.IMAGE_QC_SCORE_FIELDS,
            )


class PlannerRetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_wrong_hook_style_cannot_survive_exhausted_retries(self):
        config = json.loads(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
        config["quality_control"]["max_regeneration_rounds"] = 2

        class FakeNodes:
            @staticmethod
            def parse_choose_one_plan(raw_response):
                return json.loads(raw_response)

        with tempfile.TemporaryDirectory() as directory:
            pipeline = object.__new__(choose_one.ChooseOnePipeline)
            pipeline.config = config
            pipeline.base_seed = 10
            pipeline.run_dir = Path(directory)
            pipeline.reel_nodes = FakeNodes()
            pipeline.plan = None
            pipeline.manifest = {"planning_attempts": []}
            pipeline.save_manifest = lambda: None

            async def run_stage(stage, runtime_values, label, seed):
                return json.dumps(
                    {
                        "topic": "superpowers",
                        "selected_hook": {"style": "commitment", "text": "wrong style"},
                    }
                )

            pipeline.run_stage = run_stage
            with self.assertRaisesRegex(choose_one.PipelineError, "exhausted"):
                await pipeline.generate_plan()


class QcRetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_malformed_qc_response_is_retried_without_regenerating_media(self):
        pipeline = object.__new__(choose_one.ChooseOnePipeline)
        pipeline.config = {"quality_control": {"max_regeneration_rounds": 3}}
        pipeline.base_seed = 10
        pipeline.manifest = {"qc_parse_failures": []}
        pipeline.save_manifest = lambda: None
        responses = iter(["not json", "valid"])
        calls = []

        async def run_stage(stage, runtime_values, label, seed):
            calls.append((stage, runtime_values, label, seed))
            return next(responses)

        def parser(raw_response):
            if raw_response != "valid":
                raise choose_one.PipelineError("invalid JSON")
            return {"accepted": True}

        pipeline.run_stage = run_stage
        result = await pipeline.run_qc_stage(
            "image_qc",
            {"prompt": "strict prompt", "image": "candidate.png", "seed": 20},
            "choice_1",
            20,
            parser,
        )
        self.assertTrue(result["accepted"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][3], 20)
        self.assertNotEqual(calls[1][3], 20)
        self.assertIn("previous response failed", calls[1][1]["prompt"])
        self.assertEqual(len(pipeline.manifest["qc_parse_failures"]), 1)


class PipelineFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_comparison_regeneration_is_rechecked(self):
        pipeline = object.__new__(choose_one.ChooseOnePipeline)
        pipeline.config = json.loads(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
        pipeline.config["quality_control"]["max_regeneration_rounds"] = 1
        pipeline.base_seed = 10
        pipeline.run_id = "test_run"
        pipeline.plan = {"choices": [{"id": f"choice_{index}"} for index in range(1, 5)]}
        pipeline.manifest = {"comparison_qc": []}
        pipeline.save_manifest = lambda: None
        qc_calls = 0

        async def generate_image_choice(choice, comparison_round=0, comparison_feedback=""):
            return {
                "artifact": {"comfy_path": f"{choice['id']}_round_{comparison_round}.png"}
            }

        async def run_qc_stage(stage, runtime_values, label, seed, parser):
            nonlocal qc_calls
            qc_calls += 1
            if qc_calls == 1:
                return {
                    "accepted": False,
                    "regenerate_choice_ids": ["choice_1"],
                    "corrective_prompt": "make choice one distinct",
                }
            return {"accepted": True, "regenerate_choice_ids": [], "corrective_prompt": ""}

        pipeline.generate_image_choice = generate_image_choice
        pipeline.run_qc_stage = run_qc_stage
        selected = await pipeline.generate_all_images()
        self.assertEqual(qc_calls, 2)
        self.assertEqual(selected["choice_1"]["artifact"]["comfy_path"], "choice_1_round_1.png")

    async def test_upscale_receives_interpolated_frame_rate(self):
        pipeline = object.__new__(choose_one.ChooseOnePipeline)
        pipeline.config = {
            "features": {
                "enable_temporal_cleanup": False,
                "enable_interpolation": True,
                "enable_upscaling": True,
            },
            "generation": {"video_fps": 24},
            "project": {"final_fps": 30},
        }
        pipeline.base_seed = 10
        pipeline.run_id = "test_run"
        calls = []

        async def run_stage(stage, runtime_values, label, seed):
            calls.append((stage, runtime_values))
            return {
                "filename": f"{stage}.mp4",
                "type": "output",
                "comfy_path": f"{stage}.mp4 [output]",
            }

        async def preserve_artifact(descriptor, category, stem):
            return {**descriptor, "local_path": f"C:/tmp/{descriptor['filename']}"}

        pipeline.run_stage = run_stage
        pipeline.preserve_artifact = preserve_artifact
        await pipeline.post_process_video(
            "choice_1",
            {"artifact": {"comfy_path": "source.mp4 [output]", "local_path": "C:/tmp/source.mp4"}},
        )
        self.assertEqual(calls[0][0], "interpolation")
        self.assertEqual(calls[0][1]["source_fps"], 24)
        self.assertEqual(calls[1][0], "upscale")
        self.assertEqual(calls[1][1]["source_fps"], 30)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
        self.config["post_processing"]["ffmpeg_path"] = sys.executable

    def test_ass_contains_only_hook_choices_and_comment_cta(self):
        with tempfile.TemporaryDirectory() as directory:
            path = choose_one.write_ass_captions(Path(directory) / "captions.ass", minimal_plan())
            text = path.read_text(encoding="utf-8")
        self.assertIn("Which power fits you?", text)
        self.assertIn("Name your power.", text)
        self.assertNotIn("A, B, C", text)
        self.assertEqual(text.count("Dialogue:"), 6)

    def test_ass_wraps_long_dynamic_caption(self):
        plan = minimal_plan()
        plan["selected_hook"]["text"] = "Which enchanted interdimensional traveling profession fits you?"
        with tempfile.TemporaryDirectory() as directory:
            path = choose_one.write_ass_captions(Path(directory) / "captions.ass", plan)
            text = path.read_text(encoding="utf-8")
        hook_line = next(line for line in text.splitlines() if ",Hook," in line)
        self.assertIn("\\N", hook_line)

    def test_ffmpeg_command_targets_h264_1080x1920(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            videos = {f"choice_{index}": root / f"choice_{index}.mp4" for index in range(1, 5)}
            command = choose_one.build_ffmpeg_command(
                self.config,
                minimal_plan(),
                videos,
                None,
                [],
                root / "captions.ass",
                root / "final.mp4",
            )
        joined = " ".join(str(item) for item in command)
        self.assertIn("scale=1080:1920", joined)
        self.assertIn("setpts=PTS-STARTPTS,fps=30[s0]", joined)
        self.assertIn("setpts=PTS-STARTPTS,fps=30,tpad=", joined)
        self.assertIn("fps=30[loopanchor]", joined)
        self.assertIn("libx264", command)
        self.assertIn("yuv420p", command)
        self.assertIn("-t 22.0", joined)

    def test_delivery_validation_requires_mp4_and_aac(self):
        probe = {
            "container_format": "mov,mp4,m4a,3gp,3g2,mj2",
            "width": 1080,
            "height": 1920,
            "video_duration_seconds": 22.0,
            "video_codec": "h264",
            "pixel_format": "yuv420p",
            "audio_streams": 1,
            "audio_duration_seconds": 22.0,
            "audio_codec": "aac",
        }
        choose_one.validate_delivery(probe, audio_expected=True)
        probe["audio_codec"] = "mp3"
        with self.assertRaisesRegex(choose_one.PipelineError, "AAC"):
            choose_one.validate_delivery(probe, audio_expected=True)


if __name__ == "__main__":
    unittest.main()
