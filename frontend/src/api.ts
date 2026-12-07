// API 客户端：演示级认证用请求头 X-User-Name，角色取自后端种子用户。

export type Role = "reporter" | "developer" | "qa" | "release" | "support";

export interface User {
  id: number;
  name: string;
  display_name: string;
  role: Role;
  customer: string | null;
}

export interface Product {
  id: number;
  name: string;
  current_version: string;
  configs: { key: string; name: string; description: string }[];
  current_support_configs: string[];
  support_effective_from: number;
}

export interface Coverage {
  version: string;
  covered: boolean;
  installation_id: number | null;
}

export interface Defect {
  id: number;
  key: string;
  title: string;
  product_id: number;
  product_name: string;
  affected_versions: string[];
  status: string;
  created_at: number;
  closed_at: number | null;
  close_note: string | null;
  config: string;
  error_code: string | null;
  repro_steps: string;
  expected_result: string;
  actual_result: string;
  withdraw_note: string | null;
  reporter: User;
  repro_attempts: { id: number; verdict: string; note: string; created_at: number }[];
  group_memberships: {
    group_id: number; state: string; decide_note: string | null; version_scope: string[];
  }[];
  coverage: Coverage[];
}

export interface Message {
  id: number;
  kind: "internal" | "public";
  body: string;
  created_at: number;
  author: User;
}

export interface Attachment {
  id: number;
  filename: string;
  owner_customer: string;
  created_at: number;
  content: string | null;
  note: string | null;
}

export interface QaSummary {
  required_configs: string[];
  missing_configs: string[];
  passed_configs: string[];
  blocking_configs: string[];
  all_passed: boolean;
  per_config: Record<string, unknown>;
}

export interface Build {
  id: number;
  build_no: string;
  change_id: number;
  change_no: string;
  defect_id: number;
  developer: User;
  required_configs: string[];
  config_summary: Record<string, string>;
  code_edition: Record<string, Record<string, string>>;
  created_at: number;
  candidate_state: string;
  candidate_note: string | null;
  approved_at: number | null;
  scope_configs: string[] | null;
  qa_summary: QaSummary;
}

export interface Change {
  id: number;
  change_no: string;
  defect_id: number;
  description: string;
  created_at: number;
  developer: User;
}

export interface TestCase {
  id: number;
  defect_id: number;
  title: string;
  config_key: string;
  test_input: string;
  expected_output: string;
  steps: Record<string, unknown>[];
  version: number;
  archived: boolean;
  edited_from_id: number | null;
  edit_reason: string | null;
  created_at: number;
}

export interface ConfigResult {
  id: number;
  config_key: string;
  seq: number;
  state: string;
  phase_entered_at: number | null;
  install_clear_minutes: number;
  test_minutes: number;
  records: Record<string, unknown>[];
  actual_output: string | null;
  failure_reason: string | null;
  isolation_check: { clean?: boolean; stale_records?: unknown[]; domain?: string };
  resolved_note: string | null;
}

export interface Run {
  id: number;
  run_no: string;
  build_id: number;
  build_no: string;
  state: string;
  slot: string | null;
  data_domain: string | null;
  created_at: number;
  started_at: number | null;
  finished_at: number | null;
  queued_note: string;
  delay_minutes: number;
  contamination_config: string | null;
  timeout_config: string | null;
  live_records: Record<string, unknown>[];
  config_results: ConfigResult[];
}

export interface Slot {
  id: number;
  name: string;
  state: string;
  data_domain: string | null;
  occupied_since: number | null;
  run_no: string | null;
}

export interface Installation {
  id: number;
  install_no: string;
  build_id: number;
  build_no: string;
  target_customer: string;
  target_version: string;
  requested_config: string;
  returned_build_no: string | null;
  returned_config: string | null;
  state: string;
  matched: boolean;
  note: string;
  created_at: number;
}

export interface EventLog {
  id: number;
  ts: number;
  category: string;
  message: string;
  payload: Record<string, unknown>;
  actor: User | null;
}

export interface ProtocolInfo {
  implemented: string;
  name: string;
  rules: string[];
  sample: Record<string, unknown>;
  tradeoff: string;
}

// --- 重复缺陷关联与拆分（集中式内部修复主项） ---

export interface DuplicateCandidate {
  defect_id: number;
  other_defect_id: number;
  other_key: string;
  other_title: string;
  other_status: string;
  other_customer: string | null;
  other_error_code: string | null;
  title_score: number;
  error_code_score: number;
  repro_score: number;
  overall_score: number;
  match_detail: Record<string, unknown>;
  hint: string;
}

export interface MembershipView {
  membership_id: number;
  defect_id: number;
  defect_key: string;
  title: string;
  status: string;
  error_code: string | null;
  customer: string | null;
  reporter: User;
  config: string;
  affected_versions: string[];
  membership_state: string;
  version_scope: string[];
  config_scope: string;
  decide_note: string | null;
  remove_reason: string | null;
  decided_by: User | null;
  decided_at: number | null;
  coverage: Coverage[];
}

export interface GroupOpinion {
  id: number;
  defect_id: number | null;
  opinion: string;
  reason: string;
  created_at: number;
  author: User;
}

export interface SummaryView {
  id: number;
  source_defect_id: number;
  source_defect_key: string;
  body: string;
  state: string;
  approved_at: number | null;
  created_at: number;
  disclosures: { customer: string; created_at: number }[];
  flags: { reason: string; created_at: number }[];
}

export interface ReportProgress {
  defect_id: number;
  defect_key: string;
  customer: string | null;
  defect_status: string;
  config_key: string;
  mapping_active: boolean;
  config_accepted: boolean;
  evidence_adopted: boolean;
  coverage: Coverage[];
  install_blocked: boolean;
}

export interface FixMaster {
  id: number;
  master_no: string;
  group_id: number;
  title: string;
  state: string;
  created_at: number;
  anchor_defect_id: number;
  anchor_defect_key: string;
  owner: User;
  acceptances: {
    id: number; config_key: string; state: string; build_id: number | null;
    build_no: string | null; run_id: number | null; accepted_at: number | null; note: string | null;
  }[];
  mappings: { id: number; defect_id: number; defect_key: string; config_key: string; active: boolean }[];
  adoptions: {
    id: number; defect_id: number; defect_key: string; build_id: number; build_no: string;
    config_key: string; run_id: number | null; adopted_by: User; created_at: number;
  }[];
  report_progress: ReportProgress[];
}

export interface SplitPreviewItem {
  defect_id: number;
  defect_key: string;
  would_deactivate_mappings: { master_id: number; config_key: string; active: boolean }[];
  exclusive_evidence_to_move: { build_no: string; config_key: string }[];
  shared_evidence_kept: string[];
  note: string;
}

export interface DefectGroup {
  id: number;
  group_no: string;
  title: string;
  state: string;
  member_counts: Record<string, number>;
  total_members: number;
  product_id?: number;
  owner?: User | null;
  created_at?: number;
  memberships?: MembershipView[];
  candidates?: {
    id: number; defect_id: number; other_defect_id: number;
    title_score: number; error_code_score: number; repro_score: number;
    overall_score: number; match_detail: Record<string, unknown>;
  }[];
  opinions?: GroupOpinion[];
  summaries?: SummaryView[];
  masters?: FixMaster[];
  split_preview?: { confirmed_reports: number; items: SplitPreviewItem[] };
}

let currentUser = "";
export function setUser(name: string) {
  currentUser = name;
  localStorage.setItem("dp_user", name);
}
export function getUser() {
  return currentUser || localStorage.getItem("dp_user") || "";
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-User-Name": getUser(),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    throw new Error(data?.detail || `${res.status} ${res.statusText}`);
  }
  return data as T;
}

export const api = {
  get: <T,>(p: string) => request<T>("GET", p),
  post: <T,>(p: string, b?: unknown) => request<T>("POST", p, b ?? {}),
};
