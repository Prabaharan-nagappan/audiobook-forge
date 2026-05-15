# Audiobook Forge

Production-grade audiobook generator using free Microsoft neural TTS (edge-tts).

## Install

```bash
pip install audiobook-forge
```

## Usage

```bash
# Generate a single MP3
audiobook-forge book.md

# Split into episodes by "# EPISODE N" headings
audiobook-forge book.md --split-episodes

# List available voices
audiobook-forge --list-voices

# GUI
audiobook-forge-gui
```

## Configuration

Copy `.env.example` to `.env` and edit, or pass flags directly:

```bash
audiobook-forge book.md --voice en-GB-RyanNeural --rate -15%
```

## License

MIT
