from .nodes import (
    FantasyChooseOnePlanParser,
    FantasyChooseOnePrompt,
    FantasyReelFrames,
    FantasyReelLLMPrompt,
    FantasyReelPlanParser,
    FantasyReelVideoCaptions,
)


NODE_CLASS_MAPPINGS = {
    "FantasyChooseOnePlanParser": FantasyChooseOnePlanParser,
    "FantasyChooseOnePrompt": FantasyChooseOnePrompt,
    "FantasyReelFrames": FantasyReelFrames,
    "FantasyReelLLMPrompt": FantasyReelLLMPrompt,
    "FantasyReelPlanParser": FantasyReelPlanParser,
    "FantasyReelVideoCaptions": FantasyReelVideoCaptions,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "FantasyChooseOnePlanParser": "Fantasy Choose One Plan Parser",
    "FantasyChooseOnePrompt": "Fantasy Choose One Prompt",
    "FantasyReelFrames": "Fantasy Reel Frames",
    "FantasyReelLLMPrompt": "Fantasy Reel LLM Prompt",
    "FantasyReelPlanParser": "Fantasy Reel Plan Parser",
    "FantasyReelVideoCaptions": "Fantasy Reel Video Captions",
}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
