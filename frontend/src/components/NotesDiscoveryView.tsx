import { useState } from "react";
import { Compass, FileText } from "lucide-react";

import { EpistemicBadge } from "./EpistemicBadge";
import type { LocalMatch, NoteSummary } from "../types";

export function NotesDiscoveryView({
  notes,
  selectedNote,
  matches,
  onSelectNote,
  onDiscover,
  onCreateNote,
  onDailyNote,
}: {
  notes: NoteSummary[];
  selectedNote: { name: string; content: string } | null;
  matches: LocalMatch[];
  onSelectNote: (filename: string) => void;
  onDiscover: (topic: string) => Promise<void>;
  onCreateNote?: (
    title: string,
    content: string,
    category: string,
    tags: string[]
  ) => Promise<void>;
  onDailyNote?: () => Promise<void>;
}) {
  const [topic, setTopic] = useState("");
  const [searching, setSearching] = useState(false);
  const [noteTitle, setNoteTitle] = useState("");
  const [noteBody, setNoteBody] = useState("");
  const [noteCategory, setNoteCategory] = useState("quick");
  const [noteTags, setNoteTags] = useState("");
  const [savingNote, setSavingNote] = useState(false);

  async function handleCreateNote(e: React.FormEvent) {
    e.preventDefault();
    if (!onCreateNote || !noteTitle.trim() || !noteBody.trim() || savingNote) return;
    setSavingNote(true);
    try {
      await onCreateNote(
        noteTitle.trim(),
        noteBody.trim(),
        noteCategory,
        noteTags.split(",").map((t) => t.trim()).filter(Boolean)
      );
      setNoteTitle("");
      setNoteBody("");
      setNoteTags("");
    } finally {
      setSavingNote(false);
    }
  }

  async function handleDiscover(e: React.FormEvent) {
    e.preventDefault();
    if (topic.trim().length < 2 || searching) return;
    setSearching(true);
    try {
      await onDiscover(topic.trim());
    } finally {
      setSearching(false);
    }
  }

  return (
    <section aria-label="Notes and Local Discovery">
      <div className="section-header">
        <h2>Notes &amp; Local Resource Discovery</h2>
      </div>

      <div className="section-block">
        <h3 style={{ margin: "0 0 0.5rem", fontSize: "1rem" }}>
          Discover Related Local Files, Workspaces &amp; Tools
        </h3>
        <form className="row" onSubmit={handleDiscover} style={{ marginBottom: "0.85rem" }}>
          <input
            aria-label="Topic to match locally"
            className="input"
            style={{ flex: 1, minWidth: "220px" }}
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            placeholder="Describe a project or topic (e.g., python fastapi voice)..."
          />
          <button
            type="submit"
            className="btn btn--primary"
            disabled={searching || topic.trim().length < 2}
          >
            <Compass size={14} aria-hidden="true" /> {searching ? "Scanning..." : "Discover Local"}
          </button>
        </form>

        {matches.length === 0 ? (
          <p className="muted" style={{ margin: 0 }}>
            Enter a topic above to match against indexed downloads, permitted workspaces, and
            installed tools.
          </p>
        ) : (
          <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
            {matches.map((m, idx) => (
              <li
                key={`${m.title}-${idx}`}
                style={{
                  padding: "0.55rem 0",
                  borderBottom: "1px solid var(--border)",
                }}
              >
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <strong>{m.title}</strong>
                  <EpistemicBadge status={m.epistemic_status} />
                </div>
                <div className="muted">
                  [{m.source_type}] {m.location} — {m.reason}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="section-block">
        <div className="row" style={{ justifyContent: "space-between", marginBottom: "0.5rem" }}>
          <h3 style={{ margin: 0, fontSize: "1rem" }}>
            GhostClaw Notes (~/Notes/GhostClaw)
          </h3>
          {onDailyNote && (
            <button type="button" className="btn" onClick={() => void onDailyNote()}>
              Today&apos;s Daily Note
            </button>
          )}
        </div>
        {onCreateNote && (
          <form onSubmit={handleCreateNote} style={{ marginBottom: "0.9rem" }}>
            <div className="row" style={{ marginBottom: "0.45rem" }}>
              <input
                className="input"
                style={{ flex: 1, minWidth: 160 }}
                value={noteTitle}
                onChange={(e) => setNoteTitle(e.target.value)}
                placeholder="Quick note title"
              />
              <select
                className="select"
                value={noteCategory}
                onChange={(e) => setNoteCategory(e.target.value)}
              >
                <option value="quick">Quick</option>
                <option value="project">Project</option>
                <option value="learning">Learning</option>
                <option value="meeting">Meeting</option>
                <option value="idea">Idea</option>
                <option value="followup">Follow-up</option>
              </select>
              <input
                className="input"
                style={{ width: 150 }}
                value={noteTags}
                onChange={(e) => setNoteTags(e.target.value)}
                placeholder="tags, comma"
              />
            </div>
            <div className="row">
              <input
                className="input"
                style={{ flex: 1 }}
                value={noteBody}
                onChange={(e) => setNoteBody(e.target.value)}
                placeholder="Write a note (supports [[Backlinks]] and - [ ] action items)..."
              />
              <button type="submit" className="btn btn--primary" disabled={savingNote}>
                {savingNote ? "Saving..." : "Save Note"}
              </button>
            </div>
          </form>
        )}
        {notes.length === 0 ? (
          <p className="muted" style={{ margin: 0 }}>
            No notes saved yet. Try saying &quot;take a note: ...&quot; in Conversation and
            approving it.
          </p>
        ) : (
          <div className="graph-layout">
            <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
              {notes.map((n) => (
                <li key={n.name} style={{ marginBottom: "0.35rem" }}>
                  <button
                    type="button"
                    className="nav-item"
                    aria-current={selectedNote?.name === n.name ? "page" : undefined}
                    onClick={() => onSelectNote(n.name)}
                    style={{ width: "100%" }}
                  >
                    <span className="nav-item-label">
                      <FileText size={14} aria-hidden="true" />
                      <span>{n.name}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            <div className="graph-inspector">
              {selectedNote ? (
                <>
                  <strong style={{ display: "block", marginBottom: "0.5rem" }}>
                    {selectedNote.name}
                  </strong>
                  <pre
                    style={{
                      whiteSpace: "pre-wrap",
                      margin: 0,
                      fontFamily: "inherit",
                      fontSize: "0.88rem",
                    }}
                  >
                    {selectedNote.content}
                  </pre>
                </>
              ) : (
                <span className="muted">Select a note to read its Markdown content.</span>
              )}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
