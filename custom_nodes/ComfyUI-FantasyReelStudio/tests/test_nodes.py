import importlib.util
import json
import unittest
from pathlib import Path


MODULE_PATH = Path(__file__).resolve().parents[1] / "nodes.py"
SPEC = importlib.util.spec_from_file_location("fantasy_reel_studio_nodes", MODULE_PATH)
reel_nodes = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reel_nodes)


def valid_choose_one_plan():
    choices = []
    for index in range(1, 5):
        choices.append(
            {
                "id": f"choice_{index}",
                "display_name": f"Star Gift {index}",
                "core_concept": f"distinct magical ability {index}",
                "identity": f"personality identity {index}",
                "visual_representation": f"one readable magical action {index}",
                "environment_scene": f"detailed fantasy environment {index}",
                "materials": ["crystal"],
                "colors": ["violet"],
                "magical_effects": ["orbiting sparks"],
                "character_mode": "mystical_nonhuman",
                "signature_motion": "a controlled pulse",
                "animation": {
                    "camera_movement": "slow push in",
                    "primary_action": "the crystal opens",
                    "secondary_motions": ["two sparks orbit"],
                    "continuity_constraints": [
                        "No scene change",
                        "Stable geometry",
                        "No uncontrolled morphing",
                    ],
                },
                "benefit": f"benefit {index}",
                "viewer_reason": f"reason {index}",
                "keyframe_prompt": f"text-free vertical fantasy keyframe {index}",
                "image_to_video_prompt": f"controlled motion prompt {index}",
                "sound_effect_description": f"non-vocal chime {index}",
                "transition_description": f"magical transition {index}",
            }
        )
    return {
        "schema_version": "1",
        "topic": "superpowers",
        "topic_labels": {"singular": "superpower", "plural": "superpowers"},
        "hooks": {
            "identity": "Which superpower fits you?",
            "commitment": "Choose your forever superpower.",
        },
        "selected_hook": {"style": "identity", "text": "Which superpower fits you?"},
        "choices": choices,
        "negative_prompt": "no text, no realistic humans, no flicker",
        "music_direction": "original instrumental fantasy music, no voices",
        "comment_cta": {"text": "Name your power.", "intent": "comment_choice_name"},
        "loop_instructions": {
            "hook_visual_choice_id": "choice_1",
            "opening_visual_anchor": "a stable crystal silhouette",
            "closing_action": "the glow returns to the opening pose",
            "transition_method": "crossfade",
            "transition_description": "blend the final crystal into the first frame",
            "audio_loop_description": "resolve into the opening bell without a click",
        },
        "cover": {
            "dominant_choice_id": "choice_1",
            "edge_hint_choice_ids": ["choice_2", "choice_3"],
            "prompt": "text-free fantasy cover with one dominant crystal",
            "text": "CHOOSE YOUR POWER",
            "text_safe_zone": "top",
        },
    }


class PlanParserTests(unittest.TestCase):
    def test_parses_markdown_fence(self):
        response = """Here is the plan:
```json
{
  "prompts": ["moonlit tower", "forest gate"],
  "titles": ["The Tower", "The Gate"],
  "music_prompt": "Original instrumental fantasy cue",
  "video_prompts": ["slow push in", "gentle pan right"]
}
```
"""
        plan = reel_nodes.parse_llm_plan(response)
        self.assertEqual(plan["titles"], ["The Tower", "The Gate"])

    def test_rejects_mismatched_arrays(self):
        response = json.dumps(
            {
                "prompts": ["one", "two"],
                "titles": ["only one"],
                "music_prompt": "instrumental",
                "video_prompts": ["move one", "move two"],
            }
        )
        with self.assertRaisesRegex(ValueError, "equal lengths"):
            reel_nodes.parse_llm_plan(response)

    def test_rejects_top_level_array(self):
        response = json.dumps(
            [
                {
                    "prompts": ["one"],
                    "titles": ["title"],
                    "music_prompt": "instrumental",
                    "video_prompts": ["slow zoom"],
                }
            ]
        )
        with self.assertRaisesRegex(ValueError, "one JSON object"):
            reel_nodes.parse_llm_plan(response)

    def test_node_outputs_json_arrays(self):
        response = json.dumps(
            {
                "prompts": ["one"],
                "titles": ["A title"],
                "music_prompt": "instrumental",
                "video_prompts": ["slow zoom"],
            }
        )
        prompts, titles, music, video = reel_nodes.FantasyReelPlanParser().parse(response)
        self.assertEqual(json.loads(prompts), ["one"])
        self.assertEqual(json.loads(titles), ["A title"])
        self.assertEqual(music, "instrumental")
        self.assertEqual(json.loads(video), ["slow zoom"])

    def test_normalizes_rich_card_storyboard(self):
        response = json.dumps(
            {
                "project_title": "Night Rail",
                "cards": [
                    {
                        "card": 1,
                        "overlay_text": "Choose Your Stop",
                        "image_prompt": "moonlit fantasy station, no text",
                        "motion_prompt": "slow push in, no cuts",
                    },
                    {
                        "card": 2,
                        "role": "choice_establishing",
                        "choice_name": "Ember Archive",
                        "overlay_text": "",
                        "image_prompt": "amber library platform, no text",
                        "motion_prompt": "gentle lateral parallax, no cuts",
                    },
                ],
                "music_prompt": "Original instrumental fantasy cue",
            }
        )
        plan = reel_nodes.parse_llm_plan(response)
        self.assertEqual(plan["titles"], ["Choose Your Stop", "Ember Archive"])
        self.assertEqual(plan["prompts"][1], "amber library platform, no text")
        self.assertEqual(plan["video_prompts"][0], "slow push in, no cuts")

    def test_rich_card_storyboard_reports_missing_card_field(self):
        response = json.dumps(
            {
                "cards": [
                    {
                        "overlay_text": "Choose",
                        "image_prompt": "moonlit station",
                    }
                ],
                "music_prompt": "instrumental",
            }
        )
        with self.assertRaisesRegex(ValueError, "card 1 field 'motion_prompt'"):
            reel_nodes.parse_llm_plan(response)


class FrameHelperTests(unittest.TestCase):
    def test_empty_titles_disable_captions_for_whole_batch(self):
        self.assertEqual(reel_nodes._parse_titles("[]", 3), ["", "", ""])

    def test_title_count_is_validated(self):
        with self.assertRaisesRegex(ValueError, "expected 2, got 1"):
            reel_nodes._parse_titles('["one"]', 2)

    def test_transition_overlap_preserves_scene_interior(self):
        self.assertEqual(reel_nodes._transition_overlaps([12, 8, 12], 9), [3, 3])

    def test_alternate_motion_is_deterministic(self):
        motions = [reel_nodes._resolved_motion("alternate", index) for index in range(5)]
        self.assertEqual(motions, ["zoom_in", "pan_right", "zoom_out", "pan_left", "zoom_in"])

    def test_timed_captions_are_validated_and_normalized(self):
        captions = reel_nodes._parse_timed_captions(
            '[{"text":"Board now","start_seconds":0,"end_seconds":2,"anchor":"top","y_percent":16}]',
            4.0,
        )
        self.assertEqual(captions[0]["text"], "Board now")
        self.assertEqual(captions[0]["anchor"], "top")

    def test_timed_caption_cannot_extend_past_video(self):
        with self.assertRaisesRegex(ValueError, "beyond the 2.000s video"):
            reel_nodes._parse_timed_captions(
                '[{"text":"Too long","start_seconds":0,"end_seconds":3}]',
                2.0,
            )


class PromptTests(unittest.TestCase):
    def test_prompt_requires_exact_scene_count_and_json_only(self):
        prompt = reel_nodes.FantasyReelLLMPrompt().build_prompt("dragons", 5, "storybook")[0]
        self.assertIn("exactly 5", prompt)
        self.assertIn("one valid JSON object and nothing else", prompt)
        self.assertIn("Never use photorealistic, realistic, or live-action human characters", prompt)


class ChooseOneTests(unittest.TestCase):
    def test_prompt_is_topic_driven_and_requires_four_original_choices(self):
        prompt = reel_nodes.build_choose_one_prompt("magical hobbies", "identity", "storybook")
        self.assertIn("magical hobbies", prompt)
        self.assertIn("exactly four choice objects", prompt)
        self.assertIn("do not default to bedrooms", prompt)
        self.assertIn("Never request photorealistic, realistic, or live-action humans", prompt)

    def test_plan_parser_preserves_rich_choices_and_builds_exact_timeline(self):
        plan = reel_nodes.parse_choose_one_plan(json.dumps(valid_choose_one_plan()))
        captions = reel_nodes.choose_one_captions(plan)
        self.assertEqual([choice["id"] for choice in plan["choices"]], reel_nodes.CHOOSE_ONE_CHOICE_IDS)
        self.assertEqual(captions[0]["start_seconds"], 0.0)
        self.assertEqual(captions[0]["end_seconds"], 1.2)
        self.assertEqual(captions[-1]["start_seconds"], 18.4)
        self.assertEqual(captions[-1]["end_seconds"], 22.0)

    def test_plan_parser_normalizes_signature_motion_to_primary_action(self):
        plan = reel_nodes.parse_choose_one_plan(json.dumps(valid_choose_one_plan()))
        self.assertEqual(
            plan["choices"][0]["signature_motion"],
            plan["choices"][0]["animation"]["primary_action"],
        )
        self.assertEqual(
            plan["choices"][0]["image_to_video_prompt"],
            "slow push in, the crystal opens, two sparks orbit",
        )

    def test_plan_parser_rejects_invalid_cta_length(self):
        plan = valid_choose_one_plan()
        plan["comment_cta"]["text"] = "Pick one"
        with self.assertRaisesRegex(ValueError, "three or four words"):
            reel_nodes.parse_choose_one_plan(json.dumps(plan))

    def test_plan_parser_rejects_duplicate_concepts(self):
        plan = valid_choose_one_plan()
        plan["choices"][1]["core_concept"] = plan["choices"][0]["core_concept"]
        with self.assertRaisesRegex(ValueError, "must be unique"):
            reel_nodes.parse_choose_one_plan(json.dumps(plan))

    def test_plan_parser_rejects_excess_secondary_motion(self):
        plan = valid_choose_one_plan()
        plan["choices"][0]["animation"]["secondary_motions"] = ["one", "two", "three"]
        with self.assertRaisesRegex(ValueError, "at most two"):
            reel_nodes.parse_choose_one_plan(json.dumps(plan))

    def test_plan_parser_rejects_unreadably_long_choice_name(self):
        plan = valid_choose_one_plan()
        plan["choices"][0]["display_name"] = "A" * 49
        with self.assertRaisesRegex(ValueError, "at most 48 characters"):
            reel_nodes.parse_choose_one_plan(json.dumps(plan))

    def test_plan_parser_rejects_wrapped_json(self):
        wrapped = f"```json\n{json.dumps(valid_choose_one_plan())}\n```"
        with self.assertRaisesRegex(ValueError, "exactly one valid JSON object"):
            reel_nodes.parse_choose_one_plan(wrapped)

    def test_plan_parser_rejects_arbitrary_hook_copy(self):
        plan = valid_choose_one_plan()
        plan["hooks"]["identity"] = "Enter the portal now."
        plan["selected_hook"]["text"] = plan["hooks"]["identity"]
        with self.assertRaisesRegex(ValueError, "patterns exactly"):
            reel_nodes.parse_choose_one_plan(json.dumps(plan))

    def test_plan_parser_rejects_unimplemented_match_cut_loop(self):
        plan = valid_choose_one_plan()
        plan["loop_instructions"]["transition_method"] = "match_cut"
        with self.assertRaisesRegex(ValueError, "must be crossfade"):
            reel_nodes.parse_choose_one_plan(json.dumps(plan))

    def test_choose_one_node_exposes_generation_outputs(self):
        outputs = reel_nodes.FantasyChooseOnePlanParser().parse(json.dumps(valid_choose_one_plan()))
        self.assertEqual(len(outputs), 14)
        self.assertEqual(len(json.loads(outputs[1])), 4)
        self.assertEqual(json.loads(outputs[9])[-1]["text"], "Name your power.")


if __name__ == "__main__":
    unittest.main()
