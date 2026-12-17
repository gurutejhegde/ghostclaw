import { useEffect, useRef, useState } from "react";
import { Brain, CheckSquare, History, MessageSquare, Mic, MicOff, Shield, Volume2 } from "lucide-react";

import { api } from "./api";
import { EpistemicBadge } from "./components/EpistemicBadge";
import type {
  ApprovalItem,
  ChatMode,
  EpistemicStatus,
  GraphNode,
  HealthStatus,
  OrchestratorResponse,
  PermissionGrant,
  RecoveryResponse,
} from "./types";

type Tab = "chat" | "graph" | "recovery" | "approvals";

interface ChatEntry {
  role: "user" | "assistant";
  text: string;
  meta?: OrchestratorResponse;
}

export function App() {
  const [tab, setTab] = useState<Tab>("chat");
  const [projectId, setProjectId] = useState("proj_gc");
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Chat state
  const [mode, setMode] = useState<ChatMode>("auto");
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<ChatEntry[]>([]);
  const [sending, setSending] = useState(false);
  const [recording, setRecording] = useState(false);
  const [resolvedInline, setResolvedInline] = useState<Record<string, "approved" | "rejected">>({});
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);

  // Graph state
  const [nodes, setNodes] = useState<GraphNode[]>([]);
  const [searchQ, setSearchQ] = useState("");
  const [epFilter, setEpFilter] = useState<EpistemicStatus | "">("");

  // Recovery state
  const [recovery, setRecovery] = useState<RecoveryResponse | null>(null);

  // Approvals & Permissions state
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [permissions, setPermissions] = useState<PermissionGrant[]>([]);
  const [newScopeType, setNewScopeType] = useState("watch_dir");
  const [newScopeValue, setNewScopeValue] = useState("");

  async function refreshHealth() {
    try {
      setHealth(await api.health());
    } catch {
      setHealth(null);
    }
  }

  async function refreshGraph() {
    try {
      setNodes(await api.listNodes(projectId || undefined, epFilter, searchQ || undefined));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load graph");
    }
  }

  async function refreshRecovery() {
    try {
      setRecovery(await api.recover(projectId || undefined));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load recovery");
    }
  }

  async function refreshApprovals() {
    try {
      const [appr, perms] = await Promise.all([api.listApprovals(), api.listPermissions()]);
      setApprovals(appr);
      setPermissions(perms);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load approvals");
    }
  }

  useEffect(() => {
    void refreshHealth();
  }, []);

  useEffect(() => {
    setError(null);
    if (tab === "graph") void refreshGraph();
    if (tab === "recovery") void refreshRecovery();
    if (tab === "approvals") void refreshApprovals();
  }, [tab, projectId, epFilter]);

  async function sendMessage(text: string) {
    const trimmed = text.trim();
    if (!trimmed || sending) return;
    setError(null);
    setSending(true);
    setMessages((prev) => [...prev, { role: "user", text: trimmed }]);
    setInput("");
    try {
      const res = await api.chat(trimmed, projectId, mode);
      setMessages((prev) => [...prev, { role: "assistant", text: res.reply, meta: res }]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chat request failed");
    } finally {
      setSending(false);
    }
  }

  async function handleSend(e: React.FormEvent) {
    e.preventDefault();
    await sendMessage(input);
  }

  async function toggleMic() {
    if (recording && recorderRef.current) {
      recorderRef.current.stop();
      setRecording(false);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
        try {
          const { text } = await api.voiceTranscribe(blob);
          if (text.trim()) {
            await sendMessage(text);
          }
        } catch (err) {
          setError(err instanceof Error ? err.message : "Voice transcription failed");
        }
      };
      recorderRef.current = recorder;
      recorder.start();
      setRecording(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Microphone access unavailable");
    }
  }

  async function handleSpeak(text: string) {
    try {
      const wavBlob = await api.voiceSynthesize(text);
      const url = URL.createObjectURL(wavBlob);
      const audio = new Audio(url);
      audio.onended = () => URL.revokeObjectURL(url);
      await audio.play();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Voice synthesis unavailable");
    }
  }

  async function handleInlineApproval(id: string, decision: "approved" | "rejected") {
    try {
      await api.resolveApproval(id, decision);
      setResolvedInline((prev) => ({ ...prev, [id]: decision }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resolve approval");
    }
  }

  async function handleConfirmNode(nodeId: string) {
    await api.confirmNode(nodeId);
    await refreshGraph();
  }

  async function handleSimulate() {
    await api.simulateObservation("tutorial_download", projectId);
    await refreshGraph();
  }

  async function handleConnectIdeas() {
    await api.connectIdeas(projectId || undefined);
    await refreshGraph();
  }

  async function handleResolveApproval(id: string, decision: "approved" | "rejected") {
    await api.resolveApproval(id, decision);
    await refreshApprovals();
  }

  async function handleGrantPermission(e: React.FormEvent) {
    e.preventDefault();
    if (!newScopeValue.trim()) return;
    await api.grantPermission(newScopeType, newScopeValue.trim());
    setNewScopeValue("");
    await refreshApprovals();
  }

  return (
    <div className="app-shell">
      <aside className="sidebar" aria-label="Primary navigation">
        <div className="brand">
          <h1>GhostClaw</h1>
          <p>Personal Cognitive Agent</p>
        </div>

        <nav className="nav-list">
          <button
            type="button"
            className="nav-btn"
            aria-current={tab === "chat" ? "page" : undefined}
            onClick={() => setTab("chat")}
          >
            <MessageSquare size={16} aria-hidden="true" />
            <span>Conversation</span>
          </button>
          <button
            type="button"
            className="nav-btn"
            aria-current={tab === "graph" ? "page" : undefined}
            onClick={() => setTab("graph")}
          >
            <Brain size={16} aria-hidden="true" />
            <span>Intention Graph</span>
          </button>
          <button
            type="button"
            className="nav-btn"
            aria-current={tab === "recovery" ? "page" : undefined}
            onClick={() => setTab("recovery")}
          >
            <History size={16} aria-hidden="true" />
            <span>Context Recovery</span>
          </button>
          <button
            type="button"
            className="nav-btn"
            aria-current={tab === "approvals" ? "page" : undefined}
            onClick={() => setTab("approvals")}
          >
            <Shield size={16} aria-hidden="true" />
            <span>Approvals &amp; Scopes</span>
          </button>
        </nav>

        <div className="status-box" aria-live="polite">
          <div>
            <strong>Backend:</strong> {health ? `v${health.version}` : "Offline"}
          </div>
          <div>
            <strong>LLM:</strong>{" "}
            {health ? `${health.llm_provider} (${health.llm_healthy ? "ready" : "offline"})` : "—"}
          </div>
          <div>
            <strong>Kairo Voice:</strong>{" "}
            {health?.kairo_enabled ? (health.kairo_healthy ? "ready" : "offline") : "disabled"}
          </div>
        </div>
      </aside>

      <main className="main-pane">
        <div className="toolbar">
          <label className="row">
            <span className="muted">Project Scope:</span>
            <input
              aria-label="Project Scope"
              className="input"
              value={projectId}
              onChange={(e) => setProjectId(e.target.value)}
              placeholder="proj_gc"
            />
          </label>
        </div>

        {error && (
          <div className="error-banner" role="alert">
            {error}
          </div>
        )}

        {tab === "chat" && (
          <section aria-label="Conversation">
            <div className="chat-log">
              {messages.length === 0 && (
                <div className="panel muted">
                  Share a goal to onboard, ask for critical reasoning, or recover an interrupted
                  session. Epistemic tags show what is confirmed vs. hypothesized.
                </div>
              )}
              {messages.map((m, idx) => (
                <article
                  key={idx}
                  className={`chat-turn ${m.role === "user" ? "chat-turn--user" : ""}`}
                >
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <strong>{m.role === "user" ? "You" : "GhostClaw"}</strong>
                    <div className="row">
                      {m.role === "assistant" && health?.kairo_healthy && (
                        <button
                          type="button"
                          className="btn"
                          aria-label="Speak reply"
                          onClick={() => void handleSpeak(m.text)}
                        >
                          <Volume2 size={14} aria-hidden="true" />
                        </button>
                      )}
                      {m.meta && <EpistemicBadge status={m.meta.epistemic_status} />}
                    </div>
                  </div>
                  <p style={{ whiteSpace: "pre-wrap", marginBottom: 0 }}>{m.text}</p>
                  {m.meta && m.meta.clarification_questions.length > 0 && (
                    <div className="muted" style={{ marginTop: "0.5rem" }}>
                      <strong>Clarify:</strong> {m.meta.clarification_questions.join(" | ")}
                    </div>
                  )}
                  {m.meta && m.meta.approval_ids.length > 0 && (
                    <div className="row" style={{ marginTop: "0.6rem" }}>
                      {m.meta.approval_ids.map((aid) =>
                        resolvedInline[aid] ? (
                          <span key={aid} className="muted">
                            Action {resolvedInline[aid]} ({aid})
                          </span>
                        ) : (
                          <span key={aid} className="row">
                            <button
                              type="button"
                              className="btn btn--primary"
                              onClick={() => void handleInlineApproval(aid, "approved")}
                            >
                              Approve
                            </button>
                            <button
                              type="button"
                              className="btn"
                              onClick={() => void handleInlineApproval(aid, "rejected")}
                            >
                              Reject
                            </button>
                          </span>
                        )
                      )}
                    </div>
                  )}
                </article>
              ))}
            </div>

            <form className="panel row" onSubmit={handleSend}>
              <select
                aria-label="Agent mode"
                className="select"
                value={mode}
                onChange={(e) => setMode(e.target.value as ChatMode)}
              >
                <option value="auto">Auto Route</option>
                <option value="onboard">Onboard</option>
                <option value="plan">Action Plan</option>
                <option value="connect">Connect Ideas</option>
                <option value="reason">Reasoning Partner</option>
                <option value="recover">Recover Context</option>
                <option value="proactive">Proactive Check</option>
              </select>
              <textarea
                aria-label="Message GhostClaw"
                className="input"
                rows={2}
                style={{ flex: 1, minWidth: "220px", resize: "vertical" }}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    void sendMessage(input);
                  }
                }}
                placeholder="Share a goal, ask for a critique, or say 'open firefox' (Enter to send, Shift+Enter for newline)..."
              />
              <button
                type="button"
                className={`btn ${recording ? "btn--primary" : ""}`}
                aria-label={recording ? "Stop voice recording" : "Start voice recording"}
                title={
                  health?.kairo_healthy
                    ? "Push to talk via Kairo"
                    : "Enable Kairo (127.0.0.1:8765) for voice input"
                }
                disabled={!health?.kairo_healthy}
                onClick={() => void toggleMic()}
              >
                {recording ? <MicOff size={16} aria-hidden="true" /> : <Mic size={16} aria-hidden="true" />}
              </button>
              <button className="btn btn--primary" type="submit" disabled={sending}>
                {sending ? "Thinking..." : "Send"}
              </button>
            </form>
          </section>
        )}

        {tab === "graph" && (
          <section aria-label="Intention Graph">
            <div className="panel row">
              <input
                aria-label="Search Intention Graph"
                className="input"
                style={{ flex: 1, minWidth: "180px" }}
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                placeholder="Search nodes..."
              />
              <select
                aria-label="Filter by epistemic status"
                className="select"
                value={epFilter}
                onChange={(e) => setEpFilter(e.target.value as EpistemicStatus | "")}
              >
                <option value="">All statuses</option>
                <option value="confirmed">Confirmed</option>
                <option value="observed">Observed</option>
                <option value="agent_reported">Agent Reported</option>
                <option value="hypothesis">Hypothesis</option>
                <option value="unknown">Unknown</option>
              </select>
              <button type="button" className="btn" onClick={() => void refreshGraph()}>
                Search
              </button>
              <button type="button" className="btn" onClick={() => void handleSimulate()}>
                Simulate Observation
              </button>
              <button type="button" className="btn" onClick={() => void handleConnectIdeas()}>
                Connect Ideas
              </button>
            </div>

            {nodes.length === 0 ? (
              <div className="panel muted">No Intention Graph nodes for this filter yet.</div>
            ) : (
              nodes.map((n) => (
                <article key={n.id} className="panel">
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <strong>
                      [{n.node_type}] {n.title}
                    </strong>
                    <EpistemicBadge status={n.epistemic_status} />
                  </div>
                  {n.content && <p>{n.content}</p>}
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <span className="muted">
                      Source: {n.provenance.source_type}:{n.provenance.source_id}
                    </span>
                    {n.epistemic_status !== "confirmed" && (
                      <button
                        type="button"
                        className="btn btn--primary"
                        onClick={() => void handleConfirmNode(n.id)}
                      >
                        <CheckSquare size={14} aria-hidden="true" /> Confirm
                      </button>
                    )}
                  </div>
                </article>
              ))
            )}
          </section>
        )}

        {tab === "recovery" && (
          <section aria-label="Context Recovery">
            <div className="panel">
              <h2>Session Recovery Summary</h2>
              <p style={{ whiteSpace: "pre-wrap" }}>
                {recovery?.summary || "No session data yet."}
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
          </section>
        )}

        {tab === "approvals" && (
          <section aria-label="Approvals and Permissions">
            <h2>Approval Queue</h2>
            {approvals.length === 0 ? (
              <div className="panel muted">No pending or historical approvals.</div>
            ) : (
              approvals.map((a) => (
                <article key={a.id} className="panel">
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <strong>{a.summary}</strong>
                    <span className="muted">{a.status}</span>
                  </div>
                  <div className="muted" style={{ margin: "0.35rem 0" }}>
                    Proposed by {a.proposed_by} ({a.action_tier})
                  </div>
                  {a.status === "pending" && (
                    <div className="row">
                      <button
                        type="button"
                        className="btn btn--primary"
                        onClick={() => void handleResolveApproval(a.id, "approved")}
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        className="btn"
                        onClick={() => void handleResolveApproval(a.id, "rejected")}
                      >
                        Reject
                      </button>
                    </div>
                  )}
                </article>
              ))
            )}

            <h2>Observation Permissions</h2>
            <form className="panel row" onSubmit={handleGrantPermission}>
              <select
                aria-label="Permission scope type"
                className="select"
                value={newScopeType}
                onChange={(e) => setNewScopeType(e.target.value)}
              >
                <option value="watch_dir">watch_dir</option>
                <option value="browser_profile">browser_profile</option>
                <option value="app_workspace">app_workspace</option>
              </select>
              <input
                aria-label="Allowed path"
                className="input"
                style={{ flex: 1, minWidth: "220px" }}
                value={newScopeValue}
                onChange={(e) => setNewScopeValue(e.target.value)}
                placeholder="/home/user/projects/..."
              />
              <button type="submit" className="btn btn--primary">
                Grant Scope
              </button>
            </form>

            {permissions.map((p) => (
              <div key={p.id} className="panel row" style={{ justifyContent: "space-between" }}>
                <span>
                  <strong>{p.scope_type}:</strong> {p.scope_value}{" "}
                  <span className="muted">({p.granted ? "granted" : "revoked"})</span>
                </span>
                {p.granted && (
                  <button
                    type="button"
                    className="btn"
                    onClick={() =>
                      void api
                        .revokePermission(p.scope_type, p.scope_value)
                        .then(refreshApprovals)
                    }
                  >
                    Revoke
                  </button>
                )}
              </div>
            ))}
          </section>
        )}
      </main>
    </div>
  );
}
