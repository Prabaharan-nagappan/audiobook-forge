"""Tkinter GUI for audiobook-forge."""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from pathlib import Path
from tkinter import (
    Tk, Frame, Label, Button, Entry, StringVar, BooleanVar, IntVar,
    OptionMenu, Checkbutton, Scale, HORIZONTAL, filedialog, messagebox,
    Text, END, DISABLED, NORMAL, W, E, BOTH, LEFT, RIGHT, X,
)
from tkinter import ttk

try:
    from audiobook_forge.core import (
        Config, Synthesizer, TextProcessor, setup_logging,
        embed_metadata, list_voices as _list_voices,
        HAS_MUTAGEN, HAS_PYDUB,
    )
    import edge_tts
except ImportError as e:
    import tkinter.messagebox as mb
    mb.showerror("Missing dependency", f"{e}\n\nRun: pip install audiobook-forge")
    sys.exit(1)


RECOMMENDED_VOICES = [
    "en-US-GuyNeural",
    "en-US-DavisNeural",
    "en-US-TonyNeural",
    "en-US-AndrewNeural",
    "en-US-BrianNeural",
    "en-US-AriaNeural",
    "en-US-JennyNeural",
    "en-US-EmmaNeural",
    "en-GB-RyanNeural",
    "en-GB-SoniaNeural",
    "en-AU-WilliamNeural",
    "en-AU-NatashaNeural",
]


class AudiobookForgeGUI:
    def __init__(self, root: Tk):
        self.root = root
        self.root.title("Audiobook Forge")
        self.root.geometry("700x720")
        self.root.minsize(640, 640)
        self.vars = self._init_vars()
        self.running = False
        self._build()

    def _init_vars(self):
        return {
            "input_file":     StringVar(value=""),
            "output_dir":     StringVar(value=str(Path.cwd() / "audiobook_output")),
            "voice":          StringVar(value=RECOMMENDED_VOICES[0]),
            "rate":           IntVar(value=-10),
            "pitch":          IntVar(value=0),
            "volume":         IntVar(value=0),
            "split_episodes": BooleanVar(value=False),
            "normalize":      BooleanVar(value=False),
            "title":          StringVar(value=""),
            "author":         StringVar(value=""),
            "album":          StringVar(value=""),
            "year":           StringVar(value=""),
            "cover_image":    StringVar(value=""),
            "max_concurrent": IntVar(value=5),
            "chunk_size":     IntVar(value=3000),
        }

    def _build(self):
        pad = {"padx": 8, "pady": 4}

        header = Frame(self.root)
        header.pack(fill=X, pady=(12, 8), padx=12)
        Label(header, text="🎙  Audiobook Forge", font=("Helvetica", 18, "bold")).pack(side=LEFT)
        Label(header, text="v1.0   |   Free neural TTS", font=("Helvetica", 9)).pack(side=LEFT, padx=8, pady=(8, 0))

        nb = ttk.Notebook(self.root)
        nb.pack(fill=BOTH, expand=False, padx=12, pady=4)

        tab_main = Frame(nb); nb.add(tab_main, text=" Main ")
        tab_meta = Frame(nb); nb.add(tab_meta, text=" Metadata ")
        tab_adv  = Frame(nb); nb.add(tab_adv,  text=" Advanced ")

        # Main tab
        self._row_file(tab_main, "📖 Input file:", self.vars["input_file"], self._pick_input, 0)
        self._row_file(tab_main, "📁 Output folder:", self.vars["output_dir"], self._pick_output, 1, is_dir=True)

        Label(tab_main, text="🎙  Voice:").grid(row=2, column=0, sticky=W, **pad)
        ttk.Combobox(
            tab_main, textvariable=self.vars["voice"],
            values=RECOMMENDED_VOICES, width=30, state="readonly",
        ).grid(row=2, column=1, sticky=W+E, **pad)
        Button(tab_main, text="All voices…", command=self._show_all_voices, width=12).grid(row=2, column=2, **pad)

        self._slider(tab_main, "⚡ Rate (%)", self.vars["rate"], -50, 50, 3)
        self._slider(tab_main, "🎵 Pitch (Hz)", self.vars["pitch"], -20, 20, 4)
        self._slider(tab_main, "🔊 Volume (%)", self.vars["volume"], -20, 20, 5)

        Checkbutton(tab_main, text="Split into separate MP3s by '# EPISODE' headings",
                    variable=self.vars["split_episodes"]).grid(row=6, column=0, columnspan=3, sticky=W, **pad)
        Checkbutton(tab_main, text="Normalize audio levels (needs pydub + ffmpeg)",
                    variable=self.vars["normalize"]).grid(row=7, column=0, columnspan=3, sticky=W, **pad)
        tab_main.grid_columnconfigure(1, weight=1)

        # Metadata tab
        Label(tab_meta, text="MP3 ID3 tags (optional)",
              font=("Helvetica", 9, "italic")).grid(row=0, column=0, columnspan=3, sticky=W, **pad)
        self._row_entry(tab_meta, "Title:",  self.vars["title"], 1)
        self._row_entry(tab_meta, "Author:", self.vars["author"], 2)
        self._row_entry(tab_meta, "Album:",  self.vars["album"], 3)
        self._row_entry(tab_meta, "Year:",   self.vars["year"], 4)
        self._row_file(tab_meta, "Cover image:", self.vars["cover_image"], self._pick_cover, 5,
                       filetypes=[("Images", "*.jpg *.jpeg *.png"), ("All", "*.*")])
        if not HAS_MUTAGEN:
            Label(tab_meta, text="ℹ Install 'mutagen' to enable metadata: pip install audiobook-forge[mutagen]",
                  fg="#888").grid(row=6, column=0, columnspan=3, sticky=W, **pad)
        tab_meta.grid_columnconfigure(1, weight=1)

        # Advanced tab
        Label(tab_adv, text="Performance tuning — leave defaults if unsure",
              font=("Helvetica", 9, "italic")).grid(row=0, column=0, columnspan=3, sticky=W, **pad)
        self._slider(tab_adv, "Concurrent requests:", self.vars["max_concurrent"], 1, 15, 1)
        self._slider(tab_adv, "Chunk size (chars):", self.vars["chunk_size"], 500, 8000, 2, resolution=500)
        Label(tab_adv, justify=LEFT, fg="#444", text=(
            "Higher concurrency = faster but more rate-limiting risk.\n"
            "Larger chunk = fewer requests, slower error recovery.\n\n"
            f"pydub+ffmpeg (audio mixing): {'✓' if HAS_PYDUB else '✗  raw concat'}\n"
            f"mutagen (MP3 metadata):      {'✓' if HAS_MUTAGEN else '✗  tags skipped'}"
        )).grid(row=3, column=0, columnspan=3, sticky=W, padx=12, pady=12)

        # Action area
        action = Frame(self.root)
        action.pack(fill=X, padx=12, pady=8)
        self.btn_generate = Button(
            action, text="🎬  Generate Audiobook", command=self._on_generate,
            font=("Helvetica", 12, "bold"), bg="#2c5aa0", fg="white", height=2, cursor="hand2",
        )
        self.btn_generate.pack(side=LEFT, fill=X, expand=True, padx=(0, 6))
        Button(action, text="📁 Open output", command=self._open_output, width=14, height=2).pack(side=RIGHT)

        self.progress = ttk.Progressbar(self.root, mode="indeterminate")
        self.progress.pack(fill=X, padx=12, pady=(0, 4))

        log_frame = Frame(self.root)
        log_frame.pack(fill=BOTH, expand=True, padx=12, pady=(0, 12))
        Label(log_frame, text="Log:", anchor=W).pack(fill=X)
        self.log_text = Text(log_frame, height=10, bg="#1e1e1e", fg="#e0e0e0",
                             font=("Courier", 9), wrap="word")
        self.log_text.pack(fill=BOTH, expand=True)
        self.log_text.config(state=DISABLED)
        self._log("Ready. Pick an input file and click Generate.")

    def _row_file(self, parent, label, var, picker, row, is_dir=False, filetypes=None):
        Label(parent, text=label).grid(row=row, column=0, sticky=W, padx=8, pady=4)
        Entry(parent, textvariable=var).grid(row=row, column=1, sticky=W+E, padx=8, pady=4)
        Button(parent, text="Browse…", command=picker, width=12).grid(row=row, column=2, padx=8, pady=4)

    def _row_entry(self, parent, label, var, row):
        Label(parent, text=label).grid(row=row, column=0, sticky=W, padx=8, pady=4)
        Entry(parent, textvariable=var).grid(row=row, column=1, columnspan=2, sticky=W+E, padx=8, pady=4)

    def _slider(self, parent, label, var, mn, mx, row, resolution=1):
        Label(parent, text=label).grid(row=row, column=0, sticky=W, padx=8, pady=4)
        Scale(parent, variable=var, from_=mn, to=mx, orient=HORIZONTAL,
              resolution=resolution).grid(row=row, column=1, sticky=W+E, padx=8, pady=4)
        Label(parent, textvariable=var, width=6).grid(row=row, column=2, padx=8, pady=4)

    def _pick_input(self):
        path = filedialog.askopenfilename(
            title="Select script",
            filetypes=[("Markdown / Text", "*.md *.txt"), ("All files", "*.*")],
        )
        if path:
            self.vars["input_file"].set(path)
            if not self.vars["title"].get():
                self.vars["title"].set(Path(path).stem.replace("_", " ").replace("-", " ").title())

    def _pick_output(self):
        path = filedialog.askdirectory(title="Select output folder")
        if path:
            self.vars["output_dir"].set(path)

    def _pick_cover(self):
        path = filedialog.askopenfilename(
            title="Select cover image",
            filetypes=[("Images", "*.jpg *.jpeg *.png"), ("All", "*.*")],
        )
        if path:
            self.vars["cover_image"].set(path)

    def _show_all_voices(self):
        win = Tk()
        win.title("All Available Voices")
        win.geometry("520x500")
        Label(win, text="Loading voices from Microsoft…", pady=20).pack()
        win.update()
        try:
            voices = asyncio.run(edge_tts.list_voices())
        except Exception as e:
            messagebox.showerror("Error", f"Could not fetch voices: {e}")
            win.destroy()
            return
        for child in win.winfo_children():
            child.destroy()

        frame = Frame(win)
        frame.pack(fill=BOTH, expand=True, padx=8, pady=8)
        sb = ttk.Scrollbar(frame)
        sb.pack(side=RIGHT, fill="y")
        tree = ttk.Treeview(frame, columns=("voice", "gender", "locale"),
                            show="headings", yscrollcommand=sb.set)
        tree.heading("voice", text="Voice"); tree.column("voice", width=260)
        tree.heading("gender", text="Gender"); tree.column("gender", width=80)
        tree.heading("locale", text="Locale"); tree.column("locale", width=80)
        for v in sorted(voices, key=lambda x: (x["Locale"], x["ShortName"])):
            tree.insert("", END, values=(v["ShortName"], v["Gender"], v["Locale"]))
        tree.pack(fill=BOTH, expand=True)
        sb.config(command=tree.yview)

        def use_selected():
            sel = tree.selection()
            if sel:
                self.vars["voice"].set(tree.item(sel[0])["values"][0])
                win.destroy()

        Button(win, text="Use selected voice", command=use_selected,
               font=("Helvetica", 10, "bold")).pack(pady=8)

    def _open_output(self):
        import subprocess
        path = Path(self.vars["output_dir"].get())
        if not path.exists():
            messagebox.showinfo("Not yet", "Output folder doesn't exist yet — generate first.")
            return
        if sys.platform == "darwin":
            subprocess.run(["open", str(path)])
        elif sys.platform == "win32":
            subprocess.run(["explorer", str(path)])
        else:
            subprocess.run(["xdg-open", str(path)])

    def _log(self, msg: str):
        self.log_text.config(state=NORMAL)
        self.log_text.insert(END, msg + "\n")
        self.log_text.see(END)
        self.log_text.config(state=DISABLED)
        self.root.update_idletasks()

    def _on_generate(self):
        if self.running:
            messagebox.showinfo("In progress", "Generation already running.")
            return
        if not self.vars["input_file"].get():
            messagebox.showwarning("No input", "Please select an input file.")
            return
        self.running = True
        self.btn_generate.config(state=DISABLED, text="Generating…")
        self.progress.start(10)
        self._log("─" * 60)
        self._log("🎬 Starting generation…")
        threading.Thread(target=self._generate_worker, daemon=True).start()

    def _generate_worker(self):
        try:
            cfg = Config(
                input_file=self.vars["input_file"].get(),
                output_dir=self.vars["output_dir"].get(),
                voice=self.vars["voice"].get(),
                rate=f"{self.vars['rate'].get():+d}%",
                pitch=f"{self.vars['pitch'].get():+d}Hz",
                volume=f"{self.vars['volume'].get():+d}%",
                split_episodes=self.vars["split_episodes"].get(),
                normalize_audio=self.vars["normalize"].get(),
                title=self.vars["title"].get(),
                author=self.vars["author"].get(),
                album=self.vars["album"].get(),
                year=self.vars["year"].get(),
                cover_image=self.vars["cover_image"].get(),
                max_concurrent=self.vars["max_concurrent"].get(),
                chunk_size=self.vars["chunk_size"].get(),
            )

            class _GUIHandler(logging.Handler):
                def __init__(self, gui):
                    super().__init__()
                    self.gui = gui
                def emit(self, record):
                    self.gui._log(self.format(record))

            from audiobook_forge.core import run
            logger = setup_logging(cfg.log_level)
            for h in list(logger.handlers):
                logger.removeHandler(h)
            gh = _GUIHandler(self)
            gh.setFormatter(logging.Formatter("%(asctime)s │ %(message)s", "%H:%M:%S"))
            logger.addHandler(gh)
            asyncio.run(run(cfg, logger))
            self._log("✅ Generation complete.")
        except Exception as e:
            self._log(f"❌ Error: {e}")
            messagebox.showerror("Generation failed", str(e))
        finally:
            self.running = False
            self.progress.stop()
            self.btn_generate.config(state=NORMAL, text="🎬  Generate Audiobook")


def main():
    root = Tk()
    AudiobookForgeGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
