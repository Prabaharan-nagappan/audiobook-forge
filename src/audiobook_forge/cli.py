"""Command-line interface for audiobook-forge."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from audiobook_forge.core import (
    Config, setup_logging, list_voices, run,
    HAS_PYDUB, HAS_MUTAGEN, HAS_TQDM,
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="audiobook-forge",
        description="Production-grade free TTS audiobook generator.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  audiobook-forge book.md\n"
            "  audiobook-forge book.md --split-episodes --voice en-GB-RyanNeural\n"
            "  audiobook-forge --list-voices\n"
            "  audiobook-forge --init-config\n"
        ),
    )
    p.add_argument("input", nargs="?", help="Input script (.md or .txt)")
    p.add_argument("--config", help="YAML config file path")
    p.add_argument("--init-config", action="store_true", help="Write example config.yaml and exit")
    p.add_argument("--list-voices", action="store_true", help="Print available voices and exit")
    p.add_argument("--locale", default="en", help="Locale prefix for --list-voices (default: en)")

    p.add_argument("--voice", help="Voice short name (e.g. en-US-GuyNeural)")
    p.add_argument("--rate", help='Speech rate e.g. "-10%%"')
    p.add_argument("--volume", help='Volume e.g. "+0%%"')
    p.add_argument("--pitch", help='Pitch e.g. "+0Hz"')

    p.add_argument("--output-dir", help="Where to write MP3 files")
    p.add_argument("--split-episodes", action="store_true", help="Split by '# EPISODE N' headings")

    p.add_argument("--chunk-size", type=int, help="Chars per TTS request")
    p.add_argument("--max-concurrent", type=int, help="Parallel TTS requests")
    p.add_argument("--no-resume", action="store_true", help="Regenerate even if chunk files exist")
    p.add_argument("--normalize", action="store_true", help="Normalize audio (needs pydub + ffmpeg)")
    p.add_argument("--log-level", choices=["DEBUG", "INFO", "WARNING", "ERROR"])

    p.add_argument("--title", help="MP3 title tag")
    p.add_argument("--author", help="MP3 artist tag")
    p.add_argument("--album", help="MP3 album tag")
    p.add_argument("--year", help="MP3 year tag")
    p.add_argument("--cover", help="Path to cover image (.jpg/.png)")

    return p


def _apply_args(cfg: Config, args: argparse.Namespace) -> Config:
    mapping = {
        "input": "input_file",
        "voice": "voice", "rate": "rate", "volume": "volume", "pitch": "pitch",
        "output_dir": "output_dir",
        "split_episodes": "split_episodes",
        "chunk_size": "chunk_size", "max_concurrent": "max_concurrent",
        "normalize": "normalize_audio", "log_level": "log_level",
        "title": "title", "author": "author", "album": "album",
        "year": "year", "cover": "cover_image",
    }
    for arg_name, cfg_name in mapping.items():
        val = getattr(args, arg_name, None)
        if val is not None and val is not False:
            setattr(cfg, cfg_name, val)
    if args.no_resume:
        cfg.resume = False
    return cfg


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.init_config:
        path = Path("config.yaml")
        path.write_text(Config.example_yaml())
        print(f"Wrote example config to {path.resolve()}")
        return 0

    if args.list_voices:
        try:
            asyncio.run(list_voices(args.locale))
        except Exception as e:
            print(f"Could not fetch voice list: {e}", file=sys.stderr)
            return 1
        return 0

    cfg = Config.from_yaml(Path(args.config)) if args.config else Config()
    cfg = _apply_args(cfg, args)

    if not cfg.input_file:
        parser.print_help()
        return 1

    logger = setup_logging(cfg.log_level)
    if not HAS_PYDUB:
        logger.debug("ffmpeg not found — using raw MP3 concatenation")
    if not HAS_MUTAGEN:
        logger.debug("mutagen not installed — metadata tagging disabled")
    if not HAS_TQDM:
        logger.debug("tqdm not installed — progress bars disabled")

    try:
        return asyncio.run(run(cfg, logger))
    except KeyboardInterrupt:
        logger.warning("Cancelled by user (chunks preserved for resume)")
        return 130
    except Exception as e:
        logger.exception(f"Fatal error: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
