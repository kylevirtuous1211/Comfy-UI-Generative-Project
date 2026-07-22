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

    def test_positive_keyframe_suffix_does_not_name_device_artifacts(self):
        suffix_path = EXAMPLE_CONFIG.parents[3] / self.config["paths"]["keyframe_suffix"]
        suffix = suffix_path.read_text(encoding="utf-8").lower()
        self.assertIn("edge-to-edge", suffix)
        for term in ("phone", "tablet", "device", "screen", "mockup"):
            self.assertNotIn(term, suffix)

    def test_qc_contact_sheet_samples_fill_three_column_grids(self):
        self.assertEqual(len(choose_one.VIDEO_QC_SAMPLE_FRACTIONS) % 3, 0)
        self.assertEqual(len(choose_one.FINAL_QC_SAMPLE_TIMES) % 3, 0)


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

    def test_resolves_flattened_v3_dynamic_input(self):
        adapter = {
            "name": "planning",
            "graph": {
                "3": {
                    "class_type": "TextGenerate",
                    "inputs": {"sampling_mode": "on", "sampling_mode.seed": 0},
                }
            },
            "values": {},
            "bindings": {
                "seed": {
                    "node_id": "3",
                    "class_type": "TextGenerate",
                    "input": "sampling_mode.seed",
                }
            },
        }
        graph = choose_one.resolved_graph(adapter, {"seed": 42})
        self.assertEqual(graph["3"]["inputs"]["sampling_mode.seed"], 42)
        self.assertEqual(adapter["graph"]["3"]["inputs"]["sampling_mode.seed"], 0)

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

    def test_positive_plan_prompts_reject_exclusion_terms(self):
        pipeline = object.__new__(choose_one.ChooseOnePipeline)
        pipeline.config = {"project": {"topic": "fantasy colleges", "hook_style": "identity"}}
        plan = {
            "topic": "fantasy colleges",
            "topic_labels": {"singular": "fantasy college", "plural": "fantasy colleges"},
            "selected_hook": {"style": "identity"},
            "choices": [
                {
                    "id": f"choice_{index}",
                    "character_mode": "none",
                    "keyframe_prompt": "glowing castle with no phones" if index == 2 else "glowing castle",
                    "image_to_video_prompt": "slow forward dolly through coherent architecture",
                    "signature_motion": "ribbons of light orbit the tallest spire",
                    "animation": {
                        "camera_movement": "slow forward dolly",
                        "primary_action": "ribbons of light orbit the tallest spire",
                        "secondary_motions": ["clouds drift past the towers"],
                    },
                    "transition_description": "soft crossfade",
                }
                for index in range(1, 5)
            ],
            "loop_instructions": {
                "hook_visual_choice_id": "choice_1",
                "opening_visual_anchor": "the tallest spire centered against dawn",
                "closing_action": "the camera settles on the tallest spire",
                "transition_description": "soft crossfade into the dawn composition",
            },
            "cover": {"prompt": "one glowing castle", "text": "CHOOSE YOUR COLLEGE"},
        }
        with self.assertRaisesRegex(ValueError, "choice_2.keyframe_prompt"):
            pipeline.validate_plan_mode(plan)

    def test_visual_prompt_rejects_embedded_readable_text(self):
        with self.assertRaisesRegex(ValueError, "embedded readable text"):
            choose_one.validate_visual_prompt(
                "choice_1.keyframe_prompt", "ancient book revealing glowing golden text"
            )

    def test_mystical_nonhuman_mode_requires_explicit_creature(self):
        choice = {
            "id": "choice_1",
            "character_mode": "mystical_nonhuman",
            "keyframe_prompt": "a shadowy silhouette figure weaving silver threads",
        }
        with self.assertRaisesRegex(ValueError, "specific non-human creature"):
            choose_one.validate_character_mode(choice)

    def test_mystical_nonhuman_mode_accepts_explicit_nonhuman_creature(self):
        choose_one.validate_character_mode(
            {
                "id": "choice_1",
                "character_mode": "mystical_nonhuman",
                "keyframe_prompt": "an original non-human crystal fox creature in a moonlit grove",
            }
        )

    def test_none_mode_accepts_creature_material_motif(self):
        for prompt in (
            "a dragon-etched blade with a phoenix hilt in an empty forge",
            "a cat-eye gemstone in an empty moonlit vault",
            "a serpent-coiled guard on a sword in an empty forge",
            "a wolf-head pommel beside a bird relief in an empty vault",
            "a beast-shaped shield in an empty armory",
            "a phoenix-glass inlay in an empty temple",
            "phoenix feathers decorate the hilt in an empty forge",
            "an owl-shaped observatory beneath the stars",
            "a dragon-shaped cottage in an empty valley",
            "a serpent-carved wand on a marble plinth",
            "a phoenix-etched spellbook in an empty library",
            "a fox-shaped airship above the clouds",
            "a raven-shaped tower on a distant cliff",
        ):
            choose_one.validate_character_mode(
                {
                    "id": "choice_1",
                    "character_mode": "none",
                    "keyframe_prompt": prompt,
                }
            )

    def test_none_mode_rejects_living_creature_action(self):
        for choice in (
            {
                "id": "choice_1",
                "character_mode": "none",
                "keyframe_prompt": "a serpent coils around a sword in an empty forge",
            },
            {
                "id": "choice_1",
                "character_mode": "none",
                "keyframe_prompt": "phoenix glass in an empty forge",
                "image_to_video_prompt": "the phoenix glass perches and spreads its wings",
            },
            {
                "id": "choice_1",
                "character_mode": "none",
                "keyframe_prompt": "phoenix feathers spread as it takes flight",
            },
            {
                "id": "choice_1",
                "character_mode": "none",
                "keyframe_prompt": "a dragon statue turns its head toward the gate",
            },
            {
                "id": "choice_1",
                "character_mode": "none",
                "keyframe_prompt": "an empty moonlit grove",
                "animation": {
                    "primary_action": "a fox circles the sword",
                    "secondary_motions": [],
                },
            },
        ):
            with self.subTest(choice=choice):
                with self.assertRaisesRegex(ValueError, "character-free"):
                    choose_one.validate_character_mode(choice)

    def test_none_mode_rejects_human_role_and_body_part(self):
        for prompt in ("a wizard beside the portal", "a gloved hand holding the sword"):
            with self.subTest(prompt=prompt):
                with self.assertRaisesRegex(ValueError, "character-free"):
                    choose_one.validate_character_mode(
                        {
                            "id": "choice_1",
                            "character_mode": "none",
                            "keyframe_prompt": prompt,
                        }
                    )

    def test_positive_prompt_allows_topic_device(self):
        choose_one.validate_visual_prompt(
            "choice_1.keyframe_prompt",
            "an enchanted phone of moon glass floating in a celestial workshop",
        )

    def test_mystical_mode_requires_specific_creature_noun(self):
        for prompt in (
            "an original non-human luminous form in a moonlit grove",
            "an original non-human luminous creature in a moonlit grove",
        ):
            with self.subTest(prompt=prompt):
                with self.assertRaisesRegex(ValueError, "specific non-human creature"):
                    choose_one.validate_character_mode(
                        {
                            "id": "choice_1",
                            "character_mode": "mystical_nonhuman",
                            "keyframe_prompt": prompt,
                        }
                    )

    def test_mystical_mode_accepts_varied_creature_species(self):
        for species in ("unicorn", "otter", "turtle", "koi", "pegasus", "axolotl"):
            with self.subTest(species=species):
                choose_one.validate_character_mode(
                    {
                        "id": "choice_1",
                        "character_mode": "mystical_nonhuman",
                        "keyframe_prompt": f"an original non-human {species} creature in a moonlit grove",
                    }
                )

    def test_cute_anime_mode_requires_character_phrase(self):
        with self.assertRaisesRegex(ValueError, "cute anime-style character"):
            choose_one.validate_character_mode(
                {
                    "id": "choice_1",
                    "character_mode": "cute_anime",
                    "keyframe_prompt": "an ornate anime-style sword in a moonlit forge",
                }
            )

    def test_character_mode_rejects_cross_field_style_conflicts(self):
        with self.assertRaisesRegex(ValueError, "realistic style"):
            choose_one.validate_character_mode(
                {
                    "id": "choice_1",
                    "character_mode": "cute_anime",
                    "keyframe_prompt": "a cute anime-style character in a moonlit forge",
                    "animation": {
                        "primary_action": "a live-action woman lifts the sword",
                        "secondary_motions": [],
                    },
                }
            )
        with self.assertRaisesRegex(ValueError, "anime character"):
            choose_one.validate_character_mode(
                {
                    "id": "choice_1",
                    "character_mode": "mystical_nonhuman",
                    "keyframe_prompt": "an original non-human crystal fox creature in a moonlit grove",
                    "animation": {
                        "primary_action": "a cute anime-style character waves",
                        "secondary_motions": [],
                    },
                }
            )
        for prompt in (
            "a cute anime-style character riding a non-human dragon creature",
            "a cute anime-style character riding a small dragon",
            "a cute anime-style character beside a fox",
        ):
            with self.subTest(prompt=prompt):
                with self.assertRaisesRegex(ValueError, "non-human creature"):
                    choose_one.validate_character_mode(
                        {
                            "id": "choice_1",
                            "character_mode": "cute_anime",
                            "keyframe_prompt": prompt,
                        }
                    )

    def test_mystical_mode_rejects_creature_motif_spoof(self):
        with self.assertRaisesRegex(ValueError, "specific non-human creature"):
            choose_one.validate_character_mode(
                {
                    "id": "choice_1",
                    "character_mode": "mystical_nonhuman",
                    "keyframe_prompt": "a non-human dragon-etched blade in an empty forge",
                }
            )

    def test_controlled_motion_rejects_rapid_speed(self):
        with self.assertRaisesRegex(ValueError, "slow or restrained motion"):
            choose_one.validate_controlled_motion(
                "choice_1.signature_motion", "crystal sphere spinning rapidly"
            )

    def test_editor_transition_rejects_in_scene_transformation(self):
        with self.assertRaisesRegex(ValueError, "in-scene transformation"):
            choose_one.validate_editor_transition(
                "choice_1.transition_description",
                "editor crossfades as the fox transforms into an ember turtle",
            )

    def test_required_motion_rejects_static_camera_and_subject(self):
        choice = {
            "id": "choice_4",
            "animation": {
                "camera_movement": "static wide shot",
                "primary_action": "raven sits motionless on a rock",
            },
        }
        with self.assertRaisesRegex(ValueError, "actual camera movement"):
            choose_one.validate_required_motion(choice)

    def test_required_motion_rejects_multiple_camera_movements(self):
        choice = {
            "id": "choice_4",
            "animation": {
                "camera_movement": "slow orbit and zoom forward",
                "primary_action": "the crystal pulses once",
            },
        }
        with self.assertRaisesRegex(ValueError, "exactly one camera movement"):
            choose_one.validate_required_motion(choice)

    def test_choice_motion_is_normalized_to_declared_contract(self):
        choice = {
            "id": "choice_1",
            "signature_motion": "the crystal tail flicks and reveals a light trail",
            "image_to_video_prompt": "the fox leaps, breathes fire, and spins while the camera orbits and zooms",
            "animation": {
                "camera_movement": "slow dolly forward",
                "primary_action": "the fox walks through glowing moss",
                "secondary_motions": ["ears twitch gently", "particles drift upward"],
            },
        }
        choose_one.normalize_choice_motion(choice)
        self.assertEqual(choice["signature_motion"], "the fox walks through glowing moss")
        self.assertEqual(
            choice["image_to_video_prompt"],
            "slow dolly forward, the fox walks through glowing moss, ears twitch gently, particles drift upward",
        )

    def test_cover_requires_specific_topic_noun(self):
        self.assertFalse(choose_one.cover_mentions_topic("enchanted swords", "ENCHANTED DESTINY"))
        self.assertTrue(choose_one.cover_mentions_topic("enchanted swords", "CLAIM YOUR SWORD"))
        self.assertTrue(choose_one.cover_mentions_topic("superpowers", "CHOOSE YOUR POWER"))
        self.assertTrue(choose_one.cover_mentions_topic("magical hobbies", "CHOOSE YOUR HOBBY"))

    def test_cover_rejects_unplanned_realistic_character(self):
        plan = {
            "choices": [
                {"id": f"choice_{index}", "character_mode": "none"}
                for index in range(1, 5)
            ],
            "cover": {
                "dominant_choice_id": "choice_1",
                "edge_hint_choice_ids": ["choice_2", "choice_3"],
                "prompt": "a live-action woman holding the dominant sword",
            },
        }
        with self.assertRaisesRegex(ValueError, "realistic or live-action"):
            choose_one.validate_cover_character_modes(plan)

    def test_cover_rejects_edge_character_as_dominant_subject(self):
        plan = {
            "choices": [
                {"id": "choice_1", "character_mode": "none"},
                {"id": "choice_2", "character_mode": "cute_anime"},
                {"id": "choice_3", "character_mode": "none"},
                {"id": "choice_4", "character_mode": "none"},
            ],
            "cover": {
                "dominant_choice_id": "choice_1",
                "edge_hint_choice_ids": ["choice_2", "choice_3"],
                "prompt": "a cute anime-style character as the dominant central focal subject",
            },
        }
        with self.assertRaisesRegex(ValueError, "dominant choice"):
            choose_one.validate_cover_character_modes(plan)


class QualityTests(unittest.TestCase):
    def test_continuity_metrics_cannot_clear_hard_failure(self):
        raw = json.dumps(
            {
                "choice_id": "choice_1",
                "candidate_seed": 99,
                "decision": "reject",
                "hard_failures": ["camera_jump"],
                "scores": {
                    "geometry": 0.9,
                    "subject_visibility": 0.9,
                    "concept_clarity": 0.8,
                    "motion_control": 0.3,
                    "technical_stability": 0.4,
                    "appeal": 0.9,
                },
                "corrective_prompt": "steady upward tilt",
            }
        )
        qc = choose_one.parse_qc_response(
            raw,
            "choice_1",
            99,
            0.82,
            ["camera_jump"],
            choose_one.VIDEO_QC_SCORE_FIELDS,
        )
        self.assertFalse(qc["accepted"])
        self.assertEqual(qc["hard_failures"], ["camera_jump"])

    def test_base_negative_terms_are_merged_once(self):
        merged = choose_one.merge_negative_prompt("flicker, custom artifact, FLICKER")
        self.assertEqual(merged.casefold().count("flicker"), 1)
        self.assertIn("photorealistic humans", merged)
        self.assertIn("borders", merged)
        self.assertIn("custom artifact", merged)

    def test_comparison_qc_normalizes_image_id_aliases(self):
        raw = json.dumps(
            {
                "decision": "reject",
                "hard_failures": [],
                "maximum_similarity": 0.15,
                "similar_pairs": [["image_3", "image_4"]],
                "regenerate_choice_ids": ["image_4"],
                "corrective_prompt": "distinct emerald silhouette",
            }
        )
        result = choose_one.parse_comparison_response(raw, 0.84, [])
        self.assertFalse(result["accepted"])
        self.assertEqual(result["similar_pairs"], [["choice_3", "choice_4"]])
        self.assertEqual(result["regenerate_choice_ids"], ["choice_4"])

    def test_comparison_qc_reject_requires_regeneration_target(self):
        raw = json.dumps(
            {
                "decision": "reject",
                "hard_failures": ["choices_too_similar"],
                "maximum_similarity": 0.9,
                "similar_pairs": [["choice_1", "choice_2"]],
                "regenerate_choice_ids": [],
                "corrective_prompt": "distinct silhouettes and color families",
            }
        )
        with self.assertRaisesRegex(choose_one.PipelineError, "at least one choice"):
            choose_one.parse_comparison_response(raw, 0.84, ["choices_too_similar"])

    def test_comparison_qc_accept_rejects_regeneration_instructions(self):
        raw = json.dumps(
            {
                "decision": "accept",
                "hard_failures": [],
                "maximum_similarity": 0.1,
                "similar_pairs": [],
                "regenerate_choice_ids": ["choice_4"],
                "corrective_prompt": "distinct emerald silhouette",
            }
        )
        with self.assertRaisesRegex(choose_one.PipelineError, "accept response"):
            choose_one.parse_comparison_response(raw, 0.84, [])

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

    def test_rejects_negative_corrective_prompt(self):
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
        with self.assertRaisesRegex(choose_one.PipelineError, "affirmatively"):
            choose_one.parse_qc_response(
                raw,
                "choice_1",
                99,
                0.8,
                ["flicker"],
                choose_one.IMAGE_QC_SCORE_FIELDS,
            )

    def test_rejects_fix_wording_in_corrective_prompt(self):
        for correction in (
            "fix flicker",
            "correct deformed geometry",
            "flicker-free motion",
            "deformation-free geometry",
            "textless composition",
            "resolve flicker",
            "erase text",
            "stop camera jumps",
        ):
            with self.subTest(correction=correction):
                with self.assertRaisesRegex(choose_one.PipelineError, "desired result"):
                    choose_one.validate_corrective_prompt("QC corrective_prompt", correction)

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
