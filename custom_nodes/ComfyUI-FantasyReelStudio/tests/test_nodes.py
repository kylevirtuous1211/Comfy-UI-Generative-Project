import importlib.util
import json
import unittest
from pathlib import Path


MODULE_PATH = Path(__file__).resolve().parents[1] / "nodes.py"
SPEC = importlib.util.spec_from_file_location("fantasy_reel_studio_nodes", MODULE_PATH)
reel_nodes = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reel_nodes)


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


if __name__ == "__main__":
    unittest.main()
