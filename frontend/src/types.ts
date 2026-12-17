export type EpistemicStatus =
  | "confirmed"
  | "observed"
  | "agent_reported"
  | "hypothesis"
  | "unknown";

export type ChatMode = "auto" | "onboard" | "reason" | "recover" | "proactive" | "plan" | "connect" | "chat";

export interface HealthStatus {
  status: string;
  version: string;
  llm_provider: string;
  llm_healthy: boolean;
  kairo_enabled: boolean;
  kairo_healthy: boolean;
  observation_mode: string;
}

export interface OrchestratorResponse {
  reply: string;
  routed_to: string[];
  epistemic_status: EpistemicStatus;
  clarification_questions: string[];
  challenges: string[];
  approval_ids: string[];
  created_node_ids: string[];
}

export interface GraphNode {
  id: string;
  node_type: string;
  title: string;
  content: string;
  project_id: string | null;
  epistemic_status: EpistemicStatus;
  lifecycle_state: string;
  confidence: number;
  provenance: {
    source_type: string;
    source_id: string;
    created_at: string;
    updated_at: string;
  };
}

export interface WorkSessionCheckpoint {
  id: string;
  project_id: string | null;
  active_intention: string;
  open_files: string[];
  open_tasks: string[];
  last_decision: string;
  next_actions: string[];
  summary: string;
  epistemic_status: EpistemicStatus;
  updated_at: string;
}

export interface RecoveryResponse {
  checkpoint: WorkSessionCheckpoint | null;
  summary: string;
}

export interface ApprovalItem {
  id: string;
  action_tier: string;
  target_type: string;
  target_id: string | null;
  proposed_by: string;
  summary: string;
  status: "pending" | "approved" | "rejected";
  created_at: string;
}

export interface PermissionGrant {
  id: string;
  scope_type: string;
  scope_value: string;
  granted: boolean;
  notes: string;
}
