import type {
  ActivityFeed,
  ApprovalItem,
  ChatMode,
  ConversationSummary,
  EpistemicStatus,
  GhostyMode,
  GhostyStatus,
  GraphEdge,
  GraphNode,
  HealthStatus,
  LlmProviderName,
  LocalMatch,
  ModelsDiscoveryResponse,
  NoteSummary,
  OrchestratorResponse,
  PermissionGrant,
  RecoveryResponse,
  StoredMessage,
  WeeklyReviewReport,
} from "./types";

const API_BASE =
  import.meta.env.VITE_API_BASE ??
  (window.location.port === "5173" ? "http://127.0.0.1:8420" : "");

async function extractError(resp: Response): Promise<string> {
  const raw = await resp.text();
  try {
    const parsed = JSON.parse(raw) as { detail?: string };
    if (parsed.detail) return parsed.detail;
  } catch {
    // ignore non-JSON
  }
  return raw || `HTTP ${resp.status}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!resp.ok) {
    throw new Error(await extractError(resp));
  }
  return (await resp.json()) as T;
}

export const api = {
  health: () => request<HealthStatus>("/health"),
  listModels: () => request<ModelsDiscoveryResponse>("/models"),
  chat: (
    message: string,
    projectId: string | undefined,
    mode: ChatMode,
    conversationId?: string | null,
    ephemeral = false,
    provider?: LlmProviderName | null,
    model?: string | null
  ) =>
    request<OrchestratorResponse>("/chat", {
      method: "POST",
      body: JSON.stringify({
        message,
        project_id: projectId || null,
        mode,
        conversation_id: conversationId || null,
        ephemeral,
        provider: provider || null,
        model: model || null,
      }),
    }),
  setConversationModel: (
    conversationId: string,
    provider: LlmProviderName,
    model: string
  ) =>
    request<{ updated: boolean; provider: string; model: string }>(
      `/conversations/${encodeURIComponent(conversationId)}/model`,
      {
        method: "PATCH",
        body: JSON.stringify({ provider, model }),
      }
    ),
  listConversations: (projectId?: string) => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return request<ConversationSummary[]>(`/conversations${qs}`);
  },
  getMessages: (conversationId: string) =>
    request<StoredMessage[]>(`/conversations/${encodeURIComponent(conversationId)}/messages`),
  renameConversation: (conversationId: string, title: string) =>
    request<{ updated: boolean }>(`/conversations/${encodeURIComponent(conversationId)}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  deleteConversation: (conversationId: string) =>
    request<{ deleted: boolean }>(`/conversations/${encodeURIComponent(conversationId)}`, {
      method: "DELETE",
    }),
  listNodes: (projectId?: string, epistemic?: EpistemicStatus | "", q?: string) => {
    const params = new URLSearchParams();
    if (projectId) params.set("project_id", projectId);
    if (epistemic) params.set("epistemic_status", epistemic);
    if (q) params.set("q", q);
    const qs = params.toString();
    return request<GraphNode[]>(`/graph/nodes${qs ? `?${qs}` : ""}`);
  },
  listEdges: (projectId?: string) => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return request<GraphEdge[]>(`/graph/edges${qs}`);
  },
  confirmNode: (nodeId: string) =>
    request<GraphNode>(`/graph/nodes/${encodeURIComponent(nodeId)}/confirm`, {
      method: "POST",
    }),
  connectIdeas: (projectId?: string) => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return request<{ response_text: string }>(`/graph/connect${qs}`, {
      method: "POST",
    });
  },
  readUrl: (url: string, projectId?: string) =>
    request<{ resource_id: string; title: string; concepts: string[]; chunk_count: number }>(
      "/observations/read-url",
      {
        method: "POST",
        body: JSON.stringify({ url, project_id: projectId || null }),
      }
    ),
  simulateObservation: (scenario: string, projectId?: string) =>
    request<OrchestratorResponse[]>("/observations/simulate", {
      method: "POST",
      body: JSON.stringify({ scenario, project_id: projectId || null, ambiguous: true }),
    }),
  recover: (projectId?: string) => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return request<RecoveryResponse>(`/recovery${qs}`);
  },
  ppiReview: (days = 7, projectId?: string) => {
    const params = new URLSearchParams({ days: String(days) });
    if (projectId) params.set("project_id", projectId);
    return request<WeeklyReviewReport>(`/ppi/review?${params.toString()}`);
  },
  logPpiActivity: (
    projectId: string | undefined,
    category: string,
    durationMinutes: number,
    summary: string
  ) =>
    request<{ id: string }>("/ppi/activity", {
      method: "POST",
      body: JSON.stringify({
        project_id: projectId || null,
        category,
        duration_minutes: durationMinutes,
        summary,
        user_confirmed: true,
      }),
    }),
  submitPpiFeedback: (recommendationKey: string, outcome: "helpful" | "not_helpful") =>
    request<{ id: string }>("/ppi/feedback", {
      method: "POST",
      body: JSON.stringify({ recommendation_key: recommendationKey, outcome }),
    }),
  discover: (topic: string) =>
    request<LocalMatch[]>(`/discover?topic=${encodeURIComponent(topic)}`),
  listNotes: () => request<NoteSummary[]>("/notes"),
  readNote: (filename: string) =>
    request<{ name: string; content: string }>(`/notes/${encodeURIComponent(filename)}`),
  listApprovals: () => request<ApprovalItem[]>("/approvals"),
  resolveApproval: (id: string, decision: "approved" | "rejected") =>
    request<ApprovalItem>(`/approvals/${encodeURIComponent(id)}/resolve`, {
      method: "POST",
      body: JSON.stringify({ decision }),
    }),
  listPermissions: () => request<PermissionGrant[]>("/permissions"),
  grantPermission: (scopeType: string, scopeValue: string) =>
    request<PermissionGrant>("/permissions/grant", {
      method: "POST",
      body: JSON.stringify({ scope_type: scopeType, scope_value: scopeValue }),
    }),
  revokePermission: (scopeType: string, scopeValue: string) =>
    request<{ status: string }>("/permissions/revoke", {
      method: "POST",
      body: JSON.stringify({ scope_type: scopeType, scope_value: scopeValue }),
    }),
  pauseAutomation: () =>
    request<{ automation_paused: boolean }>("/automation/pause", { method: "POST" }),
  resumeAutomation: () =>
    request<{ automation_paused: boolean }>("/automation/resume", { method: "POST" }),
  activity: () => request<ActivityFeed>("/activity"),
  architectureGraph: () => request<Record<string, unknown>>("/architecture/graph"),
  listWindows: () =>
    request<{
      capabilities: Record<string, unknown>;
      windows: Array<Record<string, unknown>>;
    }>("/platform/windows"),
  windowAction: (
    action: "focus" | "minimize" | "maximize" | "restore" | "close" | "resize_move",
    target: string,
    confirmed = false
  ) =>
    request<Record<string, unknown>>("/platform/window-action", {
      method: "POST",
      body: JSON.stringify({ action, target, confirmed }),
    }),
  scanDirectory: (path: string, projectId?: string) =>
    request<Record<string, unknown>>("/directories/scan", {
      method: "POST",
      body: JSON.stringify({ path, project_id: projectId || null, ingest_to_graph: true }),
    }),
  scanDefaultDirectories: (projectId?: string) => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return request<Record<string, unknown>>(`/directories/scan-defaults${qs}`, {
      method: "POST",
    });
  },
  defaultDirectories: () => request<{ roots: string[] }>("/directories/defaults"),
  listDirectoryScans: () => request<Array<Record<string, unknown>>>("/directories/scans"),
  askDirectory: (path: string, question: string, projectId?: string) =>
    request<{ answer: string; scan_id: string; file_count: number }>("/directories/ask", {
      method: "POST",
      body: JSON.stringify({ path, question, project_id: projectId || null }),
    }),
  createNote: (payload: {
    title: string;
    content: string;
    category?: string;
    tags?: string[];
    project_id?: string | null;
    pinned?: boolean;
  }) =>
    request<Record<string, unknown>>("/notes", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  dailyNote: (projectId?: string) => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return request<Record<string, unknown>>(`/notes/daily${qs}`, { method: "POST" });
  },
  pinNote: (filename: string, pinned: boolean) =>
    request<{ updated: boolean; pinned: boolean }>(
      `/notes/${encodeURIComponent(filename)}/pin`,
      { method: "PATCH", body: JSON.stringify({ pinned }) }
    ),
  createRoutine: (payload: {
    name: string;
    category: string;
    tasks: string[];
    project_id?: string | null;
  }) =>
    request<Record<string, unknown>>("/routines", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  completeRoutine: (routineId: string, completedTasks: string[]) =>
    request<Record<string, unknown>>(
      `/routines/${encodeURIComponent(routineId)}/complete`,
      { method: "POST", body: JSON.stringify({ completed_tasks: completedTasks }) }
    ),
  createReminder: (payload: { title: string; due_at: string; timezone: string }) =>
    request<Record<string, unknown>>("/reminders", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  dailyOverview: (projectId?: string) => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return request<Record<string, unknown>>(`/daily-overview${qs}`);
  },
  listRecoveryRuns: () => request<Array<Record<string, unknown>>>("/recovery/runs"),
  resumeRecoveryRun: (runId: string) =>
    request<Record<string, unknown>>(`/recovery/runs/${encodeURIComponent(runId)}/resume`, {
      method: "POST",
    }),
  dismissRecoveryRun: (runId: string) =>
    request<{ dismissed: boolean }>(`/recovery/runs/${encodeURIComponent(runId)}/dismiss`, {
      method: "POST",
    }),
  voiceVoices: () => request<{ name?: string; id?: string; label?: string }[]>("/voice/voices"),
  voiceWsUrl: (
    projectId: string | undefined,
    voice: string,
    target: "chat" | "ghosty" = "chat",
    ghostyMode: GhostyMode = "live"
  ) => {
    const httpBase = API_BASE || window.location.origin;
    const wsBase = httpBase.replace(/^http/, "ws");
    const params = new URLSearchParams({ voice, target, ghosty_mode: ghostyMode });
    if (projectId) params.set("project_id", projectId);
    return `${wsBase}/ws/voice?${params.toString()}`;
  },
  voiceTranscribe: async (audioBlob: Blob): Promise<{ text: string }> => {
    const form = new FormData();
    form.append("file", audioBlob, "recording.wav");
    const resp = await fetch(`${API_BASE}/voice/transcribe`, {
      method: "POST",
      body: form,
    });
    if (!resp.ok) {
      throw new Error(await extractError(resp));
    }
    return (await resp.json()) as { text: string };
  },
  voiceSynthesize: async (text: string, voice = "hinglish_warm_female"): Promise<Blob> => {
    const resp = await fetch(`${API_BASE}/voice/synthesize`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, voice }),
    });
    if (!resp.ok) {
      throw new Error(await extractError(resp));
    }
    return await resp.blob();
  },
  ghostyState: () => request<GhostyStatus>("/ghosty/state"),
  ghostyStart: (mode: GhostyMode = "dry_run", projectId?: string) =>
    request<GhostyStatus>("/ghosty/start", {
      method: "POST",
      body: JSON.stringify({ mode, project_id: projectId || null }),
    }),
  ghostyStep: (instruction: string, mode?: GhostyMode, projectId?: string) =>
    request<GhostyStatus>("/ghosty/step", {
      method: "POST",
      body: JSON.stringify({ instruction, mode: mode || null, project_id: projectId || null }),
    }),
  ghostyCapture: () => request<GhostyStatus>("/ghosty/capture", { method: "POST" }),
  ghostyStop: () => request<GhostyStatus>("/ghosty/stop", { method: "POST" }),
  ghostyPause: () => request<GhostyStatus>("/ghosty/pause", { method: "POST" }),
  ghostyResume: () => request<GhostyStatus>("/ghosty/resume", { method: "POST" }),
  ghostyExit: () => request<GhostyStatus>("/ghosty/exit", { method: "POST" }),
  ghostyFloat: () => request<{ ok: boolean; summary: string }>("/ghosty/float", { method: "POST" }),
};
