"""Core synthesis engine: Config, TextProcessor, Synthesizer, audio helpers."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# ── Load .env early so env-var defaults in Config work ────────────────────────
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ── Required ──────────────────────────────────────────────────────────────────
try:
    import edge_tts
except ImportError:
    print("edge-tts not installed. Run: pip install audiobook-forge", file=sys.stderr)
    sys.exit(1)

# ── Optional (graceful fallbacks) ─────────────────────────────────────────────
try:
    from tqdm import tqdm
    HAS_TQDM = True
except ImportError:
    HAS_TQDM = False

try:
    import yaml
    HAS_YAML = True
except ImportError:
    HAS_YAML = False

try:
    from pydub import AudioSegment
    from pydub.utils import which
    HAS_PYDUB = which("ffmpeg") is not None or which("avconv") is not None
except ImportError:
    HAS_PYDUB = False

try:
    from mutagen.id3 import ID3, TIT2, TPE1, TALB, TCON, TRCK, APIC, TYER
    from mutagen.mp3 import MP3  # noqa: F401
    HAS_MUTAGEN = True
except ImportError:
    HAS_MUTAGEN = False


# ══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class Config:
    """All tunable settings. Override via .env, CLI, or YAML."""
    input_file: str = ""
    output_dir: str = field(default_factory=lambda: os.getenv("AUDIOBOOK_OUTPUT_DIR", "./audiobook_output"))
    output_format: str = "mp3"

    voice: str = field(default_factory=lambda: os.getenv("AUDIOBOOK_VOICE", "en-US-GuyNeural"))
    rate: str = field(default_factory=lambda: os.getenv("AUDIOBOOK_RATE", "-10%"))
    volume: str = field(default_factory=lambda: os.getenv("AUDIOBOOK_VOLUME", "+0%"))
    pitch: str = field(default_factory=lambda: os.getenv("AUDIOBOOK_PITCH", "+0Hz"))

    chunk_size: int = field(default_factory=lambda: int(os.getenv("AUDIOBOOK_CHUNK_SIZE", "3000")))
    max_concurrent: int = field(default_factory=lambda: int(os.getenv("AUDIOBOOK_MAX_CONCURRENT", "5")))
    max_retries: int = field(default_factory=lambda: int(os.getenv("AUDIOBOOK_MAX_RETRIES", "3")))
    retry_delay: float = 2.0

    split_episodes: bool = False
    normalize_audio: bool = field(default_factory=lambda: os.getenv("AUDIOBOOK_NORMALIZE", "false").lower() == "true")
    resume: bool = field(default_factory=lambda: os.getenv("AUDIOBOOK_RESUME", "true").lower() != "false")
    log_level: str = field(default_factory=lambda: os.getenv("AUDIOBOOK_LOG_LEVEL", "INFO"))

    title: str = ""
    author: str = ""
    album: str = ""
    genre: str = "Audiobook"
    year: str = ""
    cover_image: str = ""

    @classmethod
    def from_yaml(cls, path: Path) -> "Config":
        if not HAS_YAML:
            raise RuntimeError("pyyaml not installed. Run: pip install pyyaml")
        with open(path) as f:
            data = yaml.safe_load(f) or {}
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})

    @classmethod
    def example_yaml(cls) -> str:
        return """\
# ─── Audiobook Forge Configuration ────────────────────────────
input_file:  "my-book.md"
output_dir:  "./audiobook_output"

voice:   "en-US-GuyNeural"
rate:    "-10%"
volume:  "+0%"
pitch:   "+0Hz"

chunk_size:      3000
max_concurrent:  5
max_retries:     3
retry_delay:     2.0

split_episodes:  false
normalize_audio: false
resume:          true
log_level:       "INFO"

title:   ""
author:  ""
album:   ""
genre:   "Audiobook"
year:    ""
cover_image: ""
"""


# ══════════════════════════════════════════════════════════════════════════════
# LOGGING
# ══════════════════════════════════════════════════════════════════════════════

def setup_logging(level: str) -> logging.Logger:
    logger = logging.getLogger("audiobook_forge")
    logger.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(
        "%(asctime)s │ %(levelname)-7s │ %(message)s", datefmt="%H:%M:%S",
    ))
    logger.addHandler(handler)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    return logger


# ══════════════════════════════════════════════════════════════════════════════
# TEXT PROCESSING
# ══════════════════════════════════════════════════════════════════════════════

class TextProcessor:
    """Clean script markup and chunk into TTS-friendly pieces."""

    PAUSE_LONG = "\n\n. . . . .\n\n"
    PAUSE_MED = "\n\n. . . .\n\n"
    PAUSE_SHORT = "\n\n. . .\n\n"
    EPISODE_RE = re.compile(r"^#\s+(EPISODE\s+\d+[^\n]*)", re.MULTILINE | re.IGNORECASE)

    @classmethod
    def clean(cls, text: str) -> str:
        text = re.sub(r"\[LONG\s*PAUSE\]", cls.PAUSE_LONG, text, flags=re.IGNORECASE)
        text = re.sub(r"\[MUSIC[^\]]*\]", cls.PAUSE_MED, text, flags=re.IGNORECASE)
        text = re.sub(r"\[PAUSE\]", cls.PAUSE_SHORT, text, flags=re.IGNORECASE)
        text = re.sub(r"\[[^\]]+\]", "", text)
        text = re.sub(r"^#+\s+", "", text, flags=re.MULTILINE)
        text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
        text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\1", text)
        text = re.sub(r"^[-=*_]{3,}$", "", text, flags=re.MULTILINE)
        text = re.sub(r"`([^`]+)`", r"\1", text)
        text = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", text)
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    @classmethod
    def split_episodes(cls, text: str) -> list[tuple[str, str]]:
        matches = list(cls.EPISODE_RE.finditer(text))
        if not matches:
            return [("audiobook", text)]
        episodes: list[tuple[str, str]] = []
        for i, m in enumerate(matches):
            raw_title = m.group(1).strip()
            start = m.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            body = text[start:end].strip()
            safe = re.sub(r"[^\w\s-]", "", raw_title).strip().replace(" ", "_")[:60]
            episodes.append((safe, body))
        return episodes

    @classmethod
    def chunk(cls, text: str, max_chars: int = 3000) -> list[str]:
        """Split text into chunks ≤ max_chars at sentence/paragraph boundaries."""
        if not text or not text.strip():
            return []
        if len(text) <= max_chars:
            return [text]

        paragraphs = text.split("\n\n")
        chunks: list[str] = []
        current = ""

        for para in paragraphs:
            if len(current) + len(para) + 2 <= max_chars:
                current += ("\n\n" if current else "") + para
            else:
                if current:
                    chunks.append(current)
                if len(para) > max_chars:
                    sentences = re.split(r"(?<=[.!?])\s+", para)
                    sub = ""
                    for s in sentences:
                        if len(sub) + len(s) + 1 <= max_chars:
                            sub += (" " if sub else "") + s
                        else:
                            if sub:
                                chunks.append(sub)
                            sub = s
                    current = sub
                else:
                    current = para
        if current:
            chunks.append(current)
        return [c for c in chunks if c.strip()]


# ══════════════════════════════════════════════════════════════════════════════
# TTS SYNTHESIS
# ══════════════════════════════════════════════════════════════════════════════

class Synthesizer:
    """Async TTS with concurrency, retries, and progress tracking."""

    def __init__(self, cfg: Config, logger: logging.Logger):
        self.cfg = cfg
        self.log = logger
        self._sem = asyncio.Semaphore(cfg.max_concurrent)

    async def synthesize_chunk(self, text: str, output_path: Path, chunk_idx: int) -> bool:
        if self.cfg.resume and output_path.exists() and output_path.stat().st_size > 0:
            self.log.debug(f"Chunk {chunk_idx}: resuming (already exists)")
            return True

        delay = self.cfg.retry_delay
        for attempt in range(1, self.cfg.max_retries + 1):
            try:
                async with self._sem:
                    comm = edge_tts.Communicate(
                        text=text,
                        voice=self.cfg.voice,
                        rate=self.cfg.rate,
                        volume=self.cfg.volume,
                        pitch=self.cfg.pitch,
                    )
                    tmp = output_path.with_suffix(".tmp.mp3")
                    await comm.save(str(tmp))
                    if tmp.stat().st_size == 0:
                        raise RuntimeError("edge-tts produced empty file")
                    tmp.replace(output_path)
                return True
            except Exception as e:
                self.log.warning(f"Chunk {chunk_idx} attempt {attempt}/{self.cfg.max_retries} failed: {e}")
                if attempt < self.cfg.max_retries:
                    await asyncio.sleep(delay)
                    delay *= 2
        self.log.error(f"Chunk {chunk_idx} failed after {self.cfg.max_retries} attempts")
        return False

    async def synthesize_text(self, text: str, output_path: Path, label: str = "") -> Optional[Path]:
        chunks = TextProcessor.chunk(text, self.cfg.chunk_size)
        self.log.info(f"{label}: {len(chunks)} chunk(s), {len(text):,} chars")

        work_dir = output_path.parent / f".{output_path.stem}_chunks"
        work_dir.mkdir(parents=True, exist_ok=True)
        chunk_paths = [work_dir / f"chunk_{i:04d}.mp3" for i in range(len(chunks))]

        tasks = [
            self.synthesize_chunk(c, p, i)
            for i, (c, p) in enumerate(zip(chunks, chunk_paths))
        ]
        results = await self._run_with_progress(tasks, label)

        if not all(results):
            self.log.error(f"{label}: incomplete — some chunks failed")
            return None

        self.log.info(f"{label}: concatenating {len(chunk_paths)} chunks → {output_path.name}")
        concatenate_mp3s(chunk_paths, output_path, normalize=self.cfg.normalize_audio)

        for p in chunk_paths:
            p.unlink(missing_ok=True)
        work_dir.rmdir()
        return output_path

    async def _run_with_progress(self, tasks, label: str):
        if HAS_TQDM and len(tasks) > 1:
            results = []
            pbar = tqdm(total=len(tasks), desc=f"{label[:30]:<30}", unit="chunk")
            for coro in asyncio.as_completed(tasks):
                results.append(await coro)
                pbar.update(1)
            pbar.close()
            return results
        return await asyncio.gather(*tasks)


# ══════════════════════════════════════════════════════════════════════════════
# AUDIO POST-PROCESSING
# ══════════════════════════════════════════════════════════════════════════════

def concatenate_mp3s(paths: list[Path], output: Path, normalize: bool = False) -> None:
    """Concatenate MP3 files. Uses pydub+ffmpeg if available, else raw bytes."""
    if HAS_PYDUB:
        combined = AudioSegment.empty()
        for p in paths:
            combined += AudioSegment.from_mp3(p)
        if normalize:
            combined = combined.normalize()
        combined.export(output, format="mp3", bitrate="192k")
    else:
        with open(output, "wb") as out:
            for p in paths:
                out.write(p.read_bytes())


def embed_metadata(
    path: Path,
    title: str = "",
    artist: str = "",
    album: str = "",
    genre: str = "",
    year: str = "",
    track: Optional[int] = None,
    cover_image: str = "",
) -> bool:
    if not HAS_MUTAGEN:
        return False
    try:
        try:
            audio = ID3(path)
        except Exception:
            audio = ID3()
        if title:  audio["TIT2"] = TIT2(encoding=3, text=title)
        if artist: audio["TPE1"] = TPE1(encoding=3, text=artist)
        if album:  audio["TALB"] = TALB(encoding=3, text=album)
        if genre:  audio["TCON"] = TCON(encoding=3, text=genre)
        if year:   audio["TYER"] = TYER(encoding=3, text=str(year))
        if track is not None:
            audio["TRCK"] = TRCK(encoding=3, text=str(track))
        if cover_image and Path(cover_image).exists():
            img_data = Path(cover_image).read_bytes()
            mime = "image/jpeg" if cover_image.lower().endswith((".jpg", ".jpeg")) else "image/png"
            audio["APIC"] = __import__("mutagen.id3", fromlist=["APIC"]).APIC(
                encoding=3, mime=mime, type=3, desc="Cover", data=img_data,
            )
        audio.save(path)
        return True
    except Exception as e:
        logging.getLogger("audiobook_forge").warning(f"Metadata write failed: {e}")
        return False


# ══════════════════════════════════════════════════════════════════════════════
# VOICE LISTING
# ══════════════════════════════════════════════════════════════════════════════

async def list_voices(filter_locale: str = "en") -> None:
    voices = await edge_tts.list_voices()
    filtered = sorted(
        [v for v in voices if v["Locale"].startswith(filter_locale)],
        key=lambda v: (v["Locale"], v["Gender"], v["ShortName"]),
    )
    print(f"\n{'Voice':<32} {'Gender':<8} {'Locale':<8} Styles")
    print("─" * 78)
    for v in filtered:
        styles = ", ".join(v.get("StyleList", [])) or "general"
        print(f"{v['ShortName']:<32} {v['Gender']:<8} {v['Locale']:<8} {styles[:30]}")
    print(f"\n{len(filtered)} voice(s) matching '{filter_locale}'")


# ══════════════════════════════════════════════════════════════════════════════
# MAIN RUN FUNCTION
# ══════════════════════════════════════════════════════════════════════════════

async def run(cfg: Config, logger: logging.Logger) -> int:
    src = Path(cfg.input_file)
    if not src.exists():
        logger.error(f"Input file not found: {src}")
        return 1

    raw = src.read_text(encoding="utf-8")
    out_dir = Path(cfg.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if cfg.split_episodes:
        episodes_raw = TextProcessor.split_episodes(raw)
        episodes = [(title, TextProcessor.clean(body)) for title, body in episodes_raw]
        cleaned_total = "\n\n".join(body for _, body in episodes)
    else:
        cleaned_total = TextProcessor.clean(raw)
        episodes = None

    word_count = len(cleaned_total.split())
    est_min = word_count / 150

    logger.info("─" * 72)
    logger.info(f"📖 Input         : {src.name}")
    logger.info(f"📝 Words         : {word_count:,}")
    logger.info(f"⏱  Est. runtime  : ~{est_min:.1f} min")
    logger.info(f"🎙  Voice         : {cfg.voice}")
    logger.info(f"⚡ Rate/Pitch/Vol: {cfg.rate} / {cfg.pitch} / {cfg.volume}")
    logger.info(f"🔧 Concurrency   : {cfg.max_concurrent}  |  Chunk: {cfg.chunk_size}")
    logger.info(f"📁 Output dir    : {out_dir.resolve()}")
    logger.info("─" * 72)

    synth = Synthesizer(cfg, logger)
    t0 = time.time()
    generated: list[tuple[Path, int]] = []

    if cfg.split_episodes and episodes:
        logger.info(f"🎬 Splitting into {len(episodes)} episode(s)")
        for i, (title, body) in enumerate(episodes, 1):
            if not body.strip():
                logger.warning(f"Ep{i:02d} {title}: empty after cleaning, skipping")
                continue
            out_file = out_dir / f"{i:02d}_{title}.mp3"
            result = await synth.synthesize_text(body, out_file, label=f"Ep{i:02d} {title}")
            if result:
                generated.append((result, i))
    else:
        out_file = out_dir / f"{src.stem}.mp3"
        result = await synth.synthesize_text(cleaned_total, out_file, label=src.stem)
        if result:
            generated.append((result, 1))

    elapsed = time.time() - t0
    logger.info("─" * 72)

    if not generated:
        logger.error("No files generated")
        return 1

    if HAS_MUTAGEN and (cfg.title or cfg.author or cfg.album):
        logger.info(f"🏷  Writing MP3 metadata to {len(generated)} file(s)")
        for path, track_num in generated:
            embed_metadata(
                path,
                title=cfg.title or path.stem,
                artist=cfg.author,
                album=cfg.album or cfg.title,
                genre=cfg.genre,
                year=cfg.year,
                track=track_num if cfg.split_episodes else None,
                cover_image=cfg.cover_image,
            )

    total_size = sum(p.stat().st_size for p, _ in generated) / 1_048_576
    logger.info(f"✅ Done in {elapsed:.1f}s — {len(generated)} file(s), {total_size:.2f} MB total")
    for path, _ in generated:
        logger.info(f"   📄 {path.name}  ({path.stat().st_size / 1_048_576:.2f} MB)")

    return 0
