"""Audiobook Forge — production-grade free neural TTS audiobook generator."""

from audiobook_forge.core import (
    Config,
    TextProcessor,
    Synthesizer,
    concatenate_mp3s,
    embed_metadata,
    setup_logging,
    list_voices,
    run,
)

__version__ = "1.0.0"
__all__ = [
    "Config",
    "TextProcessor",
    "Synthesizer",
    "concatenate_mp3s",
    "embed_metadata",
    "setup_logging",
    "list_voices",
    "run",
]
