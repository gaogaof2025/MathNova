export type TurnStatus =
  | "accepted"
  | "running"
  | "completed"
  | "failed"
  | "cancelled"
  | "interrupted";

export type ChatMessageStatus = TurnStatus | "cancelling";

export interface AuthSession {
  user_id: string;
  username?: string;
  display_name?: string;
  workspace_ids: string[];
  roles: string[];
  csrf_token: string;
  expires_at: number;
  permissions?: string[];
}

export interface DeveloperSnapshot {
  runtime: Record<string, unknown>;
  features: Record<string, { available: boolean; reason: string }>;
  models: {
    defaults: Record<string, unknown>;
    routes: Record<string, unknown>;
    models: Record<string, Record<string, unknown>>;
    presets: Record<string, Record<string, unknown>>;
    profiles: Record<string, Record<string, unknown>>;
    default_model_profile: string | null;
    providers: Record<string, Record<string, unknown>>;
  };
  tools: {
    catalog_revision: number;
    items: Array<Record<string, unknown>>;
    policies: Record<string, unknown>;
    mcp_servers: Record<string, Record<string, unknown>>;
    custom: Record<string, unknown>;
    academic_metrics?: Record<string, unknown>;
  };
  skills: Array<{ name: string; path: string; source: string; description: string; allowed_tools: string[]; capabilities: string[]; available: boolean; missing_requirements: string[]; bytes: number; modified_at: number }>;
  agents: Record<string, unknown>;
  workspace: { roots: Array<{ name: string; path: string; exists: boolean; writable: boolean }> };
  web: Record<string, unknown>;
}

export interface DeveloperRuntimeHealth {
  status: string;
  started: boolean;
  accepting_turns: boolean;
  active_turns: number;
  subscribers: number;
  database: string;
  durable_events: number;
}

export interface FeedbackMessage {
  id: string;
  sender_type: "student" | "developer";
  body: string;
  created_at: string;
}

export type FeedbackStatus = "open" | "under_review" | "planned" | "in_progress" | "complete" | "closed";
export type FeedbackCategory = "feature" | "ux" | "bug" | "other";
export type FeedbackPriority = "low" | "medium" | "high";

export interface FeedbackThreadSummary {
  thread_id: string;
  user_id: string;
  username: string;
  display_name: string;
  unread_count: number;
  updated_at: string;
  status: FeedbackStatus;
  category: FeedbackCategory;
  priority: FeedbackPriority;
  latest: FeedbackMessage | null;
}

export interface FeedbackThreadList {
  items: FeedbackThreadSummary[];
  total: number;
}

export interface FeedbackThread {
  thread_id: string;
  user_id: string;
  username: string;
  display_name: string;
  status: FeedbackStatus;
  category: FeedbackCategory;
  priority: FeedbackPriority;
  updated_at: string | null;
  student_unread_count?: number;
  messages: FeedbackMessage[];
  message_total?: number;
  message_offset?: number;
  message_limit?: number;
  message_has_more?: boolean;
}

export type AvailabilityStatus = "enabled" | "disabled";
export const DEFAULT_QUESTION_TYPES = ["简答", "选择题", "判断题", "填空题", "编程题", "代码阅读题", "计算题", "论述题"] as const;
export type BlueprintStatus = "draft" | AvailabilityStatus;
export interface KnowledgePoint { id: string; name: string; markdown: string; status: AvailabilityStatus; sort_order: number; question_types?: string[] }
export interface CourseTopic { id: string; name: string; description: string; status: AvailabilityStatus; knowledge_points: KnowledgePoint[] }
export interface RubricPoint { id?: string; criterion: string; weight: number }
export interface ExerciseBlueprint { id: string; name: string; topic_id: string; knowledge_point_id: string; instructions: string; question_type: string; status: BlueprintStatus; rubric: RubricPoint[] }
export interface ReviewBlueprint { id: string; name: string; topic_id: string; knowledge_point_id: string; instructions: string; exercise_blueprint_id: string | null; status: BlueprintStatus; question_type: string; rubric: RubricPoint[] }
export interface GuidedBlueprint { id: string; name: string; topic_id: string; knowledge_point_id: string; guidance: string; status: BlueprintStatus }
export interface LearningCatalog { workspace_id: string; topics: CourseTopic[]; exercise_blueprints: ExerciseBlueprint[]; review_blueprints: ReviewBlueprint[]; guided_blueprints: GuidedBlueprint[] }
export interface SessionSummary {
  session_id: string;
  user_id: string;
  workspace_id: string;
  channel: string;
  created_at?: string | number;
  last_active?: string | number;
  title?: string;
  title_is_manual?: boolean;
}

export interface SessionListResponse {
  items: SessionSummary[];
  total?: number;
  offset?: number;
  limit?: number;
  has_more?: boolean;
}

export interface TurnRecord {
  turn_id: string;
  session_id: string;
  status: TurnStatus;
  input_text: string;
  final_text: string | null;
  error_kind: string | null;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  learning_context?: LearningContext | null;
  learning_progress?: Record<string, unknown> | null;
  exercise_state?: Record<string, unknown> | null;
  learning_report_eligible?: boolean;
}

export interface ServerEvent {
  v: "1";
  type: string;
  request_id?: string;
  event_id?: string;
  session_id?: string;
  turn_id?: string;
  sequence?: number;
  timestamp: string;
  payload: Record<string, unknown>;
}

export interface RealtimeRequestError {
  code: string;
  message: string;
}

export interface LearningContext {
  topic_id: string | null;
  topic_name: string;
  level: "beginner" | "intermediate" | "advanced";
  mode: "explain" | "socratic" | "practice" | "review";
}

export interface ActivityItem {
  id: string;
  kind: "thinking" | "tool" | "worker" | "recovery";
  label: string;
  status: "running" | "completed" | "error";
  detail?: string;
  startedAt?: string;
  completedAt?: string;
}

export interface ChatAttachment {
  fileName: string;
  displayName?: string;
  url: string;
  mediaType: string;
  width: number;
  height: number;
  status: "uploading" | "ready" | "error";
  progress?: number;
  errorMessage?: string;
}

export interface ChatMessage {
  id: string;
  turnId: string;
  role: "user" | "assistant";
  content: string;
  reasoning?: string;
  status?: ChatMessageStatus;
  activities?: ActivityItem[];
  attachments?: ChatAttachment[];
  learningReportEligible?: boolean | null;
  createdAt: string;
  startedAt?: string;
  completedAt?: string;
}

export interface SessionLearningMeta {
  title?: string;
  topic?: string;
  categoryId?: string;
  archived?: boolean;
  pinnedAt?: number;
  concepts?: string[];
  reviewConcepts?: string[];
}

export interface LearningCategory {
  id: string;
  name: string;
  createdAt: number;
}

export interface LearningPreferences {
  version: 2;
  context: LearningContext;
  sessions: Record<string, SessionLearningMeta>;
  categories: LearningCategory[];
}

export interface UserSettings {
  locale: string;
  theme: "system" | "light" | "dark";
    content_font_size: "small" | "medium" | "large";
  reduce_motion: boolean;
  show_reasoning: boolean;
  stream_render_interval_ms: number;
  model_profile: string;
  default_workspace_id?: string;
}

export interface RuntimeModelProfile {
  label: string;
  provider: string;
  available: boolean;
}

export interface SettingsRuntime {
  default_model_profile: string;
  model_profiles: Record<string, RuntimeModelProfile>;
  emotional_support_enabled?: boolean;
}

export interface ReleaseNoteEntry {
  id: string;
  version: string;
  released_at: string;
  notes: string[];
  status: "draft" | "published";
}

// ---- Admin module (用户 / 工作区 / 班级管理) ----
// 注意：UserProfile 不暴露任何密码字段（满足 review 7.2）。
export type UserStatus = "active" | "disabled" | "locked";

export interface UserProfile {
  id: string;
  username: string;
  display_name: string;
  status: UserStatus;
  created_at: string;
  updated_at: string;
  deleted_at?: string | null;
  last_login_at?: string | null;
  roles?: string[];
}

export interface RbacRole { code: string; name: string; description: string; status: string; is_builtin: boolean }
export interface RbacPermission { code: string; name: string; description: string; status: string }
export interface SystemMenu { id: string; parent_id: string | null; type: string; name: string; route_path: string | null; component_key: string | null; permission_id: string | null; client_scope: string | null; sort_order: number; visible: boolean; status: string }
export interface AuthorizationAuditRecord { id: string; actor_user_id: string | null; target_user_id: string | null; decision: string; reason_code: string; permission_code: string | null; resource_type: string | null; resource_id: string | null; detail: Record<string, unknown>; created_at: string }
export interface AuthorizationAuditListResponse { items: AuthorizationAuditRecord[]; total: number; offset: number; limit: number; has_more: boolean }
export interface AuthorizationAuditSummary { period_days: number; since: string; total: number; by_decision: Record<string, number>; top_reasons: Array<{ reason_code: string; count: number }> }

export interface QuotaPolicy {
  policy_id: string;
  code: string;
  version: string;
  name: string;
  status: string;
  request_limit_micro: number | null;
  daily_limit_micro: number | null;
  weekly_limit_micro: number | null;
  concurrency_limit: number | null;
  max_overdraft_micro: number;
  allowed_model_profiles: string[];
  unlimited: boolean;
  effective_from: string;
  effective_until: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
}
export interface QuotaPolicyUpdateInput {
  code?: string;
  version?: string;
  name?: string;
  request_limit_micro?: number | null;
  daily_limit_micro?: number | null;
  weekly_limit_micro?: number | null;
  concurrency_limit?: number | null;
  max_overdraft_micro?: number;
  allowed_model_profiles?: string[];
  unlimited?: boolean;
  effective_from?: string;
  effective_until?: string | null;
}
export interface QuotaPricingRule {
  pricing_rule_id: string;
  pricing_key: string;
  version: string;
  effective_from: string;
  effective_until: string | null;
  ordinary_input_credits_micro_per_million_tokens: number;
  cached_input_credits_micro_per_million_tokens: number;
  cache_write_credits_micro_per_million_tokens: number;
  output_credits_micro_per_million_tokens: number;
  reasoning_output_credits_micro_per_million_tokens: number | null;
  status: string;
  created_by: string;
  created_at: string;
}
export interface QuotaBinding {
  binding_id: string;
  subject_type: string;
  subject_id: string;
  policy_id: string;
  policy_code: string;
  policy_version: string;
  priority: number;
  status: string;
  effective_from: string;
  effective_until: string | null;
}
export interface QuotaGrant {
  grant_id: string;
  owner_type: string;
  owner_id: string;
  bucket_type: string;
  period_start: string;
  period_end: string;
  source_type: string;
  source_id: string | null;
  allocated_micro: number;
  effective_from: string;
  expires_at: string | null;
  status: string;
  reason: string;
  created_by: string;
  idempotency_key: string;
  revoked_at: string | null;
  revoked_by: string | null;
  revocation_idempotency_key: string | null;
  created_at: string;
}
export interface QuotaAdjustment {
  adjustment_id: string;
  owner_type: string;
  owner_id: string;
  bucket_type: string;
  period_start: string;
  period_end: string;
  amount_micro: number;
  actor_user_id: string;
  reason: string;
  idempotency_key: string;
  created_at: string;
}
export interface QuotaDailyRollup {
  rollup_date: string;
  user_id: string;
  workspace_id: string | null;
  provider: string;
  provider_model: string;
  purpose: string;
  events: number;
  exact_events: number;
  estimated_events: number;
  pending_events: number;
  unavailable_events: number;
  priced_credits_micro: number;
  tokens: Record<string, number>;
}
export interface QuotaBillingRecord {
  billing_id: string;
  provider: string;
  statement_id: string;
  operation_id: string;
  billed_at: string;
  billed_credits_micro: number | null;
  billed_tokens: Record<string, number>;
  matched_usage_event_id: string | null;
  local_credits_micro: number | null;
  difference_micro: number | null;
  status: string;
  idempotency_key: string;
  reconciled_at: string | null;
}
export interface QuotaBillingStatementInput {
  provider: string;
  statement_id: string;
  operation_id: string;
  billed_at: string;
  billed_credits_micro: number | null;
  billed_tokens: Record<string, number>;
  idempotency_key: string;
}
export interface QuotaCreditOperation {
  operation_id: string;
  operation_type: "gift" | "reset";
  owner_type: string;
  owner_id: string;
  bucket_type: string;
  period_start: string;
  period_end: string;
  amount_micro: number;
  grant_id?: string | null;
  effective_from: string;
  expires_at: string | null;
  reason: string;
  idempotency_key: string;
  status: string;
  recipient_count?: number;
  created_at?: string;
}
export interface QuotaCreditOperationInput {
  owner_type: "user" | "workspace" | "classroom";
  owner_id: string;
  bucket_type: "daily" | "weekly";
  period_start: string;
  period_end: string;
  amount_micro: number;
  reason: string;
  idempotency_key: string;
  effective_from: string;
  expires_at: string | null;
}
export interface QuotaRoleCreditOperationInput {
  role_code: string;
  bucket_type: "daily" | "weekly";
  period_start: string;
  period_end: string;
  amount_micro: number;
  reason: string;
  idempotency_key: string;
  effective_from: string;
  expires_at: string | null;
}
export interface QuotaRoleCreditOperationResult {
  operation_type: "gift";
  target_type: "role";
  target_id: string;
  recipient_count: number;
  items: QuotaCreditOperation[];
  idempotency_key: string;
}
export interface QuotaAlert {
  alert_id: string;
  alert_type: string;
  severity: string;
  owner_type: string;
  owner_id: string;
  window_start: string;
  window_end: string;
  baseline_micro: number;
  actual_micro: number;
  threshold_multiplier: number;
  status: string;
  metadata: Record<string, unknown>;
  resolved_at: string | null;
}
export interface QuotaBucketReplay {
  bucket_id: string;
  stored_consumed_micro: number;
  stored_reserved_micro: number;
  expected_consumed_micro: number;
  expected_reserved_micro: number;
  expected_over_limit: boolean;
  ledger_entries: number;
  needs_repair: boolean;
}
export interface QuotaBucketCandidate {
  bucket_id: string;
  owner_type: "user" | "workspace" | "classroom";
  owner_id: string;
  bucket_type: "daily" | "weekly";
  period_start: string;
  period_end: string;
  limit_micro: number | null;
  consumed_micro: number;
  reserved_micro: number;
  over_limit: boolean;
  updated_at: string;
}
export interface QuotaArchiveBatch {
  batch_id: string;
  cutoff_at: string;
  event_count: number;
  status: string;
  actor_user_id: string | null;
  created_at: string;
  completed_at: string | null;
}
export interface UserListResponse {
  users: UserProfile[];
  total: number;
  offset: number;
  limit: number;
}
