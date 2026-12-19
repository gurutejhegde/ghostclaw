import { Volume2, VolumeX } from "lucide-react";

import type { CatState } from "../types";

const STATE_COPY: Record<CatState, { label: string; hint: string }> = {
  sleeping: { label: "Resting", hint: "Click or press Alt+G to wake" },
  waking: { label: "Awake", hint: "Ready when you are" },
  listening: { label: "Listening", hint: "Capturing voice input" },
  thinking: { label: "Thinking", hint: "Agents coordinating..." },
  writing: { label: "Writing", hint: "Updating Intention Graph" },
  alert: { label: "Needs review", hint: "Approval waiting in queue" },
};

export function playMeowChime() {
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "triangle";
    const now = ctx.currentTime;
    osc.frequency.setValueAtTime(520, now);
    osc.frequency.exponentialRampToValueAtTime(700, now + 0.09);
    osc.frequency.exponentialRampToValueAtTime(460, now + 0.24);
    gain.gain.setValueAtTime(0.001, now);
    gain.gain.exponentialRampToValueAtTime(0.09, now + 0.05);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.26);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.27);
  } catch {
    // Audio playback may be blocked prior to user gesture
  }
}

export function GhostCatSvg({
  state,
  size = 44,
}: {
  state: CatState;
  size?: number;
}) {
  return (
    <svg
      width={size}
      height={Math.round(size * 0.88)}
      viewBox="0 0 72 64"
      className={`cat-svg cat-state--${state}`}
      role="img"
      aria-hidden="true"
    >
      {/* Listening ring */}
      {state === "listening" && (
        <circle
          cx="30"
          cy="26"
          r="20"
          fill="none"
          stroke="#38bdf8"
          strokeWidth="1.8"
          strokeDasharray="4 3"
          className="cat-listen-ring"
        />
      )}

      {/* Tail */}
      <path
        d="M46 46 Q60 44 60 32 Q60 26 55 26"
        fill="none"
        stroke="#27272a"
        strokeWidth="4.2"
        strokeLinecap="round"
        className="cat-tail"
      />

      <g className="cat-body">
        <ellipse cx="34" cy="43" rx="14" ry="11" fill="#27272a" />
        <path
          d="M23 34 Q30 37 38 34"
          fill="none"
          stroke="#38bdf8"
          strokeWidth="2.5"
          strokeLinecap="round"
        />
        <polygon points="18,22 20,10 28,18" fill="#27272a" />
        <polygon points="42,22 40,10 32,18" fill="#27272a" />
        <polygon points="20,20 21,13 26,18" fill="#71717a" />
        <polygon points="40,20 39,13 34,18" fill="#71717a" />
        <ellipse cx="30" cy="25" rx="13" ry="11" fill="#27272a" />

        {state === "sleeping" ? (
          <>
            <path d="M23 25 Q25 27 27 25" fill="none" stroke="#e4e4e7" strokeWidth="1.6" strokeLinecap="round" />
            <path d="M33 25 Q35 27 37 25" fill="none" stroke="#e4e4e7" strokeWidth="1.6" strokeLinecap="round" />
            <text x="45" y="16" fontSize="8" fill="#71717a" fontWeight="600">z</text>
            <text x="51" y="11" fontSize="6" fill="#a1a1aa" fontWeight="600">z</text>
          </>
        ) : (
          <>
            <circle cx="25" cy="24.5" r="2.2" fill={state === "alert" ? "#fbbf24" : "#38bdf8"} />
            <circle cx="35" cy="24.5" r="2.2" fill={state === "alert" ? "#fbbf24" : "#38bdf8"} />
            <circle cx="25.6" cy="23.9" r="0.7" fill="#ffffff" />
            <circle cx="35.6" cy="23.9" r="0.7" fill="#ffffff" />
          </>
        )}

        <polygon points="29,28 31,28 30,29.5" fill="#f472b6" />
        <ellipse cx="26" cy="53" rx="3.5" ry="2.2" fill="#18181b" />
        <ellipse cx="39" cy="53" rx="3.5" ry="2.2" fill="#18181b" />

        {state === "writing" && (
          <g>
            <rect x="44" y="42" width="10" height="12" rx="1.5" fill="#ffffff" stroke="#38bdf8" strokeWidth="1.2" />
            <line x1="46" y1="46" x2="52" y2="46" stroke="#64748b" strokeWidth="1" />
            <line x1="46" y1="49" x2="51" y2="49" stroke="#64748b" strokeWidth="1" />
          </g>
        )}

        {state === "alert" && <circle cx="52" cy="18" r="4.5" fill="#f59e0b" />}
      </g>
    </svg>
  );
}

export function GhostCat({
  state,
  muted,
  onToggleMute,
  onWake,
}: {
  state: CatState;
  muted: boolean;
  onToggleMute: () => void;
  onWake: () => void;
}) {
  const copy = STATE_COPY[state];

  return (
    <div className="cat-pill" aria-label="GhostCat status companion">
      <button
        type="button"
        className="cat-pill__trigger"
        onClick={onWake}
        aria-label={`GhostCat is ${copy.label}. ${copy.hint}`}
        title={copy.hint}
      >
        <GhostCatSvg state={state} size={28} />
        <span className="cat-pill__label">{copy.label}</span>
      </button>
      <button
        type="button"
        className="icon-btn icon-btn--ghost"
        aria-label={muted ? "Unmute GhostCat wake chime" : "Mute GhostCat wake chime"}
        title={muted ? "Unmute wake chime" : "Mute wake chime"}
        onClick={onToggleMute}
      >
        {muted ? <VolumeX size={13} aria-hidden="true" /> : <Volume2 size={13} aria-hidden="true" />}
      </button>
    </div>
  );
}
