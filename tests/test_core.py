"""Tests for audiobook_forge.core — Config, env vars, TextProcessor."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))


def test_config_defaults():
    from audiobook_forge.core import Config
    cfg = Config()
    assert cfg.voice == "en-US-GuyNeural"
    assert cfg.output_dir == "./audiobook_output"
    assert cfg.chunk_size == 3000
    assert cfg.max_concurrent == 5
    assert cfg.log_level == "INFO"
    assert cfg.resume is True
    assert cfg.normalize_audio is False


def test_config_env_override(monkeypatch):
    monkeypatch.setenv("AUDIOBOOK_VOICE", "en-GB-LibbyNeural")
    monkeypatch.setenv("AUDIOBOOK_CHUNK_SIZE", "1500")
    monkeypatch.setenv("AUDIOBOOK_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("AUDIOBOOK_NORMALIZE", "true")
    monkeypatch.setenv("AUDIOBOOK_RESUME", "false")

    if "audiobook_forge.core" in sys.modules:
        del sys.modules["audiobook_forge.core"]
    if "audiobook_forge" in sys.modules:
        del sys.modules["audiobook_forge"]

    from audiobook_forge.core import Config
    cfg = Config()
    assert cfg.voice == "en-GB-LibbyNeural"
    assert cfg.chunk_size == 1500
    assert cfg.log_level == "DEBUG"
    assert cfg.normalize_audio is True
    assert cfg.resume is False


def test_config_from_yaml(tmp_path):
    if "audiobook_forge.core" in sys.modules:
        del sys.modules["audiobook_forge.core"]

    from audiobook_forge.core import Config
    f = tmp_path / "cfg.yaml"
    f.write_text("voice: en-AU-NatashaNeural\nchunk_size: 2000\nlog_level: WARNING\n")
    cfg = Config.from_yaml(f)
    assert cfg.voice == "en-AU-NatashaNeural"
    assert cfg.chunk_size == 2000
    assert cfg.log_level == "WARNING"


def test_chunk_empty():
    from audiobook_forge.core import TextProcessor
    assert TextProcessor.chunk("") == []
    assert TextProcessor.chunk("   ") == []


def test_chunk_single():
    from audiobook_forge.core import TextProcessor
    assert TextProcessor.chunk("Short sentence.") == ["Short sentence."]


def test_chunk_splits():
    from audiobook_forge.core import TextProcessor
    text = "Hello world. " * 20
    chunks = TextProcessor.chunk(text, max_chars=50)
    assert len(chunks) > 1


def test_clean_strips_markdown():
    from audiobook_forge.core import TextProcessor
    md = "# Heading\n\n**Bold** and *italic* and `code`."
    result = TextProcessor.clean(md)
    assert "#" not in result
    assert "**" not in result
    assert "`" not in result
    assert "Bold" in result


def test_dotenv_files_exist():
    root = Path(__file__).parent.parent
    assert (root / ".env").exists(), ".env missing"
    assert (root / ".env.example").exists(), ".env.example missing"
