import { useEffect, useState } from "react";
import { RotateCcw, ThumbsDown, ThumbsUp, X } from "lucide-react";

import { api } from "../api";
import { EpistemicBadge } from "./EpistemicBadge";
import type { RecoveryResponse, WeeklyReviewReport } from "../types";

export function RecoveryPpiView({
  recovery,
  review,
  onLogActivity,
  onFeedback,
}: {
  recovery: RecoveryResponse | null;
  review: WeeklyReviewReport | null;
  onLogActivity: (category: string, minutes: number, summary: string) => Promise<void>;
  onFeedback: (key: string, outcome: "helpful" | "not_helpful") => Promise<void>;
}) {
  const [category, setCategory] = useState("coding");
  const [minutes, setMinutes] = useState(30);
  const [summary, setSummary] = useState("");
  const [logging, setLogging] = useState(false);
  const [runs, setRuns] = useState<Array<Record<string, any>>>([]);
  const [runErr, setRunErr] = useState<string | null>(null);

  async function refreshRuns() {
    try {
      setRuns(await api.listRecoveryRuns());
    } catch {
      // non-fatal
    }
  }

  useEffect(() => {
    void refreshRuns();
  }, []);

  async function handleLogSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!summary.trim() || logging) return;
    setLogging(true);
    try {
      await onLogActivity(category, minutes, summary.trim());
      setSummary("");
    } finally {
      setLogging(false);
    }
  }

  const maxCatMinutes = Math.max(
    1,
    ...Object.values(review?.time_by_category ?? { none: 1 })
  );

  return (
    <section aria-label="Context Recovery and Personal Performance Intelligence">
      <div className="section-header">
        <h2>Context Recovery &amp; Performance Intelligence</h2>
        {review && <EpistemicBadge status={review.epistemic_status} />}
      </div>

      <div className="section-block">
        <h3 style={{ margin: "0 0 0.45rem", fontSize: "1rem" }}>Work Session Recovery</h3>
        <p className="prose" style={{ whiteSpace: "pre-wrap", margin: "0 0 0.6rem" }}>
          {recovery?.summary || "No interrupted work session checkpoint recorded yet."}
        </p>
        {recovery?.checkpoint && (
          <div className="muted">
            <div>
              <strong>Active intention:</strong> {recovery.checkpoint.active_intention}
            </div>
            <div>
              <strong>Open tasks:</strong>{" "}
              {recovery.checkpoint.open_tasks.join(", ") || "None"}
            </div>
            <div>
              <strong>Next actions:</strong>{" "}
              {recovery.checkpoint.next_actions.join(", ") || "None"}
            </div>
          </div>
        )}
      </div>

      {runs.length > 0 && (
        <div className="section-block">
          <h3 style={{ margin: "0 0 0.5rem", fontSize: "1rem" }}>Workflow Recovery Ledger</h3>
          {runErr && <div className="error-bar">{runErr}</div>}
          {runs.map((run) => (
            <div
              key={run.id}
              className="row"
              style={{
                justifyContent: "space-between",
                padding: "0.45rem 0",
                borderBottom: "1px solid var(--border)",
              }}
            >
              <div>
                <strong>{run.title}</strong>{" "}
                <span className="muted">
                  ({run.status} · {run.is_idempotent ? "safe retry" : "non-idempotent"} · retries{" "}
                  {run.retry_count}/{run.max_retries})
                </span>
                {run.failure_reason && (
                  <div className="muted" style={{ fontSize: "0.8rem" }}>
                    Reason: {run.failure_reason}
                  </div>
                )}
              </div>
              {run.status === "failed" && (
                <div className="row">
                  <button
                    type="button"
                    className="btn"
                    disabled={!run.is_idempotent}
                    onClick={async () => {
                      setRunErr(null);
                      try {
                        await api.resumeRecoveryRun(run.id);
                        await refreshRuns();
                      } catch (err) {
                        setRunErr(err instanceof Error ? err.message : "Resume blocked");
                      }
                    }}
                  >
                    <RotateCcw size={13} aria-hidden="true" /> Resume
                  </button>
                  <button
                    type="button"
                    className="btn"
                    onClick={async () => {
                      await api.dismissRecoveryRun(run.id);
                      await refreshRuns();
                    }}
                  >
                    <X size={13} aria-hidden="true" /> Dismiss
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {review && (
        <>
          <div className="metrics-strip">
            <div>
              <div className="muted">Tracked ({review.window_days}d)</div>
              <div className="metric-val">{review.total_minutes}m</div>
            </div>
            <div>
              <div className="muted">Confirmed Goals</div>
              <div className="metric-val">{review.confirmed_goals.length}</div>
            </div>
            <div>
              <div className="muted">Detected Patterns</div>
              <div className="metric-val">{review.patterns.length}</div>
            </div>
            <div>
              <div className="muted">Recommendations</div>
              <div className="metric-val">{review.recommendations.length}</div>
            </div>
          </div>

          <div className="section-block">
            <h3 style={{ margin: "0 0 0.45rem", fontSize: "1rem" }}>Weekly Behavioural Review</h3>
            <p className="prose" style={{ margin: "0 0 0.75rem" }}>
              {review.narrative_summary}
            </p>
            {Object.keys(review.time_by_category).length > 0 && (
              <div style={{ maxWidth: "460px" }}>
                {Object.entries(review.time_by_category).map(([cat, mins]) => (
                  <div key={cat} style={{ marginBottom: "0.55rem" }}>
                    <div className="status-line" style={{ fontSize: "0.85rem" }}>
                      <span style={{ textTransform: "capitalize" }}>{cat}</span>
                      <span className="muted">{mins}m</span>
                    </div>
                    <div className="bar-track">
                      <div
                        className="bar-fill"
                        style={{ width: `${Math.round((mins / maxCatMinutes) * 100)}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {review.patterns.length > 0 && (
            <div className="section-block">
              <h3 style={{ margin: "0 0 0.5rem", fontSize: "1rem" }}>
                Bottlenecks &amp; Patterns
              </h3>
              {review.patterns.map((p) => (
                <div key={p.key} style={{ marginBottom: "0.75rem" }}>
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <strong>{p.title}</strong>
                    <EpistemicBadge status={p.epistemic_status} />
                  </div>
                  <div className="muted">{p.evidence.join(" · ")}</div>
                  {p.clarification_question && (
                    <div style={{ fontSize: "0.88rem", marginTop: "0.25rem" }}>
                      <strong>Clarify:</strong> {p.clarification_question}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          {review.recommendations.length > 0 && (
            <div className="section-block">
              <h3 style={{ margin: "0 0 0.5rem", fontSize: "1rem" }}>
                Coaching Recommendations
              </h3>
              {review.recommendations.map((rec) => (
                <div
                  key={rec.key}
                  className="row"
                  style={{ justifyContent: "space-between", marginBottom: "0.65rem" }}
                >
                  <div className="prose">
                    <strong>{rec.title}</strong>
                    <div className="muted">{rec.rationale}</div>
                  </div>
                  <div className="row">
                    <button
                      type="button"
                      className="btn"
                      aria-label={`Mark ${rec.title} helpful`}
                      onClick={() => void onFeedback(rec.key, "helpful")}
                    >
                      <ThumbsUp size={14} aria-hidden="true" /> Helpful
                    </button>
                    <button
                      type="button"
                      className="btn"
                      aria-label={`Mark ${rec.title} not helpful`}
                      onClick={() => void onFeedback(rec.key, "not_helpful")}
                    >
                      <ThumbsDown size={14} aria-hidden="true" /> Not helpful
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      <div className="section-block">
        <h3 style={{ margin: "0 0 0.5rem", fontSize: "1rem" }}>Log Work Activity</h3>
        <form className="row" onSubmit={handleLogSubmit}>
          <select
            aria-label="Activity category"
            className="select"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          >
            <option value="coding">Coding</option>
            <option value="research">Research</option>
            <option value="planning">Planning</option>
            <option value="writing">Writing</option>
            <option value="review">Review</option>
            <option value="habit">Habit</option>
          </select>
          <input
            aria-label="Duration in minutes"
            type="number"
            min={1}
            max={600}
            className="input"
            style={{ width: "90px" }}
            value={minutes}
            onChange={(e) => setMinutes(Number(e.target.value) || 15)}
          />
          <input
            aria-label="Activity summary"
            className="input"
            style={{ flex: 1, minWidth: "200px" }}
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
            placeholder="What did you work on?"
          />
          <button type="submit" className="btn btn--primary" disabled={logging}>
            {logging ? "Saving..." : "Log Activity"}
          </button>
        </form>
      </div>
    </section>
  );
}
