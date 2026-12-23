"""Native always-on-top floating Ghosty desktop companion window (tkinter).

Uses a normal managed topmost window (no overrideredirect) so Wayland/COSMIC
reliably routes keyboard focus into the command input box.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path

import httpx


class GhostyFloatingWindow:
    """Polished Dynamic-Island-style floating Ghosty companion for GhostClaw."""

    WIDTH = 448
    HEIGHT_COMPACT = 236
    HEIGHT_APPROVAL = 278
    HEIGHT_SETTINGS = 286
    HEIGHT_EXPANDED = 382
    HEIGHT_MINIMIZED = 42

    BG = "#0d0e11"
    SURFACE = "#15171c"
    SURFACE_ALT = "#1c1f26"
    BORDER = "#272b35"
    TEXT = "#eceef2"
    MUTED = "#8e93a2"
    ACCENT = "#38bdf8"
    ACCENT_DARK = "#082f49"
    GREEN = "#10b981"
    GREEN_DARK = "#052e16"
    AMBER = "#f59e0b"
    RED = "#ef4444"
    RED_SOFT = "#3b181f"
    RED_TEXT = "#fca5a5"
    PLACEHOLDER = "Ask Ghosty to open, search, play..."

    def __init__(self, server_url: str = "http://127.0.0.1:8420") -> None:
        self.server_url = server_url.rstrip("/")
        self.root = tk.Tk()
        self.root.title("Ghosty")
        # Keep a normal managed window so Wayland/COSMIC grants keyboard focus to Entry.
        self.root.attributes("-topmost", True)
        self.root.resizable(False, False)
        self.root.configure(bg=self.BG)

        self.minimized = False
        self.panel_expanded = False
        self.settings_open = False
        self.recording = False
        self.auto_speak = True
        self.default_voice = "emma"
        self._has_placeholder = True
        self._last_state = "idle"
        self._pending_approval_id: str | None = None
        self._transient_until: float = 0.0
        self._rec_proc: subprocess.Popen[bytes] | None = None
        self._rec_file: Path | None = None
        self._play_proc: subprocess.Popen[bytes] | None = None
        self._drag_x = 0
        self._drag_y = 0
        self._chat_turns: list[tuple[str, str]] = []

        screen_w = self.root.winfo_screenwidth()
        start_x = max(12, (screen_w - self.WIDTH) // 2)
        self.root.geometry(f"{self.WIDTH}x{self.HEIGHT_COMPACT}+{start_x}+14")

        self.shell = tk.Frame(
            self.root,
            bg=self.SURFACE,
            highlightbackground=self.BORDER,
            highlightthickness=1,
        )
        self.shell.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        # Header / drag bar (unified palette)
        self.head = tk.Frame(self.shell, bg=self.BG, height=38, padx=10)
        self.head.pack(fill=tk.X)
        self.head.pack_propagate(False)
        self.head.bind("<ButtonPress-1>", self._start_drag)
        self.head.bind("<B1-Motion>", self._on_drag)

        self.status_dot = tk.Label(
            self.head, text="●", fg=self.ACCENT, bg=self.BG, font=("Sans", 10, "bold")
        )
        self.status_dot.pack(side=tk.LEFT, padx=(0, 6))
        self.title_lbl = tk.Label(
            self.head,
            text="Ghosty · idle",
            fg=self.TEXT,
            bg=self.BG,
            font=("Sans", 10, "bold"),
        )
        self.title_lbl.pack(side=tk.LEFT)
        self.title_lbl.bind("<ButtonPress-1>", self._start_drag)
        self.title_lbl.bind("<B1-Motion>", self._on_drag)

        # Right-side window controls
        self._mk_btn(self.head, "×", self._exit_ghosty, fg=self.RED, bg=self.BG).pack(
            side=tk.RIGHT, padx=(2, 0)
        )
        self.min_btn = self._mk_btn(
            self.head, "—", self._toggle_minimize, fg=self.MUTED, bg=self.BG
        )
        self.min_btn.pack(side=tk.RIGHT, padx=2)
        self.panel_btn = self._mk_btn(
            self.head, "Expand", self._toggle_panel, fg=self.MUTED, bg=self.BG
        )
        self.panel_btn.pack(side=tk.RIGHT, padx=2)
        self.speak_btn = self._mk_btn(
            self.head, "Speak", self._toggle_speak, fg=self.GREEN, bg=self.BG
        )
        self.speak_btn.pack(side=tk.RIGHT, padx=2)
        self.settings_btn = self._mk_btn(
            self.head, "Mode", self._toggle_settings, fg=self.MUTED, bg=self.BG
        )
        self.settings_btn.pack(side=tk.RIGHT, padx=2)

        # Divider
        tk.Frame(self.shell, bg=self.BORDER, height=1).pack(fill=tk.X)

        # Body (hidden when minimized)
        self.body = tk.Frame(self.shell, bg=self.SURFACE, padx=12, pady=10)
        self.body.pack(fill=tk.BOTH, expand=True)

        # Input row (focusable Entry with clean border)
        input_shell = tk.Frame(
            self.body,
            bg=self.SURFACE_ALT,
            highlightbackground=self.BORDER,
            highlightcolor=self.ACCENT,
            highlightthickness=1,
            padx=8,
            pady=4,
        )
        input_shell.pack(fill=tk.X)

        self.cmd_var = tk.StringVar(value=self.PLACEHOLDER)
        self.entry = tk.Entry(
            input_shell,
            textvariable=self.cmd_var,
            bg=self.SURFACE_ALT,
            fg=self.MUTED,
            insertbackground=self.ACCENT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            font=("Sans", 10),
        )
        self.entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4, padx=(0, 6))
        self.entry.bind("<FocusIn>", self._clear_placeholder)
        self.entry.bind("<FocusOut>", self._restore_placeholder)
        self.entry.bind("<Button-1>", self._focus_entry)
        self.entry.bind("<Return>", lambda _e: self._send_command())

        self.mic_btn = self._mk_btn(
            input_shell, "Mic", self._toggle_mic, bg=self.BG, fg=self.TEXT, padx=9
        )
        self.mic_btn.pack(side=tk.LEFT, padx=(0, 5))
        self.run_btn = self._mk_btn(
            input_shell,
            "Run",
            self._send_command,
            bg=self.ACCENT,
            fg=self.ACCENT_DARK,
            padx=11,
        )
        self.run_btn.pack(side=tk.LEFT)

        # Quick transport / browser controls bar
        quick = tk.Frame(self.body, bg=self.SURFACE)
        quick.pack(fill=tk.X, pady=(8, 0))
        self.start_btn = self._mk_btn(
            quick, "Start", self._start_session, bg=self.SURFACE_ALT, fg=self.GREEN, padx=8
        )
        self.start_btn.pack(side=tk.LEFT, padx=(0, 4))
        self.pause_btn = self._mk_btn(
            quick, "Pause", self._toggle_pause, bg=self.SURFACE_ALT, fg=self.TEXT, padx=8
        )
        self.pause_btn.pack(side=tk.LEFT, padx=(0, 4))
        self.stop_btn = self._mk_btn(
            quick, "Stop", self._stop_task, bg=self.RED_SOFT, fg=self.RED_TEXT, padx=8
        )
        self.stop_btn.pack(side=tk.LEFT, padx=(0, 8))

        self._mk_btn(
            quick, "←", lambda: self._quick_cmd("go back"), bg=self.SURFACE_ALT, padx=7
        ).pack(side=tk.LEFT, padx=(0, 3))
        self._mk_btn(
            quick, "→", lambda: self._quick_cmd("go forward"), bg=self.SURFACE_ALT, padx=7
        ).pack(side=tk.LEFT, padx=(0, 3))
        self._mk_btn(
            quick, "+Tab", lambda: self._quick_cmd("new tab"), bg=self.SURFACE_ALT, padx=7
        ).pack(side=tk.LEFT, padx=(0, 3))
        self._mk_btn(
            quick, "↓", lambda: self._quick_cmd("scroll down"), bg=self.SURFACE_ALT, padx=7
        ).pack(side=tk.LEFT, padx=(0, 3))
        self._mk_btn(
            quick, "♪", lambda: self._quick_cmd("pause music"), bg=self.SURFACE_ALT, padx=7
        ).pack(side=tk.LEFT)

        # Compact conversational chat view (always visible, expandable)
        self.chat_view = tk.Text(
            self.body,
            height=4,
            bg=self.BG,
            fg=self.TEXT,
            relief=tk.FLAT,
            highlightbackground=self.BORDER,
            highlightthickness=1,
            state=tk.DISABLED,
            wrap=tk.WORD,
            padx=8,
            pady=6,
            font=("Sans", 9),
        )
        self.chat_view.tag_configure("user", foreground=self.ACCENT, font=("Sans", 9, "bold"))
        self.chat_view.tag_configure("ghosty", foreground=self.GREEN, font=("Sans", 9, "bold"))
        self.chat_view.tag_configure("body", foreground=self.TEXT, font=("Sans", 9))
        self.chat_view.pack(fill=tk.BOTH, expand=True, pady=(8, 0))

        self.status_lbl = tk.Label(
            self.body,
            text="Ready — type or hit Mic to talk.",
            fg=self.MUTED,
            bg=self.SURFACE,
            anchor="w",
            justify=tk.LEFT,
            wraplength=420,
            font=("Sans", 8),
        )
        self.status_lbl.pack(fill=tk.X, pady=(6, 0))

        # Inline approval bar (shown only when an action awaits confirmation)
        self.approval_row = tk.Frame(self.body, bg=self.SURFACE)
        self._mk_btn(
            self.approval_row,
            "Approve & Run",
            lambda: self._resolve_approval("approved"),
            bg=self.GREEN,
            fg=self.GREEN_DARK,
            padx=10,
        ).pack(side=tk.LEFT, padx=(0, 6))
        self._mk_btn(
            self.approval_row,
            "Reject",
            lambda: self._resolve_approval("rejected"),
            bg=self.RED_SOFT,
            fg=self.RED_TEXT,
            padx=10,
        ).pack(side=tk.LEFT)

        # Mode / Settings drawer
        self.settings_row = tk.Frame(self.body, bg=self.SURFACE)
        self.mode_var = tk.StringVar(value="live")
        for m in ("dry_run", "guide", "live"):
            tk.Radiobutton(
                self.settings_row,
                text=m,
                variable=self.mode_var,
                value=m,
                command=self._apply_mode,
                bg=self.SURFACE,
                fg=self.TEXT,
                selectcolor=self.BG,
                activebackground=self.SURFACE,
                activeforeground=self.TEXT,
                takefocus=0,
                font=("Sans", 9),
            ).pack(side=tk.LEFT, padx=(0, 8))
        self._mk_btn(
            self.settings_row,
            "Doctor",
            self._run_doctor,
            bg=self.SURFACE_ALT,
            fg=self.ACCENT,
            padx=8,
        ).pack(side=tk.RIGHT)

        self.root.after(120, self._focus_entry)
        self._poll_state()

    def _mk_btn(
        self,
        parent: tk.Misc,
        text: str,
        command,
        *,
        bg: str | None = None,
        fg: str | None = None,
        padx: int = 7,
    ) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg or self.SURFACE_ALT,
            fg=fg or self.TEXT,
            activebackground="#2a2f3a",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            padx=padx,
            pady=3,
            cursor="hand2",
            takefocus=0,
            font=("Sans", 8, "bold"),
        )

    def _focus_entry(self, _event: tk.Event | None = None) -> None:
        self.root.lift()
        self.root.focus_force()
        self.entry.focus_set()
        self._clear_placeholder()

    def _clear_placeholder(self, _event: tk.Event | None = None) -> None:
        if self._has_placeholder:
            self._has_placeholder = False
            self.cmd_var.set("")
            self.entry.configure(fg=self.TEXT)

    def _restore_placeholder(self, _event: tk.Event | None = None) -> None:
        if not self.cmd_var.get().strip():
            self._has_placeholder = True
            self.cmd_var.set(self.PLACEHOLDER)
            self.entry.configure(fg=self.MUTED)

    def _start_drag(self, event: tk.Event) -> None:
        self._drag_x = event.x
        self._drag_y = event.y

    def _on_drag(self, event: tk.Event) -> None:
        nx = self.root.winfo_x() + event.x - self._drag_x
        ny = self.root.winfo_y() + event.y - self._drag_y
        self.root.geometry(f"+{nx}+{ny}")

    def _resize_window(self) -> None:
        if self.minimized:
            h = self.HEIGHT_MINIMIZED
        elif self.panel_expanded:
            h = self.HEIGHT_EXPANDED
        elif self.settings_open:
            h = self.HEIGHT_SETTINGS
        elif self._pending_approval_id is not None:
            h = self.HEIGHT_APPROVAL
        else:
            h = self.HEIGHT_COMPACT
        self.root.geometry(f"{self.WIDTH}x{h}+{self.root.winfo_x()}+{self.root.winfo_y()}")

    def _set_transient_status(self, message: str, seconds: float = 4.5) -> None:
        self._transient_until = time.monotonic() + seconds
        self.status_lbl.configure(text=message)

    def _resolve_approval(self, decision: str) -> None:
        aid = self._pending_approval_id
        if not aid:
            return
        self._pending_approval_id = None
        self.approval_row.pack_forget()
        self._resize_window()

        def _send() -> None:
            try:
                r = httpx.post(
                    f"{self.server_url}/approvals/{aid}/resolve",
                    json={"decision": decision},
                    timeout=10.0,
                )
                msg = (
                    "Approved and executed."
                    if decision == "approved" and r.status_code == 200
                    else "Rejected."
                    if decision == "rejected"
                    else f"Approval error ({r.status_code})."
                )
                self.root.after(0, lambda m=msg: self._set_transient_status(m, seconds=5.0))
            except Exception as exc:  # noqa: BLE001
                msg = f"Approval error: {exc}"
                self.root.after(0, lambda m=msg: self._set_transient_status(m, seconds=5.0))

        threading.Thread(target=_send, daemon=True).start()

    def _toggle_minimize(self) -> None:
        self.minimized = not self.minimized
        if self.minimized:
            self.body.pack_forget()
            self.min_btn.configure(text="+")
        else:
            self.body.pack(fill=tk.BOTH, expand=True)
            self.min_btn.configure(text="—")
        self._resize_window()

    def _toggle_speak(self) -> None:
        self.auto_speak = not self.auto_speak
        self.speak_btn.configure(fg=self.GREEN if self.auto_speak else self.MUTED)
        if not self.auto_speak:
            self._stop_playback()

    def _stop_playback(self) -> None:
        if self._play_proc is not None and self._play_proc.poll() is None:
            self._play_proc.terminate()
        self._play_proc = None

    def _speak_text(self, text: str) -> None:
        if not self.auto_speak or not text.strip():
            return
        player = shutil.which("pw-play") or shutil.which("aplay")
        if not player:
            return
        self._stop_playback()

        def _synth_and_play() -> None:
            clip = Path(tempfile.gettempdir()) / f"ghosty_tts_{id(self)}.wav"
            try:
                r = httpx.post(
                    f"{self.server_url}/voice/synthesize",
                    json={"text": text.strip()[:600], "voice": self.default_voice},
                    timeout=20.0,
                )
                if r.status_code != 200 or not r.content:
                    return
                clip.write_bytes(r.content)
                self._play_proc = subprocess.Popen(
                    [player, str(clip)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self._play_proc.wait(timeout=30.0)
            except Exception:  # noqa: BLE001
                pass
            finally:
                clip.unlink(missing_ok=True)

        threading.Thread(target=_synth_and_play, daemon=True).start()

    def _append_chat(self, speaker: str, text: str) -> None:
        clean = text.strip()
        if not clean:
            return
        self._chat_turns.append((speaker, clean))
        del self._chat_turns[:-30]
        self.chat_view.configure(state=tk.NORMAL)
        self.chat_view.delete("1.0", tk.END)
        for spk, msg in self._chat_turns[-12:]:
            tag = "user" if spk == "You" else "ghosty"
            self.chat_view.insert(tk.END, f"{spk}: ", tag)
            self.chat_view.insert(tk.END, f"{msg}\n", "body")
        self.chat_view.see(tk.END)
        self.chat_view.configure(state=tk.DISABLED)

    def _toggle_panel(self) -> None:
        self.panel_expanded = not self.panel_expanded
        if self.panel_expanded:
            self.chat_view.configure(height=10)
            self.panel_btn.configure(fg=self.ACCENT)
        else:
            self.chat_view.configure(height=4)
            self.panel_btn.configure(fg=self.MUTED)
        self._resize_window()

    def _toggle_settings(self) -> None:
        self.settings_open = not self.settings_open
        if self.settings_open:
            self.settings_row.pack(fill=tk.X, pady=(8, 0))
            self.settings_btn.configure(fg=self.ACCENT)
        else:
            self.settings_row.pack_forget()
            self.settings_btn.configure(fg=self.MUTED)
        self._resize_window()

    def _async_post(
        self, path: str, payload: dict | None = None, *, speak_reply: bool = False
    ) -> None:
        def _run() -> None:
            try:
                r = httpx.post(f"{self.server_url}{path}", json=payload or {}, timeout=20.0)
                data = r.json()
                self.root.after(0, lambda: self._apply_status(data, speak_reply=speak_reply))
            except Exception as exc:  # noqa: BLE001
                msg = f"Error: {exc}"
                self.root.after(0, lambda m=msg: self._set_transient_status(m, seconds=5.0))

        threading.Thread(target=_run, daemon=True).start()

    def _run_doctor(self) -> None:
        def _check() -> None:
            try:
                r = httpx.get(f"{self.server_url}/ghosty/doctor", timeout=6.0)
                d = r.json()
                cdp = "CDP ok" if d.get("cdp_available") else "CDP off"
                ocr = "OCR ok" if d.get("tesseract") else "OCR off"
                msg = f"Doctor: {d.get('session_type', '?')} · {cdp} · {ocr}"
                self.root.after(0, lambda m=msg: self._set_transient_status(m, seconds=6.0))
            except Exception as exc:  # noqa: BLE001
                msg = f"Doctor error: {exc}"
                self.root.after(0, lambda m=msg: self._set_transient_status(m, seconds=5.0))

        threading.Thread(target=_check, daemon=True).start()

    def _apply_status(self, data: dict, *, speak_reply: bool = False) -> None:
        state = str(data.get("state", "idle"))
        self._last_state = state
        mode = str(data.get("mode", self.mode_var.get()))
        self.mode_var.set(mode)
        cur_step = int(data.get("current_step") or 0)
        tot_step = int(data.get("total_steps") or 0)
        step_badge = f" · {cur_step}/{tot_step}" if tot_step > 1 and cur_step > 0 else ""
        display_state = "listening" if self.recording else state
        self.title_lbl.configure(text=f"Ghosty · {display_state} ({mode}){step_badge}")
        dot_color = {
            "listening": self.RED,
            "thinking": "#a78bfa",
            "working": self.ACCENT,
            "running": self.GREEN,
            "paused": self.AMBER,
            "error": self.RED,
        }.get(display_state, self.MUTED)
        self.status_dot.configure(fg=dot_color)
        self.pause_btn.configure(text="Resume" if state == "paused" else "Pause")

        aid = data.get("approval_id")
        if aid and aid != self._pending_approval_id:
            self._pending_approval_id = str(aid)
            self.approval_row.pack(fill=tk.X, pady=(8, 0))
            self._resize_window()

        summary = str(data.get("summary") or data.get("last_summary") or "Ready")
        if time.monotonic() >= self._transient_until and not self.recording:
            self.status_lbl.configure(text=summary)
        if speak_reply and summary:
            self._append_chat("Ghosty", summary)
            spoken = str(data.get("speech_text") or summary)
            self._speak_text(spoken)

    def _poll_state(self) -> None:
        def _fetch() -> None:
            try:
                r = httpx.get(f"{self.server_url}/ghosty/state", timeout=2.0)
                if r.status_code == 200:
                    data = r.json()
                    self.root.after(0, lambda: self._apply_status(data))
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=_fetch, daemon=True).start()
        self.root.after(2500, self._poll_state)

    def _start_session(self) -> None:
        self._async_post("/ghosty/start", {"mode": self.mode_var.get()})

    def _apply_mode(self) -> None:
        self._async_post("/ghosty/start", {"mode": self.mode_var.get()})

    def _toggle_pause(self) -> None:
        if self._last_state == "paused":
            self._async_post("/ghosty/resume")
        else:
            self._async_post("/ghosty/pause")

    def _stop_task(self) -> None:
        self._async_post("/ghosty/stop")

    def _exit_ghosty(self) -> None:
        def _bye() -> None:
            try:
                httpx.post(f"{self.server_url}/ghosty/exit", timeout=2.0)
            except Exception:  # noqa: BLE001
                pass
            self.root.after(0, self.root.destroy)

        threading.Thread(target=_bye, daemon=True).start()

    def _quick_cmd(self, instruction: str) -> None:
        self.status_dot.configure(fg="#a78bfa")
        self._set_transient_status(f"Running: {instruction}", seconds=3.0)
        self._async_post(
            "/ghosty/step", {"instruction": instruction, "mode": self.mode_var.get()}
        )

    def _send_command(self) -> None:
        if self._has_placeholder:
            return
        text = self.cmd_var.get().strip()
        if not text:
            return
        self.cmd_var.set("")
        self._append_chat("You", text)
        self.status_dot.configure(fg="#a78bfa")
        self.title_lbl.configure(text=f"Ghosty · thinking ({self.mode_var.get()})")
        self._async_post(
            "/ghosty/step",
            {"instruction": text, "mode": self.mode_var.get()},
            speak_reply=True,
        )

    def _toggle_mic(self) -> None:
        if self.recording and self._rec_proc is not None and self._rec_file is not None:
            self._rec_proc.terminate()
            self._rec_proc.wait(timeout=2.0)
            self.recording = False
            self.mic_btn.configure(text="Mic", bg=self.BG, fg=self.TEXT)
            clip = self._rec_file
            self._rec_proc = None
            self._rec_file = None

            def _transcribe_and_run() -> None:
                try:
                    with clip.open("rb") as fh:
                        r = httpx.post(
                            f"{self.server_url}/voice/transcribe",
                            files={"file": ("mic.wav", fh, "audio/wav")},
                            timeout=15.0,
                        )
                    txt = r.json().get("text", "").strip()
                    if txt:
                        self.root.after(0, lambda t=txt: self._append_chat("You", t))
                        self.root.after(
                            0,
                            lambda t=txt: self._set_transient_status(f'Heard: "{t}"', seconds=4.0),
                        )
                        self._async_post(
                            "/ghosty/step",
                            {"instruction": txt, "mode": self.mode_var.get()},
                            speak_reply=True,
                        )
                except Exception as exc:  # noqa: BLE001
                    msg = f"Voice error: {exc}"
                    self.root.after(0, lambda m=msg: self._set_transient_status(m, seconds=5.0))
                finally:
                    clip.unlink(missing_ok=True)

            threading.Thread(target=_transcribe_and_run, daemon=True).start()
            return

        arecord = shutil.which("arecord")
        if not arecord:
            self._set_transient_status("`arecord` not found for mic capture.", seconds=5.0)
            return
        tmp = Path(tempfile.gettempdir()) / f"ghosty_float_{id(self)}.wav"
        self._rec_file = tmp
        self._rec_proc = subprocess.Popen(
            [arecord, "-f", "S16_LE", "-r", "16000", "-c", "1", str(tmp)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.recording = True
        self.mic_btn.configure(text="Stop●", bg=self.RED, fg="#ffffff")
        self.status_lbl.configure(text="Listening... click Stop● to run.")

    def run(self) -> None:
        self.root.mainloop()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Ghosty Always-On-Top Floating Window")
    parser.add_argument("--server-url", default="http://127.0.0.1:8420")
    args = parser.parse_args(argv)
    GhostyFloatingWindow(server_url=args.server_url).run()


if __name__ == "__main__":
    main()
