import { useEffect, useState } from "react";
import { Calendar, CheckCircle2, FolderSearch } from "lucide-react";

import { api } from "../api";

type SubTab = "directories" | "routines";

export function WorkspaceHubView({ projectId }: { projectId: string }) {
  const [sub, setSub] = useState<SubTab>("directories");
  const [error, setError] = useState<string | null>(null);

  // Directory Intelligence
  const [dirPath, setDirPath] = useState("");
  const [scanning, setScanning] = useState(false);
  const [scanReport, setScanReport] = useState<Record<string, any> | null>(null);
  const [scanHistory, setScanHistory] = useState<Array<Record<string, any>>>([]);
  const [dirQuestion, setDirQuestion] = useState("");
  const [dirAnswer, setDirAnswer] = useState<string>("");

  // Routines & Daily Overview
  const [overview, setOverview] = useState<Record<string, any> | null>(null);
  const [rtnName, setRtnName] = useState("");
  const [rtnCategory, setRtnCategory] = useState("work");
  const [rtnTasks, setRtnTasks] = useState("");
  const [remTitle, setRemTitle] = useState("");
  const [remDue, setRemDue] = useState("");

  async function refreshAll() {
    setError(null);
    try {
      const [scans, ov] = await Promise.all([
        api.listDirectoryScans(),
        api.dailyOverview(projectId || undefined),
      ]);
      setScanHistory(scans);
      setOverview(ov);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load workspace data");
    }
  }

  useEffect(() => {
    void refreshAll();
  }, [projectId]);

  async function handleScan(e: React.FormEvent) {
    e.preventDefault();
    if (!dirPath.trim() || scanning) return;
    setScanning(true);
    setError(null);
    try {
      const rep = await api.scanDirectory(dirPath.trim(), projectId || undefined);
      setScanReport(rep);
      setScanHistory(await api.listDirectoryScans());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Directory scan failed");
    } finally {
      setScanning(false);
    }
  }

  async function handleAskDir(e: React.FormEvent) {
    e.preventDefault();
    if (!dirPath.trim() || !dirQuestion.trim()) return;
    try {
      const res = await api.askDirectory(dirPath.trim(), dirQuestion.trim(), projectId || undefined);
      setDirAnswer(res.answer);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Directory query failed");
    }
  }

  async function handleAddRoutine(e: React.FormEvent) {
    e.preventDefault();
    if (!rtnName.trim()) return;
    try {
      await api.createRoutine({
        name: rtnName.trim(),
        category: rtnCategory,
        tasks: rtnTasks
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        project_id: projectId || null,
      });
      setRtnName("");
      setRtnTasks("");
      setOverview(await api.dailyOverview(projectId || undefined));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create routine");
    }
  }

  async function handleAddReminder(e: React.FormEvent) {
    e.preventDefault();
    if (!remTitle.trim() || !remDue.trim()) return;
    try {
      await api.createReminder({
        title: remTitle.trim(),
        due_at: new Date(remDue).toISOString(),
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
      });
      setRemTitle("");
      setRemDue("");
      setOverview(await api.dailyOverview(projectId || undefined));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create reminder");
    }
  }

  return (
    <section aria-label="Workspace Hub">
      <div className="section-header" style={{ marginBottom: "0.9rem" }}>
        <h2 className="section-title">Workspace</h2>
        <div className="row">
          <button
            type="button"
            className={`btn ${sub === "directories" ? "btn--primary" : ""}`}
            onClick={() => setSub("directories")}
          >
            <FolderSearch size={14} aria-hidden="true" /> Directories
          </button>
          <button
            type="button"
            className={`btn ${sub === "routines" ? "btn--primary" : ""}`}
            onClick={() => setSub("routines")}
          >
            <Calendar size={14} aria-hidden="true" /> Daily &amp; Routines
          </button>
        </div>
      </div>

      {error && <div className="error-bar">{error}</div>}

      {sub === "directories" && (
        <div>
          <div className="section-block">
            <h3 style={{ margin: "0 0 0.5rem", fontSize: "1rem" }}>
              Scan Directory (Read-Only)
            </h3>
            <form className="row" onSubmit={handleScan} style={{ marginBottom: "0.65rem" }}>
              <input
                className="input"
                style={{ flex: 1, minWidth: 260 }}
                value={dirPath}
                onChange={(e) => setDirPath(e.target.value)}
                placeholder="/home/you/projects/ghostclaw or ~/Downloads"
              />
              <button type="submit" className="btn btn--primary" disabled={scanning}>
                {scanning ? "Scanning..." : "Scan & Link"}
              </button>
              <button
                type="button"
                className="btn"
                disabled={scanning}
                title="Scan ~/Downloads, ~/Documents, and the current project directory"
                onClick={async () => {
                  setScanning(true);
                  setError(null);
                  try {
                    const multi = await api.scanDefaultDirectories(projectId || undefined);
                    setDirAnswer(
                      `Scanned ${(multi.scanned_roots as string[]).length} default folder(s): ` +
                        `${multi.total_files} files, ${multi.total_relationships} relationships, ` +
                        `${multi.total_duplicate_groups} duplicate groups.`
                    );
                    setScanHistory(await api.listDirectoryScans());
                  } catch (err) {
                    setError(err instanceof Error ? err.message : "Default folder scan failed");
                  } finally {
                    setScanning(false);
                  }
                }}
              >
                Scan Defaults
              </button>
            </form>
            <form className="row" onSubmit={handleAskDir}>
              <input
                className="input"
                style={{ flex: 1, minWidth: 260 }}
                value={dirQuestion}
                onChange={(e) => setDirQuestion(e.target.value)}
                placeholder="Ask: What is inside? Any duplicates? Which files relate to GhostClaw?"
              />
              <button type="submit" className="btn">Ask</button>
            </form>
            {dirAnswer && (
              <p className="prose" style={{ marginTop: "0.6rem", whiteSpace: "pre-wrap" }}>
                {dirAnswer}
              </p>
            )}
          </div>

          {scanReport && (
            <div className="section-block">
              <h3 style={{ margin: "0 0 0.5rem", fontSize: "1rem" }}>
                Scan Result — {scanReport.root_path}
              </h3>
              <div className="muted" style={{ marginBottom: "0.6rem" }}>
                {scanReport.file_count} files · {scanReport.dir_count} folders ·{" "}
                {scanReport.duplicate_groups?.length ?? 0} duplicate groups ·{" "}
                {scanReport.relationships?.length ?? 0} relationships ·{" "}
                {scanReport.skipped_sensitive ?? 0} sensitive skipped
              </div>
              {scanReport.detected_projects?.length > 0 && (
                <div style={{ marginBottom: "0.5rem", fontSize: "0.86rem" }}>
                  <strong>Detected projects:</strong> {scanReport.detected_projects.join(", ")}
                </div>
              )}
              {scanReport.relationships?.length > 0 && (
                <ul style={{ listStyle: "none", padding: 0, margin: "0.4rem 0 0" }}>
                  {scanReport.relationships.slice(0, 12).map((rel: any, idx: number) => (
                    <li
                      key={`${rel.source}-${rel.target}-${idx}`}
                      style={{
                        padding: "0.35rem 0",
                        borderBottom: "1px solid var(--border)",
                        fontSize: "0.83rem",
                      }}
                    >
                      <strong>[{rel.relation}]</strong> {rel.source} ↔ {rel.target}{" "}
                      <span className="muted">— {rel.rationale}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {scanHistory.length > 0 && (
            <div className="section-block">
              <h3 style={{ margin: "0 0 0.5rem", fontSize: "1rem" }}>Scan History</h3>
              <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
                {scanHistory.slice(0, 8).map((s) => (
                  <li
                    key={s.id}
                    style={{
                      padding: "0.4rem 0",
                      borderBottom: "1px solid var(--border)",
                      fontSize: "0.84rem",
                    }}
                  >
                    <strong>{s.root_path}</strong>{" "}
                    <span className="muted">
                      ({s.file_count} files, {s.relationship_count} links, {s.duplicate_groups} dupes)
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {sub === "routines" && (
        <div>
          {overview?.suggestions?.length > 0 && (
            <div className="section-block">
              <h3 style={{ margin: "0 0 0.4rem", fontSize: "1rem" }}>Daily Suggestions</h3>
              {overview!.suggestions.map((s: string, i: number) => (
                <div key={i} className="muted" style={{ marginBottom: 4 }}>
                  • {s}
                </div>
              ))}
            </div>
          )}

          <div className="section-block">
            <h3 style={{ margin: "0 0 0.5rem", fontSize: "1rem" }}>Today&apos;s Routines</h3>
            {(overview?.routines ?? []).length === 0 ? (
              <p className="muted" style={{ margin: "0 0 0.6rem" }}>
                No routines yet. Add your first recurring routine below.
              </p>
            ) : (
              <ul style={{ listStyle: "none", padding: 0, margin: "0 0 0.8rem" }}>
                {overview!.routines.map((r: any) => (
                  <li
                    key={r.id}
                    className="row"
                    style={{
                      justifyContent: "space-between",
                      padding: "0.45rem 0",
                      borderBottom: "1px solid var(--border)",
                    }}
                  >
                    <div>
                      <strong>{r.name}</strong>{" "}
                      <span className="muted">
                        ({r.category} · {r.recurrence})
                      </span>
                      {r.tasks?.length > 0 && (
                        <div className="muted" style={{ fontSize: "0.8rem" }}>
                          {r.tasks.join(" · ")}
                        </div>
                      )}
                    </div>
                    <button
                      type="button"
                      className="btn"
                      disabled={r.completed_today}
                      onClick={async () => {
                        await api.completeRoutine(r.id, r.tasks ?? []);
                        setOverview(await api.dailyOverview(projectId || undefined));
                      }}
                    >
                      <CheckCircle2 size={14} aria-hidden="true" />{" "}
                      {r.completed_today ? "Done today" : "Complete"}
                    </button>
                  </li>
                ))}
              </ul>
            )}

            <form className="row" onSubmit={handleAddRoutine}>
              <input
                className="input"
                value={rtnName}
                onChange={(e) => setRtnName(e.target.value)}
                placeholder="Routine name (e.g. Morning Review)"
              />
              <select
                className="select"
                value={rtnCategory}
                onChange={(e) => setRtnCategory(e.target.value)}
              >
                <option value="morning">Morning</option>
                <option value="study">Study</option>
                <option value="work">Work</option>
                <option value="project">Project</option>
                <option value="evening">Evening</option>
                <option value="custom">Custom</option>
              </select>
              <input
                className="input"
                style={{ flex: 1, minWidth: 160 }}
                value={rtnTasks}
                onChange={(e) => setRtnTasks(e.target.value)}
                placeholder="Tasks (comma-separated)"
              />
              <button type="submit" className="btn btn--primary">Add Routine</button>
            </form>
          </div>

          <div className="section-block">
            <h3 style={{ margin: "0 0 0.5rem", fontSize: "1rem" }}>Reminders</h3>
            <form className="row" onSubmit={handleAddReminder} style={{ marginBottom: "0.6rem" }}>
              <input
                className="input"
                style={{ flex: 1, minWidth: 180 }}
                value={remTitle}
                onChange={(e) => setRemTitle(e.target.value)}
                placeholder="Reminder title"
              />
              <input
                type="datetime-local"
                className="input"
                value={remDue}
                onChange={(e) => setRemDue(e.target.value)}
              />
              <button type="submit" className="btn">Set Reminder</button>
            </form>
            {(overview?.reminders ?? []).map((rem: any) => (
              <div
                key={rem.id}
                className="muted"
                style={{ padding: "0.3rem 0", fontSize: "0.84rem" }}
              >
                • <strong>{rem.title}</strong> — {new Date(rem.due_at).toLocaleString()} ({rem.recurrence})
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
