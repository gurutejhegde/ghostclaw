# Ghosty V1 — Lightweight Desktop & Browser Assistant

Ghosty is GhostClaw's floating desktop & browser companion for Fedora Linux (COSMIC / Wayland and X11), backed by `GhostySessionService` (`backend/ghostclaw/ghosty/service.py`) and `BrowserController` (`backend/ghostclaw/ghosty/browser.py`).

---

## 1. Dependencies & Setup

- **Python dependencies (installed in `.venv`):** `playwright`, `pytesseract`, `pillow`, `mss`, `psutil`, `httpx`.
- **Optional system packages on Fedora:**
  - **Tesseract OCR** (for fallback screen OCR with bounding boxes & confidence):
    ```bash
    sudo dnf install tesseract
    ```
  - **Playwright Chromium** (for Playwright-managed browser automation when no CDP Chrome/Chromium is running):
    ```bash
    uv run playwright install chromium
    ```
  - **Existing Chromium/Chrome CDP attach (preserves your active tabs & profile):**
    Start Chromium/Chrome with remote debugging enabled on port `9222`:
    ```bash
    chromium --remote-debugging-port=9222
    ```
  - **Wayland desktop input (`ydotoold`):** Needed only for native OS-level typing/clicking outside the browser on Wayland.

---

## 2. Launching Ghosty

1. **Always-On-Top Floating Window (Top-Middle):**
   ```bash
   uv run ghostclaw serve --with-kairo
   uv run ghosty --float
   ```
   Or click the **Pop-out (`↗`)** button in the Web UI (`http://127.0.0.1:8420`).
   - Supports dragging, **Minimize/Expand (`—`/`+`)**, **Expandable task log (`▾`/`▴`)**, **Pause/Resume (`⏸`/`▶`)**, **Immediate Stop (`■`)**, **Mic (`🎤`)**, **Settings (`⚙`)**, and **Exit (`×`)**.
2. **Web UI & Hands-Free Voice:**
   - Click **Ghosty** in the top-right header, switch to `live`, and use the **Live waveform** button (`WS /ws/voice?target=ghosty`) for continuous VAD voice commands.
3. **CLI & Conversational (`"Ghosty"`):**
   - `uv run ghosty` or `uv run ghosty --voice --with-kairo`
   - Say `"Ghosty, open a new browser tab"`, `"Search Google for FastAPI tutorials"`, `"Open YouTube"`, `"Search YouTube for Python agent tutorials"`, `"Open the video titled ..."`, `"Scroll down"`, `"Find ... on this page"`, `"Go back and open a new tab"`, `"Pause"`, `"Resume"`, or `"Stop"`.

---

## 3. Known Limitations & Browser Notes

- **Firefox vs. Chromium:** Firefox does not support Chromium CDP (`connect_over_cdp`) for attaching to an already-open personal Firefox session. Without an active CDP Chromium session or Playwright browser binary, Ghosty falls back honestly to `xdg-open` for opening URLs/searches in your default browser and cannot inspect live Firefox DOM elements.
- **No multimodal LLM dependency:** Perception uses Playwright DOM inspection first, AT-SPI2 (`pyatspi`) second, and Tesseract OCR third.
