from .nodes import (
    FantasyReelFrames,
    FantasyReelLLMPrompt,
    FantasyReelPlanParser,
    FantasyReelVideoCaptions,
)


NODE_CLASS_MAPPINGS = {
    "FantasyReelFrames": FantasyReelFrames,
    "FantasyReelLLMPrompt": FantasyReelLLMPrompt,
    "FantasyReelPlanParser": FantasyReelPlanParser,
    "FantasyReelVideoCaptions": FantasyReelVideoCaptions,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "FantasyReelFrames": "Fantasy Reel Frames",
    "FantasyReelLLMPrompt": "Fantasy Reel LLM Prompt",
    "FantasyReelPlanParser": "Fantasy Reel Plan Parser",
    "FantasyReelVideoCaptions": "Fantasy Reel Video Captions",
}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
