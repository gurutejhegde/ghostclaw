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

const API_BASE =
  import.meta.env.VITE_API_BASE ??
  (window.location.port === "5173" ? "http://127.0.0.1:8420" : "");

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!resp.ok) {
    const detail = await resp.text();
    throw new Error(detail || `HTTP ${resp.status}`);
  }
  return (await resp.json()) as T;
}

export const api = {
  health: () => request<HealthStatus>("/health"),
  chat: (message: string, projectId: string | undefined, mode: ChatMode) =>
    request<OrchestratorResponse>("/chat", {
      method: "POST",
      body: JSON.stringify({ message, project_id: projectId || null, mode }),
    }),
  listNodes: (projectId?: string, epistemic?: EpistemicStatus | "", q?: string) => {
    const params = new URLSearchParams();
    if (projectId) params.set("project_id", projectId);
    if (epistemic) params.set("epistemic_status", epistemic);
    if (q) params.set("q", q);
    const qs = params.toString();
    return request<GraphNode[]>(`/graph/nodes${qs ? `?${qs}` : ""}`);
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
  simulateObservation: (scenario: string, projectId?: string) =>
    request<OrchestratorResponse[]>("/observations/simulate", {
      method: "POST",
      body: JSON.stringify({ scenario, project_id: projectId || null, ambiguous: true }),
    }),
  recover: (projectId?: string) => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return request<RecoveryResponse>(`/recovery${qs}`);
  },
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
  voiceTranscribe: async (audioBlob: Blob): Promise<{ text: string }> => {
    const form = new FormData();
    form.append("file", audioBlob, "recording.webm");
    const resp = await fetch(`${API_BASE}/voice/transcribe`, {
      method: "POST",
      body: form,
    });
    if (!resp.ok) {
      throw new Error((await resp.text()) || `HTTP ${resp.status}`);
    }
    return (await resp.json()) as { text: string };
  },
  voiceSynthesize: async (text: string): Promise<Blob> => {
    const resp = await fetch(`${API_BASE}/voice/synthesize`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    if (!resp.ok) {
      throw new Error((await resp.text()) || `HTTP ${resp.status}`);
    }
    return await resp.blob();
  },
};
