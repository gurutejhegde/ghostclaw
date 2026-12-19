import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowUp,
  AudioLines,
  Brain,
  Cat,
  Check,
  ChevronDown,
  Compass,
  Copy,
  History,
  MessageSquare,
  Mic,
  MicOff,
  Moon,
  MoreHorizontal,
  PanelLeft,
  PauseCircle,
  Pencil,
  Pin,
  PinOff,
  PlayCircle,
  Plus,
  RotateCcw,
  Shield,
  Square,
  Sun,
  Trash2,
  VenetianMask,
  Volume2,
} from "lucide-react";

import { api } from "./api";
import {
  Pcm24kPlayer,
  type PcmCaptureHandle,
  encodeWav16k,
  startPcm16Capture,
} from "./audio/pcmAudio";
import { CommandPalette, type PaletteAction } from "./components/CommandPalette";
import { EpistemicBadge } from "./components/EpistemicBadge";
import { playMeowChime } from "./components/GhostCat";
import { IntentionGraphView } from "./components/IntentionGraphView";
import { MarkdownText } from "./components/MarkdownText";
import { NotesDiscoveryView } from "./components/NotesDiscoveryView";
import { RecoveryPpiView } from "./components/RecoveryPpiView";
import type {
  ActivityFeed,
  ApprovalItem,
  ChatMode,
  ConversationSummary,
  EpistemicStatus,
  GraphEdge,
  GraphNode,
  HealthStatus,
  LocalMatch,
  NoteSummary,
  OrchestratorResponse,
  PermissionGrant,
  RecoveryResponse,
  WeeklyReviewReport,
} from "./types";

type Tab = "chat" | "graph" | "recovery" | "notes" | "approvals";
type Theme = "dark" | "light";

interface ChatEntry {
  role: "user" | "assistant";
  text: string;
  meta?: OrchestratorResponse;
}

const MODE_OPTIONS: { value: ChatMode; label: string }[] = [
  { value: "auto", label: "Auto" },
  { value: "onboard", label: "Onboard" },
  { value: "reason", label: "Reason" },
  { value: "plan", label: "Plan" },
  { value: "connect", label: "Connect" },
  { value: "recover", label: "Recover" },
  { value: "proactive", label: "Proactive" },
  { value: "chat", label: "Chat" },
];

const SLASH_HINTS: { cmd: string; mode?: ChatMode; desc: string; prefix?: string }[] = [
  { cmd: "/onboard", mode: "onboard", desc: "Record a confirmed project or goal" },
  { cmd: "/plan", mode: "plan", desc: "Turn scattered thoughts into action steps" },
  { cmd: "/connect", mode: "connect", desc: "Link related ideas across projects" },
  { cmd: "/reason", mode: "reason", desc: "Critique an approach or assumption" },
  { cmd: "/recover", mode: "recover", desc: "Summarize latest work session" },
  { cmd: "/review", mode: "ppi", desc: "Weekly PPI behavioural review" },
  { cmd: "/open", prefix: "open ", desc: "Queue an app or URL launch" },
  { cmd: "/media", prefix: "pause music", desc: "Queue media or volume control" },
];

export function App() {
  const [tab, setTab] = useState<Tab>("chat");
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [theme, setTheme] = useState<Theme>(() => {
    const saved = localStorage.getItem("ghostclaw_theme");
    return saved === "light" ? "light" : "dark";
  });
  const [projectId, setProjectId] = useState("proj_gc");
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [paletteOpen, setPaletteOpen] = useState(false);

  // GhostCat wake chime state
  const [catMuted] = useState(false);

  // Chat state
  const [mode, setMode] = useState<ChatMode>("auto");
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<ChatEntry[]>([]);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [ephemeral, setEphemeral] = useState(false);
  const [sending, setSending] = useState(false);
  const [recording, setRecording] = useState(false);
  const [liveVoice, setLiveVoice] = useState(false);
  const [livePartial, setLivePartial] = useState("");
  const [micRms, setMicRms] = useState(0);
  const [autoSpeak, setAutoSpeak] = useState(false);
  const [speakingIdx, setSpeakingIdx] = useState<number | null>(null);
  const [copiedIdx, setCopiedIdx] = useState<number | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);
  const [voices, setVoices] = useState<{ id: string; label: string }[]>([
    { id: "hinglish_warm_female", label: "Aanya" },
  ]);
  const [selectedVoice, setSelectedVoice] = useState("hinglish_warm_female");
  const [resolvedInline, setResolvedInline] = useState<Record<string, "approved" | "rejected">>({});
  const [activityFeed, setActivityFeed] = useState<ActivityFeed>({ turns: [], audit: [] });
  const captureRef = useRef<PcmCaptureHandle | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const playerRef = useRef<Pcm24kPlayer | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const scrollInstantRef = useRef(false);
  const [modeMenuOpen, setModeMenuOpen] = useState(false);
  const [voiceMenuOpen, setVoiceMenuOpen] = useState(false);
  const [pinnedIds, setPinnedIds] = useState<string[]>(() => {
    try {
      const raw = localStorage.getItem("ghostclaw_pinned_convs");
      return raw ? (JSON.parse(raw) as string[]) : [];
    } catch {
      return [];
    }
  });
  const [openMenuConv, setOpenMenuConv] = useState<{ id: string; x: number; y: number } | null>(null);
  const [renamingConvId, setRenamingConvId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState("");
  const [deleteConfirmConv, setDeleteConfirmConv] = useState<ConversationSummary | null>(null);

  // Graph, Recovery, Notes, Approvals state
  const [nodes, setNodes] = useState<GraphNode[]>([]);
  const [edges, setEdges] = useState<GraphEdge[]>([]);
  const [searchQ, setSearchQ] = useState("");
  const [epFilter, setEpFilter] = useState<EpistemicStatus | "">("");
  const [loadingGraph, setLoadingGraph] = useState(false);
  const [recovery, setRecovery] = useState<RecoveryResponse | null>(null);
  const [ppiReview, setPpiReview] = useState<WeeklyReviewReport | null>(null);
  const [notes, setNotes] = useState<NoteSummary[]>([]);
  const [selectedNote, setSelectedNote] = useState<{ name: string; content: string } | null>(null);
  const [matches, setMatches] = useState<LocalMatch[]>([]);
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [permissions, setPermissions] = useState<PermissionGrant[]>([]);
  const [newScopeType, setNewScopeType] = useState("watch_dir");
  const [newScopeValue, setNewScopeValue] = useState("");

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("ghostclaw_theme", theme);
  }, [theme]);

  useEffect(() => {
    document.documentElement.dataset.incognito = ephemeral ? "true" : "false";
  }, [ephemeral]);

  useEffect(() => {
    localStorage.setItem("ghostclaw_pinned_convs", JSON.stringify(pinnedIds));
  }, [pinnedIds]);

  const sortedConversations = useMemo(() => {
    const pinnedSet = new Set(pinnedIds);
    return [
      ...conversations.filter((c) => pinnedSet.has(c.id)),
      ...conversations.filter((c) => !pinnedSet.has(c.id)),
    ];
  }, [conversations, pinnedIds]);

  useEffect(() => {
    if (!openMenuConv) return;
    const close = () => setOpenMenuConv(null);
    window.addEventListener("click", close);
    return () => window.removeEventListener("click", close);
  }, [openMenuConv]);

  useEffect(() => {
    if (!deleteConfirmConv) return;
    function onEsc(e: KeyboardEvent) {
      if (e.key === "Escape") setDeleteConfirmConv(null);
    }
    window.addEventListener("keydown", onEsc);
    return () => window.removeEventListener("keydown", onEsc);
  }, [deleteConfirmConv]);

  async function commitRename(convId: string) {
    const trimmed = renameDraft.trim();
    setRenamingConvId(null);
    if (!trimmed) return;
    try {
      await api.renameConversation(convId, trimmed);
      setConversations((prev) => prev.map((c) => (c.id === convId ? { ...c, title: trimmed } : c)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to rename conversation");
    }
  }

  function togglePin(convId: string) {
    setPinnedIds((prev) =>
      prev.includes(convId) ? prev.filter((id) => id !== convId) : [convId, ...prev]
    );
  }

  const pendingApprovals = useMemo(
    () => approvals.filter((a) => a.status === "pending").length,
    [approvals]
  );

  function wakeCat(focusComposer = false) {
    if (!catMuted) playMeowChime();
    if (focusComposer) {
      setTab("chat");
      setTimeout(() => composerRef.current?.focus(), 40);
    }
  }

  function pulseWriting() {
    // Kept as a no-op hook for graph/approval writes
  }

  async function refreshHealthAndCounts() {
    try {
      const [h, appr, act] = await Promise.all([
        api.health(),
        api.listApprovals(),
        api.activity(),
      ]);
      setHealth(h);
      setApprovals(appr);
      setActivityFeed(act);
      if (h.kairo_healthy) {
        const vList = await api.voiceVoices();
        const parsed = vList
          .map((v) => {
            const raw = String(v.name || v.id || v.label || "");
            const short = raw.split("(")[0].trim() || raw;
            return { id: String(v.id || v.name || ""), label: short };
          })
          .filter((x) => Boolean(x.id));
        if (parsed.length > 0) {
          setVoices(parsed);
          if (!parsed.some((x) => x.id === selectedVoice)) setSelectedVoice(parsed[0].id);
        }
      }
    } catch {
      setHealth(null);
    }
  }

  async function refreshGraph() {
    setLoadingGraph(true);
    try {
      const [n, e] = await Promise.all([
        api.listNodes(projectId || undefined, epFilter, searchQ || undefined),
        api.listEdges(projectId || undefined),
      ]);
      setNodes(n);
      setEdges(e);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Intention Graph");
    } finally {
      setLoadingGraph(false);
    }
  }

  async function refreshRecoveryAndPpi() {
    try {
      const [rec, rev] = await Promise.all([
        api.recover(projectId || undefined),
        api.ppiReview(7, projectId || undefined),
      ]);
      setRecovery(rec);
      setPpiReview(rev);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load recovery & PPI");
    }
  }

  async function refreshNotes() {
    try {
      setNotes(await api.listNotes());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load notes");
    }
  }

  async function refreshApprovals() {
    try {
      const [appr, perms, act] = await Promise.all([
        api.listApprovals(),
        api.listPermissions(),
        api.activity(),
      ]);
      setApprovals(appr);
      setPermissions(perms);
      setActivityFeed(act);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load approvals");
    }
  }

  async function loadConversationMessages(convId: string) {
    setError(null);
    try {
      const rows = await api.getMessages(convId);
      scrollInstantRef.current = true;
      setMessages(
        rows.map((r) => ({
          role: r.role,
          text: r.content,
          meta: r.role === "assistant" && r.meta?.reply ? (r.meta as OrchestratorResponse) : undefined,
        }))
      );
      setEphemeral(false);
      setActiveConvId(convId);
      setTab("chat");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load conversation");
    }
  }

  async function refreshConversations(autoSelect = false) {
    try {
      const list = await api.listConversations(projectId || undefined);
      setConversations(list);
      if (autoSelect && !ephemeral) {
        if (list.length > 0) {
          await loadConversationMessages(list[0].id);
        } else {
          setActiveConvId(null);
          setMessages([]);
        }
      }
    } catch {
      // backend may be offline
    }
  }

  useEffect(() => {
    void refreshHealthAndCounts();
  }, []);

  useEffect(() => {
    if (!ephemeral) {
      void refreshConversations(false);
    }
  }, [projectId]);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      } else if (e.altKey && e.key.toLowerCase() === "g") {
        e.preventDefault();
        wakeCat(true);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [catMuted]);

  useEffect(() => {
    if (tab !== "chat" || messages.length === 0) return;
    const behavior: ScrollBehavior = scrollInstantRef.current ? "instant" : "smooth";
    scrollInstantRef.current = false;
    requestAnimationFrame(() => {
      messagesEndRef.current?.scrollIntoView({ behavior });
    });
  }, [messages, tab]);

  useEffect(() => {
    if (!modeMenuOpen && !voiceMenuOpen) return;
    function closeMenus() {
      setModeMenuOpen(false);
      setVoiceMenuOpen(false);
    }
    window.addEventListener("click", closeMenus);
    return () => window.removeEventListener("click", closeMenus);
  }, [modeMenuOpen, voiceMenuOpen]);

  useEffect(() => {
    const el = composerRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [input, messages.length]);

  useEffect(() => {
    setError(null);
    if (tab === "chat") void refreshHealthAndCounts();
    if (tab === "graph") void refreshGraph();
    if (tab === "recovery") void refreshRecoveryAndPpi();
    if (tab === "notes") void refreshNotes();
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
      const res = await api.chat(trimmed, projectId, mode, activeConvId, ephemeral);
      if (!ephemeral && res.conversation_id) {
        setActiveConvId(res.conversation_id);
        void refreshConversations(false);
      }
      setMessages((prev) => [...prev, { role: "assistant", text: res.reply, meta: res }]);
      if (res.created_node_ids.length > 0) pulseWriting();
      if (autoSpeak && health?.kairo_healthy && res.reply) {
        void handleSpeak(res.reply, messages.length + 1);
      }
      await refreshHealthAndCounts();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chat request failed");
    } finally {
      setSending(false);
    }
  }

  async function toggleMic() {
    if (recording && captureRef.current) {
      const chunks = captureRef.current.stop();
      captureRef.current = null;
      setRecording(false);
      const wavBlob = encodeWav16k(chunks);
      try {
        const { text } = await api.voiceTranscribe(wavBlob);
        if (text.trim()) await sendMessage(text);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Voice transcription failed");
      }
      return;
    }
    try {
      captureRef.current = await startPcm16Capture(undefined, setMicRms);
      setRecording(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Microphone access unavailable");
    }
  }

  async function toggleLiveVoice() {
    if (liveVoice) {
      captureRef.current?.stop();
      captureRef.current = null;
      wsRef.current?.close();
      wsRef.current = null;
      playerRef.current?.stop();
      playerRef.current = null;
      setLiveVoice(false);
      setLivePartial("");
      return;
    }

    setError(null);
    const player = new Pcm24kPlayer();
    playerRef.current = player;
    const ws = new WebSocket(api.voiceWsUrl(projectId || undefined, selectedVoice));
    ws.binaryType = "arraybuffer";
    wsRef.current = ws;

    ws.onmessage = (ev) => {
      if (ev.data instanceof ArrayBuffer) {
        player.enqueue(ev.data);
        return;
      }
      try {
        const msg = JSON.parse(String(ev.data)) as {
          type: string;
          data?: Record<string, unknown>;
          detail?: string;
        };
        if (msg.type === "error") {
          setError(msg.detail || "Live voice error");
        } else if (msg.type === "vad.speech_start") {
          player.stop();
        } else if (msg.type === "stt.partial") {
          setLivePartial(String(msg.data?.text ?? ""));
        } else if (msg.type === "stt.final") {
          const spoken = String(msg.data?.text ?? "").trim();
          setLivePartial("");
          if (spoken) {
            setMessages((prev) => [...prev, { role: "user", text: spoken }]);
            setSending(true);
          }
        } else if (msg.type === "ghostclaw.reply" && msg.data) {
          const meta = msg.data as unknown as OrchestratorResponse;
          setSending(false);
          setMessages((prev) => [...prev, { role: "assistant", text: meta.reply, meta }]);
          void refreshHealthAndCounts();
        }
      } catch {
        // ignore non-JSON frames
      }
    };

    ws.onopen = async () => {
      try {
        captureRef.current = await startPcm16Capture(
          (pcm16) => {
            if (ws.readyState === WebSocket.OPEN) ws.send(pcm16.buffer);
          },
          setMicRms
        );
        setLiveVoice(true);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Microphone access unavailable");
        ws.close();
      }
    };

    ws.onclose = () => {
      captureRef.current?.stop();
      captureRef.current = null;
      setLiveVoice(false);
      setSending(false);
    };
  }

  function stopSpeaking() {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
      audioRef.current = null;
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
    }
    setSpeakingIdx(null);
  }

  async function handleSpeak(text: string, idx: number) {
    if (speakingIdx === idx) {
      stopSpeaking();
      return;
    }
    stopSpeaking();
    setSpeakingIdx(idx);
    try {
      const wavBlob = await api.voiceSynthesize(text, selectedVoice);
      const url = URL.createObjectURL(wavBlob);
      const audio = new Audio(url);
      audioRef.current = audio;
      audioUrlRef.current = url;
      audio.onended = () => stopSpeaking();
      audio.onerror = () => stopSpeaking();
      await audio.play();
    } catch (err) {
      stopSpeaking();
      setError(err instanceof Error ? err.message : "Voice synthesis unavailable");
    }
  }

  async function handleCopy(text: string, idx: number) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedIdx(idx);
      setTimeout(() => {
        setCopiedIdx((prev) => (prev === idx ? null : prev));
      }, 1500);
    } catch {
      setError("Clipboard permission denied");
    }
  }

  async function handleRetry(assistantIdx: number) {
    if (sending) return;
    let userPrompt = "";
    for (let i = assistantIdx - 1; i >= 0; i--) {
      if (messages[i].role === "user") {
        userPrompt = messages[i].text;
        break;
      }
    }
    if (!userPrompt) return;
    setError(null);
    setSending(true);
    setMessages((prev) => prev.slice(0, assistantIdx));
    try {
      const res = await api.chat(userPrompt, projectId, mode, activeConvId, ephemeral);
      if (!ephemeral && res.conversation_id) {
        setActiveConvId(res.conversation_id);
        void refreshConversations(false);
      }
      setMessages((prev) => [...prev, { role: "assistant", text: res.reply, meta: res }]);
      if (res.created_node_ids.length > 0) pulseWriting();
      await refreshHealthAndCounts();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Retry failed");
    } finally {
      setSending(false);
    }
  }

  async function handleInlineApproval(id: string, decision: "approved" | "rejected") {
    setError(null);
    try {
      await api.resolveApproval(id, decision);
      setResolvedInline((prev) => ({ ...prev, [id]: decision }));
      pulseWriting();
      await refreshHealthAndCounts();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resolve approval");
    }
  }

  async function handleTogglePause() {
    setError(null);
    try {
      if (health?.automation_paused) {
        await api.resumeAutomation();
      } else {
        await api.pauseAutomation();
      }
      await refreshHealthAndCounts();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to toggle automation");
    }
  }

  const paletteActions: PaletteAction[] = [
    { id: "wake", label: "Wake GhostCat & Focus Chat", hint: "Alt+G", run: () => wakeCat(true) },
    {
      id: "theme",
      label: theme === "dark" ? "Switch to Light Mode" : "Switch to Dark Mode",
      hint: "Theme",
      run: () => setTheme((t) => (t === "dark" ? "light" : "dark")),
    },
    { id: "tab-chat", label: "Go to Chat", hint: "View", run: () => setTab("chat") },
    { id: "tab-graph", label: "Go to Intention Graph", hint: "View", run: () => setTab("graph") },
    { id: "tab-recovery", label: "Go to Recovery & PPI", hint: "View", run: () => setTab("recovery") },
    { id: "tab-notes", label: "Go to Notes & Discovery", hint: "View", run: () => setTab("notes") },
    { id: "tab-approvals", label: "Go to Approvals", hint: "View", run: () => setTab("approvals") },
    {
      id: "toggle-pause",
      label: health?.automation_paused ? "Resume Automation" : "Pause Automation",
      hint: "Safety",
      run: handleTogglePause,
    },
  ];

  const slashMatches = input.startsWith("/")
    ? SLASH_HINTS.filter((s) => s.cmd.startsWith(input.split(" ")[0].toLowerCase()))
    : [];

  const activeModeLabel = MODE_OPTIONS.find((m) => m.value === mode)?.label ?? "Auto";
  const activeVoiceLabel = voices.find((v) => v.id === selectedVoice)?.label ?? "Voice";

  const composerElement = (
    <div className="composer-wrap">
      {slashMatches.length > 0 && (
        <div
          style={{
            marginBottom: "0.4rem",
            padding: "0.25rem",
            borderRadius: "12px",
            border: "1px solid var(--border)",
            background: "var(--surface)",
          }}
        >
          {slashMatches.slice(0, 5).map((s) => (
            <button
              key={s.cmd}
              type="button"
              className="nav-item"
              onClick={() => {
                if (s.mode) setMode(s.mode);
                setInput(s.prefix ?? "");
                composerRef.current?.focus();
              }}
            >
              <span className="nav-item-label">
                <strong>{s.cmd}</strong>
                <span className="muted">{s.desc}</span>
              </span>
            </button>
          ))}
        </div>
      )}

      <form
        className={`composer-box ${messages.length > 0 ? "composer-box--compact" : ""}`}
        onSubmit={(e) => {
          e.preventDefault();
          void sendMessage(input);
        }}
      >
        <textarea
          ref={composerRef}
          className="composer-input"
          rows={1}
          placeholder={
            ephemeral
              ? "Incognito chat (not saved)..."
              : "How can I help you today? Type / for skills..."
          }
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void sendMessage(input);
            }
          }}
        />
        <div className="composer-bar">
          <div className="composer-left">
            <button
              type="button"
              className="icon-btn icon-btn--ghost"
              aria-label="Insert slash skill"
              title="Insert / skill command"
              onClick={() => {
                setInput((prev) => (prev.startsWith("/") ? prev : `/${prev}`));
                composerRef.current?.focus();
              }}
            >
              <Plus size={16} aria-hidden="true" />
            </button>
            <div className="compact-menu-wrap" onClick={(e) => e.stopPropagation()}>
              <button
                type="button"
                className="compact-trigger"
                aria-label="Routing mode"
                aria-expanded={modeMenuOpen}
                onClick={() => {
                  setVoiceMenuOpen(false);
                  setModeMenuOpen((v) => !v);
                }}
              >
                <span>{activeModeLabel}</span>
                <ChevronDown size={13} aria-hidden="true" />
              </button>
              {modeMenuOpen && (
                <div className="compact-popover" role="listbox" aria-label="Routing mode">
                  {MODE_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      className={`compact-option ${mode === opt.value ? "is-selected" : ""}`}
                      onClick={() => {
                        setMode(opt.value);
                        setModeMenuOpen(false);
                      }}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="composer-right">
            {health?.kairo_healthy && (
              <div className="compact-menu-wrap" onClick={(e) => e.stopPropagation()}>
                <button
                  type="button"
                  className="compact-trigger"
                  aria-label="Voice"
                  aria-expanded={voiceMenuOpen}
                  onClick={() => {
                    setModeMenuOpen(false);
                    setVoiceMenuOpen((v) => !v);
                  }}
                >
                  <span>{activeVoiceLabel}</span>
                  <ChevronDown size={13} aria-hidden="true" />
                </button>
                {voiceMenuOpen && (
                  <div className="compact-popover compact-popover--right" role="listbox" aria-label="Voice">
                    {voices.map((v) => (
                      <button
                        key={v.id}
                        type="button"
                        className={`compact-option ${selectedVoice === v.id ? "is-selected" : ""}`}
                        onClick={() => {
                          setSelectedVoice(v.id);
                          setVoiceMenuOpen(false);
                        }}
                      >
                        {v.label}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
            <button
              type="button"
              className={`icon-btn icon-btn--ghost ${autoSpeak ? "icon-btn--active" : ""}`}
              aria-pressed={autoSpeak}
              aria-label="Auto-speak replies"
              title="Auto-speak replies"
              disabled={!health?.kairo_healthy}
              onClick={() => setAutoSpeak((v) => !v)}
            >
              <Volume2 size={16} aria-hidden="true" />
            </button>
            <button
              type="button"
              className={`icon-btn icon-btn--ghost ${recording ? "icon-btn--active" : ""}`}
              aria-label={recording ? "Stop recording" : "Voice input"}
              title={recording ? "Stop recording" : "Voice input"}
              onClick={() => void toggleMic()}
            >
              {recording ? <MicOff size={16} aria-hidden="true" /> : <Mic size={16} aria-hidden="true" />}
            </button>
            <button
              type="button"
              className={`icon-btn icon-btn--ghost ${liveVoice ? "icon-btn--active" : ""}`}
              aria-label={liveVoice ? "Stop live voice" : "Live voice stream"}
              title={
                liveVoice
                  ? livePartial || `Listening (${Math.round(micRms * 100)}%)`
                  : "Live voice stream"
              }
              onClick={() => void toggleLiveVoice()}
            >
              <AudioLines size={16} aria-hidden="true" />
            </button>
            <button
              type="submit"
              className="send-btn"
              aria-label="Send message"
              disabled={sending || !input.trim()}
            >
              <ArrowUp size={16} aria-hidden="true" />
            </button>
          </div>
        </div>
      </form>
    </div>
  );

  return (
    <div className={`app-shell ${sidebarOpen ? "" : "is-collapsed"}`}>
      <aside className="sidebar" aria-label="Sidebar">
        <div className="sidebar-top">
          <div className="sidebar-brand">
            <Cat size={22} strokeWidth={2} className="cat-logo" aria-hidden="true" />
            <span>GhostClaw</span>
          </div>
          <button
            type="button"
            className="icon-btn icon-btn--ghost"
            aria-label="Hide sidebar"
            title="Hide sidebar"
            onClick={() => setSidebarOpen(false)}
          >
            <PanelLeft size={16} aria-hidden="true" />
          </button>
        </div>

        <div className="sidebar-actions">
          <button
            type="button"
            className="new-chat-btn"
            onClick={() => {
              setEphemeral(false);
              setActiveConvId(null);
              setMessages([]);
              setTab("chat");
              setTimeout(() => composerRef.current?.focus(), 40);
            }}
          >
            <Plus size={15} aria-hidden="true" />
            <span>New chat</span>
          </button>
        </div>

        <nav className="nav-list" aria-label="Views">
          <button
            type="button"
            className={`nav-item ${tab === "chat" ? "is-active" : ""}`}
            onClick={() => setTab("chat")}
          >
            <span className="nav-item-label">
              <MessageSquare size={15} aria-hidden="true" />
              Chat
            </span>
          </button>
          <button
            type="button"
            className={`nav-item ${tab === "graph" ? "is-active" : ""}`}
            onClick={() => setTab("graph")}
          >
            <span className="nav-item-label">
              <Brain size={15} aria-hidden="true" />
              Intention Graph
            </span>
          </button>
          <button
            type="button"
            className={`nav-item ${tab === "recovery" ? "is-active" : ""}`}
            onClick={() => setTab("recovery")}
          >
            <span className="nav-item-label">
              <History size={15} aria-hidden="true" />
              Recovery &amp; PPI
            </span>
          </button>
          <button
            type="button"
            className={`nav-item ${tab === "notes" ? "is-active" : ""}`}
            onClick={() => setTab("notes")}
          >
            <span className="nav-item-label">
              <Compass size={15} aria-hidden="true" />
              Notes &amp; Discovery
            </span>
          </button>
          <button
            type="button"
            className={`nav-item ${tab === "approvals" ? "is-active" : ""}`}
            onClick={() => setTab("approvals")}
          >
            <span className="nav-item-label">
              <Shield size={15} aria-hidden="true" />
              Approvals
            </span>
            {pendingApprovals > 0 && <span className="nav-badge">{pendingApprovals}</span>}
          </button>
        </nav>

        <div className="sidebar-section-label">
          <span>Chats</span>
        </div>
        <div className="conv-list" aria-label="Saved conversations">
          {sortedConversations.length === 0 ? (
            <div className="muted" style={{ padding: "0.35rem 0.65rem", fontSize: "0.8rem" }}>
              No saved chats yet
            </div>
          ) : (
            sortedConversations.map((c) => {
              const isPinned = pinnedIds.includes(c.id);
              const isMenuOpen = openMenuConv?.id === c.id;
              return (
                <div
                  key={c.id}
                  className={`conv-row ${activeConvId === c.id && !ephemeral ? "is-active" : ""} ${
                    isMenuOpen ? "is-menu-open" : ""
                  }`}
                >
                  {renamingConvId === c.id ? (
                    <input
                      aria-label="Rename conversation"
                      className="conv-rename-input"
                      autoFocus
                      value={renameDraft}
                      onChange={(e) => setRenameDraft(e.target.value)}
                      onBlur={() => void commitRename(c.id)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") void commitRename(c.id);
                        if (e.key === "Escape") setRenamingConvId(null);
                      }}
                    />
                  ) : (
                    <>
                      <button
                        type="button"
                        className="conv-btn"
                        onClick={() => void loadConversationMessages(c.id)}
                        title={c.title}
                      >
                        {isPinned && <Pin size={12} className="muted" style={{ flexShrink: 0 }} aria-hidden="true" />}
                        <span className="conv-btn-title">{c.title}</span>
                      </button>
                      <button
                        type="button"
                        className="conv-more"
                        aria-label={`Actions for ${c.title}`}
                        aria-expanded={isMenuOpen}
                        onClick={(e) => {
                          e.stopPropagation();
                          if (isMenuOpen) {
                            setOpenMenuConv(null);
                            return;
                          }
                          const rect = e.currentTarget.getBoundingClientRect();
                          setOpenMenuConv({
                            id: c.id,
                            x: Math.min(rect.left, window.innerWidth - 170),
                            y: Math.min(rect.bottom + 4, window.innerHeight - 130),
                          });
                        }}
                      >
                        <MoreHorizontal size={14} aria-hidden="true" />
                      </button>
                    </>
                  )}
                </div>
              );
            })
          )}
        </div>

        <div className="sidebar-footer">
          <div className="sidebar-footer-row">
            <input
              aria-label="Project scope"
              className="input input--compact"
              style={{ flex: 1, minWidth: 0 }}
              value={projectId}
              onChange={(e) => setProjectId(e.target.value)}
            />
            <button
              type="button"
              className="icon-btn"
              aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
              title={theme === "dark" ? "Light mode" : "Dark mode"}
              onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
            >
              {theme === "dark" ? <Sun size={14} aria-hidden="true" /> : <Moon size={14} aria-hidden="true" />}
            </button>
          </div>
          <div className="sidebar-footer-row muted" style={{ fontSize: "0.75rem" }}>
            <span>
              {health ? `${health.llm_provider} (${health.llm_healthy ? "ok" : "offline"})` : "offline"}
            </span>
            <span>{health?.kairo_healthy ? "Kairo ready" : "Kairo off"}</span>
          </div>
        </div>
      </aside>

      <div className="workspace">
        <header className="topbar">
          <div className="topbar-left">
            {!sidebarOpen && (
              <button
                type="button"
                className="icon-btn icon-btn--ghost"
                aria-label="Show sidebar"
                title="Show sidebar"
                onClick={() => setSidebarOpen(true)}
              >
                <PanelLeft size={16} aria-hidden="true" />
              </button>
            )}
            {health?.automation_paused && (
              <span className="badge badge--unknown">Paused</span>
            )}
          </div>

          <div className="topbar-right">
            <button
              type="button"
              className={`icon-btn icon-btn--ghost ${ephemeral ? "icon-btn--active" : ""}`}
              aria-pressed={ephemeral}
              aria-label="Incognito"
              title={ephemeral ? "Exit Incognito" : "Incognito"}
              onClick={() => {
                const next = !ephemeral;
                setEphemeral(next);
                setTab("chat");
                if (next) {
                  setActiveConvId(null);
                  setMessages([]);
                }
              }}
            >
              <VenetianMask size={16} aria-hidden="true" />
            </button>
          </div>
        </header>

        {error && (
          <div className="error-banner" role="alert">
            <span>{error}</span>
            <button type="button" className="icon-btn icon-btn--ghost" onClick={() => setError(null)}>
              ×
            </button>
          </div>
        )}

        {tab === "chat" && (
          <main className={`chat-stage ${messages.length === 0 ? "chat-stage--empty" : ""}`}>
            {messages.length === 0 ? (
              <>
                <div className="welcome-hero">
                  <Cat size={34} strokeWidth={2} className="cat-logo" aria-hidden="true" />
                  <div>
                    <h1 className="welcome-title">
                      {ephemeral ? "Incognito mode" : "Welcome back"}
                    </h1>
                    {ephemeral && (
                      <p className="welcome-sub">Not saved to your chat history</p>
                    )}
                  </div>
                </div>
                {composerElement}
              </>
            ) : (
              <>
                <div className="chat-scroll">
                  <div className="chat-thread">
                    {messages.map((m, idx) =>
                      m.role === "user" ? (
                        <div key={idx} className="msg-user">
                          {m.text}
                        </div>
                      ) : (
                        <article key={idx} className="msg-assistant">
                          <div className="msg-assistant__head">
                            <span className="msg-assistant__who">
                              <Cat size={16} strokeWidth={2} className="cat-logo" aria-hidden="true" />
                              <span>GhostClaw</span>
                              {m.meta && <EpistemicBadge status={m.meta.epistemic_status} />}
                            </span>
                          </div>
                          <MarkdownText text={m.text} />
                          <div className="msg-assistant__footer">
                            <button
                              type="button"
                              className="msg-action-btn"
                              aria-label={copiedIdx === idx ? "Copied" : "Copy response"}
                              title={copiedIdx === idx ? "Copied" : "Copy"}
                              onClick={() => void handleCopy(m.text, idx)}
                            >
                              {copiedIdx === idx ? (
                                <Check size={14} aria-hidden="true" />
                              ) : (
                                <Copy size={14} aria-hidden="true" />
                              )}
                            </button>
                            <button
                              type="button"
                              className="msg-action-btn"
                              aria-label="Retry response"
                              title="Retry"
                              disabled={sending}
                              onClick={() => void handleRetry(idx)}
                            >
                              <RotateCcw size={14} aria-hidden="true" />
                            </button>
                            {health?.kairo_healthy && (
                              <button
                                type="button"
                                className="msg-action-btn"
                                aria-label={speakingIdx === idx ? "Stop speaking" : "Speak reply"}
                                title={speakingIdx === idx ? "Stop" : "Speak"}
                                onClick={() => void handleSpeak(m.text, idx)}
                              >
                                {speakingIdx === idx ? (
                                  <Square size={13} aria-hidden="true" />
                                ) : (
                                  <Volume2 size={14} aria-hidden="true" />
                                )}
                              </button>
                            )}
                          </div>
                          {m.meta && m.meta.clarification_questions.length > 0 && (
                            <div className="msg-clarify">
                              <strong>Clarify:</strong> {m.meta.clarification_questions.join(" · ")}
                            </div>
                          )}
                          {m.meta?.approval_ids.map((aid) => (
                            <div key={aid} className="row" style={{ marginTop: "0.35rem" }}>
                              {resolvedInline[aid] ? (
                                <span className="muted">
                                  Action {resolvedInline[aid]} ({aid})
                                </span>
                              ) : (
                                <>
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
                                </>
                              )}
                            </div>
                          ))}
                        </article>
                      )
                    )}
                    <div ref={messagesEndRef} />
                  </div>
                </div>
                <div className="composer-dock">{composerElement}</div>
              </>
            )}
          </main>
        )}

        {tab !== "chat" && (
          <main className="content-view">
            <div className="content-view__inner">
              {tab === "graph" && (
              <IntentionGraphView
                nodes={nodes}
                edges={edges}
                searchQ={searchQ}
                epFilter={epFilter}
                loading={loadingGraph}
                onSearchQChange={setSearchQ}
                onEpFilterChange={setEpFilter}
                onRefresh={() => void refreshGraph()}
                onSimulate={() =>
                  void api.simulateObservation("tutorial_download", projectId).then(() => {
                    pulseWriting();
                    return refreshGraph();
                  })
                }
                onConnectIdeas={() =>
                  void api.connectIdeas(projectId || undefined).then(() => {
                    pulseWriting();
                    return refreshGraph();
                  })
                }
                onConfirmNode={(id) =>
                  void api.confirmNode(id).then(() => {
                    pulseWriting();
                    return refreshGraph();
                  })
                }
                onReadUrl={async (url) => {
                  await api.readUrl(url, projectId || undefined);
                  pulseWriting();
                  await refreshGraph();
                }}
              />
            )}

            {tab === "recovery" && (
              <RecoveryPpiView
                recovery={recovery}
                review={ppiReview}
                onLogActivity={async (cat, mins, sum) => {
                  await api.logPpiActivity(projectId || undefined, cat, mins, sum);
                  pulseWriting();
                  await refreshRecoveryAndPpi();
                }}
                onFeedback={async (key, outcome) => {
                  await api.submitPpiFeedback(key, outcome);
                  await refreshRecoveryAndPpi();
                }}
              />
            )}

            {tab === "notes" && (
              <NotesDiscoveryView
                notes={notes}
                selectedNote={selectedNote}
                matches={matches}
                onSelectNote={(filename) =>
                  void api.readNote(filename).then(setSelectedNote).catch((e) => setError(String(e)))
                }
                onDiscover={async (topic) => {
                  setMatches(await api.discover(topic));
                }}
              />
            )}

            {tab === "approvals" && (
              <section aria-label="Approvals, Audit, and Permissions">
                <div className="section-header">
                  <h2 className="section-title">Approvals, Audit &amp; Scopes</h2>
                  <button type="button" className="btn" onClick={() => void handleTogglePause()}>
                    {health?.automation_paused ? (
                      <>
                        <PlayCircle size={15} aria-hidden="true" /> Resume Automation
                      </>
                    ) : (
                      <>
                        <PauseCircle size={15} aria-hidden="true" /> Pause Automation
                      </>
                    )}
                  </button>
                </div>

                <div className="section-block">
                  <h3>Pending &amp; Recent Approvals</h3>
                  {approvals.length === 0 ? (
                    <p className="muted">No approval items.</p>
                  ) : (
                    approvals.map((a) => (
                      <div key={a.id} className="row" style={{ justifyContent: "space-between", padding: "0.45rem 0" }}>
                        <div>
                          <strong>{a.summary}</strong>
                          <div className="muted">
                            {a.proposed_by} · {a.status}
                          </div>
                        </div>
                        {a.status === "pending" && (
                          <div className="row">
                            <button
                              type="button"
                              className="btn btn--primary"
                              onClick={() => void handleInlineApproval(a.id, "approved").then(refreshApprovals)}
                            >
                              Approve
                            </button>
                            <button
                              type="button"
                              className="btn"
                              onClick={() => void handleInlineApproval(a.id, "rejected").then(refreshApprovals)}
                            >
                              Reject
                            </button>
                          </div>
                        )}
                      </div>
                    ))
                  )}
                </div>

                <div className="section-block">
                  <h3>Permission Scopes</h3>
                  <form
                    className="row"
                    style={{ marginBottom: "0.75rem" }}
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (!newScopeValue.trim()) return;
                      void api.grantPermission(newScopeType, newScopeValue.trim()).then(() => {
                        setNewScopeValue("");
                        void refreshApprovals();
                      });
                    }}
                  >
                    <select
                      className="select"
                      value={newScopeType}
                      onChange={(e) => setNewScopeType(e.target.value)}
                    >
                      <option value="watch_dir">watch_dir</option>
                      <option value="browser_profile">browser_profile</option>
                      <option value="app_workspace">app_workspace</option>
                    </select>
                    <input
                      className="input"
                      placeholder="/home/user/projects"
                      value={newScopeValue}
                      onChange={(e) => setNewScopeValue(e.target.value)}
                    />
                    <button type="submit" className="btn btn--primary">
                      Grant
                    </button>
                  </form>
                  {permissions.map((p) => (
                    <div key={p.id} className="muted" style={{ padding: "0.2rem 0" }}>
                      {p.scope_type}: <code>{p.scope_value}</code>
                    </div>
                  ))}
                </div>

                <div className="section-block">
                  <h3>Recent Execution Audit Log</h3>
                  {activityFeed.audit.length === 0 ? (
                    <p className="muted">No executions logged yet.</p>
                  ) : (
                    activityFeed.audit.map((a) => (
                      <div key={a.id} className="muted" style={{ padding: "0.2rem 0" }}>
                        <strong>{a.action_type}</strong> {a.target} — {a.detail}
                      </div>
                    ))
                  )}
                </div>
              </section>
            )}
            </div>
          </main>
        )}
      </div>

      {openMenuConv && (() => {
        const targetConv = conversations.find((c) => c.id === openMenuConv.id);
        if (!targetConv) return null;
        const isPinned = pinnedIds.includes(targetConv.id);
        return (
          <div
            className="conv-menu"
            role="menu"
            style={{ top: openMenuConv.y, left: openMenuConv.x }}
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              className="conv-menu-item"
              role="menuitem"
              onClick={() => {
                togglePin(targetConv.id);
                setOpenMenuConv(null);
              }}
            >
              {isPinned ? <PinOff size={14} aria-hidden="true" /> : <Pin size={14} aria-hidden="true" />}
              <span>{isPinned ? "Unpin" : "Pin"}</span>
            </button>
            <button
              type="button"
              className="conv-menu-item"
              role="menuitem"
              onClick={() => {
                setRenamingConvId(targetConv.id);
                setRenameDraft(targetConv.title);
                setOpenMenuConv(null);
              }}
            >
              <Pencil size={14} aria-hidden="true" />
              <span>Rename</span>
            </button>
            <div className="conv-menu-divider" />
            <button
              type="button"
              className="conv-menu-item conv-menu-item--danger"
              role="menuitem"
              onClick={() => {
                setDeleteConfirmConv(targetConv);
                setOpenMenuConv(null);
              }}
            >
              <Trash2 size={14} aria-hidden="true" />
              <span>Delete</span>
            </button>
          </div>
        );
      })()}

      {deleteConfirmConv && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Confirm delete conversation"
          onClick={() => setDeleteConfirmConv(null)}
        >
          <div className="modal-dialog" onClick={(e) => e.stopPropagation()}>
            <h3 style={{ margin: "0 0 0.4rem", fontSize: "1.02rem" }}>
              Delete &ldquo;{deleteConfirmConv.title}&rdquo;?
            </h3>
            <p className="muted" style={{ margin: "0 0 1.1rem" }}>
              This action cannot be undone.
            </p>
            <div className="row" style={{ justifyContent: "flex-end" }}>
              <button type="button" className="btn" onClick={() => setDeleteConfirmConv(null)}>
                Cancel
              </button>
              <button
                type="button"
                className="btn btn--danger"
                onClick={() => {
                  const delId = deleteConfirmConv.id;
                  setDeleteConfirmConv(null);
                  void api.deleteConversation(delId).then(() => {
                    setPinnedIds((prev) => prev.filter((id) => id !== delId));
                    if (activeConvId === delId) {
                      setActiveConvId(null);
                      setMessages([]);
                    }
                    void refreshConversations(false);
                  });
                }}
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      )}

      <CommandPalette
        open={paletteOpen}
        actions={paletteActions}
        onClose={() => setPaletteOpen(false)}
      />
    </div>
  );
}
