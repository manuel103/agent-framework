// Mirrors src/api/schemas.py — wire format the frontend consumes.

export type RunStatus =
  | "queued"
  | "running"
  | "success"
  | "failed"
  | "error"
  | "max_iterations_reached";

export type RunType = "ci_repair" | "feature_implementation";

export type StepStatus =
  | "pending"
  | "running"
  | "success"
  | "failed"
  | "skipped";

export type StepName =
  | "index"
  | "debug"
  | "patch"
  | "validate"
  | "audit"
  | "doc";

export interface Project {
  id: string;
  name: string;
  repo_url: string;
  default_branch: string;
  github_full_name: string | null;
  default_test_command: string | null;
  auto_repair_enabled: boolean;
  created_at: string;
}

export interface ProjectPatch {
  default_branch?: string;
  default_test_command?: string | null;
  auto_repair_enabled?: boolean;
}

export interface AuditRisk {
  severity: "low" | "medium" | "high";
  category: string;
  detail: string;
}

export interface RepairDocumentation {
  pr_title: string;
  pr_description: string;
  root_cause_summary: string;
  fix_summary: string;
  test_evidence: string;
  risk_notes: string;
}

export interface TokenUsage {
  input: number;
  output: number;
  cache_read: number;
  cache_write: number;
}

export interface Run {
  id: string;
  project_id: string;
  status: RunStatus;
  run_type: RunType;
  head_branch: string;
  head_sha: string | null;
  test_command: string;
  user_task: string | null;
  feature_spec: string | null;
  github_run_id: number | null;
  github_run_url: string | null;
  attempt_count: number;
  final_diagnosis: string | null;
  final_fix_summary: string | null;
  pr_url: string | null;
  pr_number: number | null;
  audit_approved: boolean | null;
  audit_risks: AuditRisk[] | null;
  documentation: RepairDocumentation | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
  tokens: TokenUsage | null;
}

export interface RunListItem {
  id: string;
  project_id: string;
  status: RunStatus;
  run_type: RunType;
  head_branch: string;
  test_command: string;
  attempt_count: number;
  final_diagnosis: string | null;
  pr_number: number | null;
  pr_url: string | null;
  error: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface RunStep {
  id: string;
  sequence: number;
  step_name: StepName;
  attempt_number: number | null;
  status: StepStatus;
  output_json: Record<string, unknown> | null;
  error: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface CreateProjectBody {
  name: string;
  repo_url: string;
  default_branch?: string;
  default_test_command?: string | null;
  auto_repair_enabled?: boolean;
}

export interface CreateRunBody {
  head_branch?: string;
  test_command: string;
  // Exactly one of these two — backend rejects payloads with both or neither.
  ci_log?: string;
  feature_spec?: string;
  user_task?: string | null;
  github_run_id?: number | null;
  github_run_url?: string | null;
}
