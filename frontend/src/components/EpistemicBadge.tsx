import type { EpistemicStatus } from "../types";

const EPISTEMIC_META: Record<EpistemicStatus, { label: string; hint: string }> = {
  confirmed: { label: "Confirmed", hint: "Explicitly verified by you" },
  observed: { label: "Observed", hint: "Detected from local activity" },
  agent_reported: { label: "Agent", hint: "Reported via MCP coding agent" },
  hypothesis: { label: "Hypothesis", hint: "AI interpretation — needs review" },
  unknown: { label: "Unknown", hint: "Open question to clarify" },
};

export function EpistemicBadge({ status }: { status: EpistemicStatus }) {
  const meta = EPISTEMIC_META[status] ?? EPISTEMIC_META.hypothesis;
  return (
    <span className={`badge badge--${status}`} title={meta.hint}>
      {meta.label}
    </span>
  );
}
