// API payload types (only the fields the UI reads).
export type Source = "lakebase" | "warehouse" | "volume" | "synthetic";

export interface Envelope<T> {
  source: Source;
  as_of?: string | null;
  degraded_reason?: string | null;
  data: T;
}

export type Role = "viewer" | "engineer" | "steward" | "admin";

export interface Me {
  email: string;
  roles: Role[];
  real_role: Role;
  role: Role;
  view_as: Role | null;
  is_admin: boolean;
  roles_source: string;
  can: Record<string, boolean>;
  available_roles: Role[];
  app: string;
}

export interface Project { project_id: string; project_name: string; legacy_platform: string; legacy_folder: string; owner_team: string; status: string; go_live_date: string; description: string }
export interface Artifact { artifact_id: string; project_id: string; artifact_type: string; volume_path: string; file_name: string; legacy_object: string; description: string;
  stats?: Record<string, unknown> | null; content_source?: string; sha256?: string; line_count?: number; parse_error?: string }
export interface TableMapping { mapping_id: string; project_id: string; legacy_table: string; uc_table: string; legacy_mapping: string; migrated_by: string; natural_key: string; grain: string; legacy_artifact_id: string }

export interface Check {
  check_id: string; name: string; category: string; column?: string | null; severity: string; sql: string; sample_sql?: string;
  status?: "pass" | "fail" | "error"; metrics?: Record<string, unknown>; discrepancy?: string | null; sample?: Record<string, unknown>[];
}
export interface ValidationRun {
  validation_run_id: string; mapping_id: string; legacy_table: string; uc_table: string; origin?: string; actor?: string; created_at?: string;
  status: string; checks_total?: number; checks_passed?: number; checks_failed?: number; checks_error?: number; duration_ms?: number;
  checks?: Check[]; summary?: { total: number; passed: number; failed: number; errors: number }; keys?: string[];
}

export interface Step {
  seq: number; kind: string; title: string; at?: string; text?: string; tool?: string; tool_calls?: string[]; args?: Record<string, unknown>;
  ok?: boolean; result?: Record<string, unknown>; sql?: string[]; duration_ms?: number; latency_ms?: number; refs?: string[]; problems?: string[];
  grounded_ids?: number; citations?: number; findings?: number;
}
export interface Finding { title: string; severity: "high" | "medium" | "low"; category: string; table: string; columns: string[]; evidence_ref: string;
  description: string; root_cause: string; recommended_action: string }
export interface Answer { answer_markdown: string; citations: { kind: string; id: string }[]; findings: Finding[]; follow_up_prompts: string[] }
export interface AgentRun {
  run_id: string; actor: string; view_role: string; prompt: string; capability?: string | null; status: string; created_at: string;
  started_at?: string | null; finished_at?: string | null; model?: string; tool_calls: number; llm_turns: number; repair_used: boolean;
  grounded?: boolean | null; answer?: Answer | null; error?: string | null; steps: Step[]; step_count: number; grounded_id_count?: number; findings?: number;
}

export interface Ticket {
  ticket_id: string; title: string; description: string; project_id: string | null; table_name: string; column_names: string[]; category: string;
  ai_severity: string; ai_root_cause: string; severity: string | null; root_cause: string | null; triage_decision: string; triage_reason: string | null;
  status: string; assignee: string | null; created_by: string; created_at: string; updated_at: string; source_kind: string; source_run_id: string | null;
  source_ref: string | null; related_check_ids: string[]; mapping_id: string | null; version: number; resolution_note: string | null; due_at: string | null;
  overdue?: boolean; evidence?: Record<string, unknown>; history_count?: number;
}
export interface HistoryRow { history_id: number; ticket_id: string; at: string; actor: string; acting_role: string | null; action: string;
  from_status: string | null; to_status: string | null; changes: Record<string, unknown>; reason: string | null }
export interface OutboxMessage { message_id: number; created_at: string; channel: string; recipient: string; subject: string; body: string; rule: string;
  ticket_id: string | null; status: string; error?: string | null }

export interface LineageNode { id: string; kind: string; label: string; layer: string; project?: string | null; rank?: number; x?: number; y?: number;
  criticality?: string; description?: string; asset_id?: string; name?: string }
export interface LineageEdge { from: string; to: string; kind: string; evidence: string[]; columns: string[] }

export interface Prepared { draft: Record<string, unknown> & { title: string; table_name: string; column_names: string[]; category: string; ai_severity: string;
  ai_root_cause: string; description: string; evidence_summary?: string; related_check_ids?: string[] }; duplicate_of: string | null; token: string | null; expires_at: string | null }
