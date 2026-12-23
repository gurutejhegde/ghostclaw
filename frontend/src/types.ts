export type EpistemicStatus =
  | "confirmed"
  | "observed"
  | "agent_reported"
  | "hypothesis"
  | "unknown";

export type ChatMode =
  | "auto"
  | "onboard"
  | "plan"
  | "connect"
  | "reason"
  | "recover"
  | "proactive"
  | "ppi"
  | "chat";

export type CatState =
  | "sleeping"
  | "waking"
  | "listening"
  | "thinking"
  | "writing"
  | "alert";

export interface HealthStatus {
  status: string;
  version: string;
  llm_provider: string;
  llm_healthy: boolean;
  kairo_enabled: boolean;
  kairo_healthy: boolean;
  observation_mode: string;
  watcher_active: boolean;
  automation_paused: boolean;
}

export type LlmProviderName = "ollama" | "gemini_free" | "openai_compatible" | "mock";

export interface ProviderModelInfo {
  provider: LlmProviderName;
  label: string;
  configured: boolean;
  default_model: string;
  models: string[];
  discovered: boolean;
}

export interface ModelsDiscoveryResponse {
  default_provider: LlmProviderName;
  default_model: string;
  providers: ProviderModelInfo[];
}

export interface OrchestratorResponse {
  reply: string;
  routed_to: string[];
  epistemic_status: EpistemicStatus;
  clarification_questions: string[];
  challenges: string[];
  approval_ids: string[];
  created_node_ids: string[];
  retrieved_memory_refs?: Record<string, unknown>[];
  provider?: string | null;
  model?: string | null;
  conversation_id?: string | null;
  ephemeral?: boolean;
}

export interface ConversationSummary {
  id: string;
  project_id: string | null;
  title: string;
  provider?: string | null;
  model?: string | null;
  created_at: string;
  updated_at: string;
}

export interface StoredMessage {
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  meta: Partial<OrchestratorResponse>;
  created_at: string;
}

export type GhostyMode = "dry_run" | "guide" | "live";

export interface GhostyStatus {
  state: "idle" | "running" | "paused" | "stopped" | "error";
  mode: GhostyMode;
  project_id: string;
  observation_mode: "simulated" | "real";
  automation_paused: boolean;
  frame_seq: number;
  frame_changes: number;
  last_command: string | null;
  last_summary: string;
  last_error: string | null;
  ok?: boolean;
  summary?: string;
  error?: string | null;
  approval_id?: string | null;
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
  metadata: Record<string, unknown>;
  provenance: {
    source_type: string;
    source_id: string;
    created_at: string;
    updated_at: string;
  };
}

export interface GraphEdge {
  id: string;
  source_node_id: string;
  target_node_id: string;
  edge_type: string;
  epistemic_status: EpistemicStatus;
  confidence: number;
  rationale: string;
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

export interface BehaviouralPattern {
  kind: string;
  key: string;
  title: string;
  evidence: string[];
  epistemic_status: EpistemicStatus;
  confidence: number;
  clarification_question: string | null;
}

export interface CoachingRecommendation {
  key: string;
  title: string;
  rationale: string;
  evidence: string[];
  action_type: string;
  requires_approval: boolean;
  approval_id: string | null;
}

export interface WeeklyReviewReport {
  window_days: number;
  generated_at: string;
  total_minutes: number;
  time_by_project: Record<string, number>;
  time_by_category: Record<string, number>;
  confirmed_goals: string[];
  completed_outcomes: string[];
  unfinished_commitments: string[];
  patterns: BehaviouralPattern[];
  recommendations: CoachingRecommendation[];
  clarification_questions: string[];
  narrative_summary: string;
  epistemic_status: EpistemicStatus;
}

export interface LocalMatch {
  source_type: string;
  title: string;
  location: string;
  reason: string;
  epistemic_status: EpistemicStatus;
}

export interface NoteSummary {
  name: string;
  path: string;
}

export interface AuditEntry {
  id: string;
  action_type: string;
  target: string;
  command: string[];
  ok: boolean;
  detail: string;
  approval_id: string | null;
  created_at: string;
}

export interface AgentTurnEvent {
  kind: string;
  mode: string;
  agents: string[];
  epistemic_status: EpistemicStatus;
  summary: string;
  timestamp: string;
}

export interface ActivityFeed {
  turns: AgentTurnEvent[];
  audit: AuditEntry[];
}
