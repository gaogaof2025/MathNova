import type { AuthSession, AuthorizationAuditListResponse, AuthorizationAuditSummary, DeveloperRuntimeHealth, DeveloperSnapshot, FeedbackCategory, FeedbackPriority, FeedbackStatus, FeedbackThread, FeedbackThreadList, QuotaAdjustment, QuotaAlert, QuotaArchiveBatch, QuotaBillingRecord, QuotaBillingStatementInput, QuotaBinding, QuotaBucketCandidate, QuotaBucketReplay, QuotaCreditOperation, QuotaCreditOperationInput, QuotaDailyRollup, QuotaGrant, QuotaPolicy, QuotaPolicyUpdateInput, QuotaPricingRule, QuotaRoleCreditOperationInput, QuotaRoleCreditOperationResult, RbacPermission, RbacRole, ReleaseNoteEntry, SessionListResponse, SettingsRuntime, SystemMenu, LearningCatalog, SessionSummary, TurnRecord, UserSettings, UserListResponse, UserProfile } from "@/shared/types";

const API_ROOT = "/api/v1";
export const AUTH_EXPIRED_EVENT = "nova:auth-expired";

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly code?: string,
  ) {
    super(message);
  }
}

let csrfToken = "";
let authRequest: Promise<AuthSession> | null = null;

interface RequestOptions {
  responseBody?: "empty" | "text";
  /** 401 表示业务错误（如密码错误）而非会话过期：不广播全局 auth-expired 事件、不清除 CSRF 令牌。 */
  ignoreAuthExpired?: boolean;
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  retryCsrf = true,
  options: RequestOptions = {},
): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) {
    if (!(init.body instanceof FormData)) {
      headers.set("Content-Type", "application/json");
    }
  }
  if (!["GET", "HEAD", "OPTIONS"].includes(method) && csrfToken) {
    headers.set("X-CSRF-Token", csrfToken);
  }
  const response = await fetch(`${API_ROOT}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });
  if (!response.ok) {
    const problem = await response.json().catch(() => ({})) as { detail?: string; title?: string; code?: string };
    if (
      response.status === 403 &&
      problem.code === "csrf_rejected" &&
      retryCsrf &&
      !["GET", "HEAD", "OPTIONS"].includes(method) &&
      path !== "/auth/session"
    ) {
      await ensureAuth();
      return request<T>(path, init, false, options);
    }
    if (
  response.status === 401 &&
  csrfToken &&
  path !== "/auth/session" &&
  path !== "/auth/login" &&
  !options.ignoreAuthExpired
) {
  csrfToken = "";
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
  }
}
    throw new ApiError(problem.detail ?? problem.title ?? `HTTP ${response.status}`, response.status, problem.code);
  }
  if (response.status === 204 || options.responseBody === "empty") return undefined as T;
  if (options.responseBody === "text") return response.text() as Promise<T>;
  return response.json() as Promise<T>;
}

export function ensureAuth(): Promise<AuthSession> {
  if (authRequest) return authRequest;
  const pending = request<AuthSession>("/auth/session")
    .then((session) => {
      csrfToken = session.csrf_token;
      return session;
    })
    .finally(() => {
      if (authRequest === pending) authRequest = null;
    });
  authRequest = pending;
  return pending;
}

export interface UploadResponse {
  file_name: string;
  url: string;
  media_type: string;
  size_bytes: number;
  width: number;
  height: number;
  sha256: string;
}

export interface LearningDocument {
  processing?: {
    status: "queued" | "processing" | "ready" | "failed";
    chunk_count: number;
    retrieval_ready?: boolean;
    image_failures: number;
    error?: string | null;
    embedding_status?: "queued" | "processing" | "ready" | "failed" | null;
    embedding_count?: number;
    embedding_error?: string | null;
  } | null;
  id: string;
  name: string;
  format: "pdf" | "markdown";
  bytes: number;
  status: "uploading" | "stored" | "failed";
  created_at: string;
}

function documentPath(workspaceId: string, id?: string, suffix = "") {
  const item = id ? "/" + encodeURIComponent(id) : "";
  return "/learning/documents" + item + suffix + "?workspace_id=" + encodeURIComponent(workspaceId);
}

export function learningDocumentContentUrl(workspaceId: string, id: string) {
  return API_ROOT + documentPath(workspaceId, id, "/content");
}

export async function uploadAttachment(
  sessionId: string,
  file: File,
): Promise<UploadResponse> {
  const form = new FormData();
  form.append("session_id", sessionId);
  form.append("file", file);
  return request<UploadResponse>("/uploads", {
    method: "POST",
    body: form,
  });
}

export const api = {
  login: async (username: string, password: string) => {
    const session = await request<AuthSession>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    csrfToken = session.csrf_token;
    return session;
  },
  logout: async () => {
    await request<void>("/auth/session", { method: "DELETE" });
    csrfToken = "";
  },
  getAuthSession: ensureAuth,
  uploadLearningDocument: (workspaceId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    form.append("workspace_id", workspaceId);
    return request<LearningDocument>("/learning/documents", { method: "POST", body: form });
  },
  listLearningDocuments: (workspaceId: string) =>
    request<{ items: LearningDocument[] }>(documentPath(workspaceId)),
  getLearningDocument: (workspaceId: string, id: string) =>
    request<LearningDocument>(documentPath(workspaceId, id)),
  retryLearningDocument: (workspaceId: string, id: string) =>
    request<LearningDocument>(documentPath(workspaceId, id, "/retry"), { method: "POST" }, true),
  previewLearningMarkdown: (workspaceId: string, id: string, maxBytes: number, signal: AbortSignal) =>
    request<string>(documentPath(workspaceId, id, "/content"), {
      headers: { Range: "bytes=0-" + (maxBytes - 1) }, signal,
    }, true, { responseBody: "text" }),
  deleteLearningDocument: (workspaceId: string, id: string) =>
    request<void>(documentPath(workspaceId, id), { method: "DELETE" }, true, { responseBody: "empty" }),
  clearLearningDocuments: (workspaceId: string) =>
    request<void>(documentPath(workspaceId), { method: "DELETE" }, true, { responseBody: "empty" }),
  createWsTicket: () => request<{ ticket: string; expires_in: number }>("/auth/ws-ticket", { method: "POST", body: "{}" }),
  listSessions: (params?: { limit?: number; offset?: number }) => {
    const query = new URLSearchParams();
    if (params?.limit != null) query.set("limit", String(params.limit));
    if (params?.offset != null) query.set("offset", String(params.offset));
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return request<SessionListResponse>(`/sessions${suffix}`);
  },
  createSession: (workspaceId = "default") =>
    request<SessionSummary>("/sessions", {
      method: "POST",
      body: JSON.stringify({ workspace_id: workspaceId }),
    }),
  deleteSession: (sessionId: string) =>
    request<void>(`/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" }),
  renameSession: (sessionId: string, title: string) =>
    request<{ session_id: string; title: string }>(`/sessions/${encodeURIComponent(sessionId)}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  listTurns: (sessionId: string) =>
    request<{ items: TurnRecord[] }>(`/sessions/${encodeURIComponent(sessionId)}/turns?limit=500`),
  getConversationSummary: (sessionId: string) =>
    request<{ summary: string | null; version: number }>(`/sessions/${encodeURIComponent(sessionId)}/summary`, { cache: "no-store" }),
  cancelTurn: (turnId: string) =>
    request<TurnRecord>(`/chat/turns/${encodeURIComponent(turnId)}/cancel`, { method: "POST" }),
  getSettings: () => request<{ preferences: { settings?: Partial<UserSettings> }; runtime: SettingsRuntime }>("/settings"),
  updateSettings: (settings: Partial<UserSettings>) =>
    request<{ settings: Partial<UserSettings> }>("/settings", {
      method: "PATCH",
      body: JSON.stringify(settings),
    }),
  listFeedback: (params?: { limit?: number; offset?: number; q?: string; status?: FeedbackStatus; category?: FeedbackCategory; priority?: FeedbackPriority; sort?: "latest" | "oldest" | "unread" }) => {
    const query = new URLSearchParams();
    if (params?.limit != null) query.set("limit", String(params.limit));
    if (params?.offset != null) query.set("offset", String(params.offset));
    if (params?.q) query.set("q", params.q);
    if (params?.status) query.set("status", params.status);
    if (params?.category) query.set("category", params.category);
    if (params?.priority) query.set("priority", params.priority);
    if (params?.sort) query.set("sort", params.sort);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return request<FeedbackThreadList>(`/developer/feedback${suffix}`);
  },
  getFeedback: (threadId: string, params?: { limit?: number; offset?: number }) => {
    const query = new URLSearchParams();
    if (params?.limit != null) query.set("limit", String(params.limit));
    if (params?.offset != null) query.set("offset", String(params.offset));
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return request<FeedbackThread>(`/developer/feedback/${encodeURIComponent(threadId)}${suffix}`);
  },
  markFeedbackRead: (threadId: string, messageId: string) => request<{ ok: boolean }>(`/developer/feedback/${encodeURIComponent(threadId)}/read`, { method: "POST", body: JSON.stringify({ read_through_message_id: messageId }) }),
  markFeedbackThreadsRead: (threadIds: string[]) => request<{ ok: boolean; updated: number }>("/developer/feedback/bulk-read", { method: "POST", body: JSON.stringify({ thread_ids: threadIds }) }),
  updateFeedback: (threadId: string, patch: { status?: FeedbackStatus; category?: FeedbackCategory; priority?: FeedbackPriority }) => request<FeedbackThread>(`/developer/feedback/${encodeURIComponent(threadId)}`, { method: "PATCH", body: JSON.stringify(patch) }),
  replyFeedback: (threadId: string, body: string) => request<{ thread_id: string; message: FeedbackThread["messages"][number] }>(`/developer/feedback/${encodeURIComponent(threadId)}/reply`, { method: "POST", body: JSON.stringify({ body }) }),
  deleteFeedback: (threadId: string) => request<void>(`/developer/feedback/${encodeURIComponent(threadId)}`, { method: "DELETE" }),
  deleteFeedbackThreads: (threadIds: string[]) => request<{ ok: boolean; deleted: number }>("/developer/feedback/bulk-delete", { method: "POST", body: JSON.stringify({ thread_ids: threadIds }) }),
  getDeveloperSnapshot: () => request<DeveloperSnapshot>("/developer/snapshot"),
  getDeveloperHealth: () => request<DeveloperRuntimeHealth>("/developer/health"),
  listQuotaPolicies: (code?: string) => request<{ items: QuotaPolicy[] }>(`/developer/quota/policies${code ? `?code=${encodeURIComponent(code)}` : ""}`),
  listQuotaPricingRules: (pricingKey?: string) => request<{ items: QuotaPricingRule[] }>(`/developer/quota/pricing-rules${pricingKey ? `?pricing_key=${encodeURIComponent(pricingKey)}` : ""}`),
  getQuotaPricingRule: (pricingRuleId: string) => request<QuotaPricingRule>(`/developer/quota/pricing-rules/${encodeURIComponent(pricingRuleId)}`),
  createQuotaPricingRule: (input: Omit<QuotaPricingRule, "pricing_rule_id" | "status" | "created_by" | "created_at">) => request<QuotaPricingRule>("/developer/quota/pricing-rules", { method: "POST", body: JSON.stringify(input) }),
  retireQuotaPricingRule: (pricingRuleId: string) => request<QuotaPricingRule>(`/developer/quota/pricing-rules/${encodeURIComponent(pricingRuleId)}`, { method: "DELETE" }),
  getQuotaPolicy: (policyId: string) => request<QuotaPolicy>(`/developer/quota/policies/${encodeURIComponent(policyId)}`),
  createQuotaPolicy: (input: Omit<QuotaPolicy, "policy_id" | "created_by" | "created_at" | "updated_at">) => request<QuotaPolicy>("/developer/quota/policies", { method: "POST", body: JSON.stringify(input) }),
  updateQuotaPolicy: (policyId: string, input: QuotaPolicyUpdateInput) => request<QuotaPolicy>(`/developer/quota/policies/${encodeURIComponent(policyId)}`, { method: "PATCH", body: JSON.stringify(input) }),
  archiveQuotaPolicy: (policyId: string) => request<QuotaPolicy>(`/developer/quota/policies/${encodeURIComponent(policyId)}/archive`, { method: "POST", body: "{}" }),
  publishQuotaPolicy: (policyId: string) => request<QuotaPolicy>(`/developer/quota/policies/${encodeURIComponent(policyId)}/publish`, { method: "POST", body: "{}" }),
  listQuotaBindings: () => request<{ items: QuotaBinding[] }>("/developer/quota/bindings"),
  getQuotaBinding: (bindingId: string) => request<QuotaBinding>(`/developer/quota/bindings/${encodeURIComponent(bindingId)}`),
  bindQuotaPolicy: (input: Omit<QuotaBinding, "binding_id" | "policy_code" | "policy_version" | "status">) => request<QuotaBinding>("/developer/quota/bindings", { method: "POST", body: JSON.stringify(input) }),
  retireQuotaBinding: (bindingId: string) => request<QuotaBinding>(`/developer/quota/bindings/${encodeURIComponent(bindingId)}`, { method: "DELETE" }),
  listQuotaGrants: (ownerType?: string, ownerId?: string) => request<{ items: QuotaGrant[] }>(`/developer/quota/grants${ownerType || ownerId ? `?${new URLSearchParams({ ...(ownerType ? { owner_type: ownerType } : {}), ...(ownerId ? { owner_id: ownerId } : {}) })}` : ""}`),
  createQuotaGrant: (input: Omit<QuotaGrant, "grant_id" | "created_by" | "created_at" | "revoked_at" | "revoked_by" | "revocation_idempotency_key" | "status">) => request<QuotaGrant>("/developer/quota/grants", { method: "POST", body: JSON.stringify(input) }),
  getQuotaGrant: (grantId: string) => request<QuotaGrant>(`/developer/quota/grants/${encodeURIComponent(grantId)}`),
  revokeQuotaGrant: (grantId: string, idempotency_key: string) => request<QuotaGrant>(`/developer/quota/grants/${encodeURIComponent(grantId)}`, { method: "DELETE", body: JSON.stringify({ idempotency_key }) }),
  listQuotaAdjustments: (ownerType?: string, ownerId?: string) => request<{ items: QuotaAdjustment[] }>(`/developer/quota/adjustments${ownerType || ownerId ? `?${new URLSearchParams({ ...(ownerType ? { owner_type: ownerType } : {}), ...(ownerId ? { owner_id: ownerId } : {}) })}` : ""}`),
  getQuotaAdjustment: (adjustmentId: string) => request<QuotaAdjustment>(`/developer/quota/adjustments/${encodeURIComponent(adjustmentId)}`),
  listQuotaDailyRollups: (start: string, end: string, filters: { userId?: string; workspaceId?: string } = {}) => {
    const query = new URLSearchParams({ start, end });
    if (filters.userId) query.set("user_id", filters.userId);
    if (filters.workspaceId) query.set("workspace_id", filters.workspaceId);
    return request<{ items: QuotaDailyRollup[] }>(`/developer/quota/daily-rollups?${query.toString()}`);
  },
  listQuotaBilling: (status?: string, limit = 100) => request<{ items: QuotaBillingRecord[] }>(`/developer/quota/billing?limit=${limit}${status ? `&status=${encodeURIComponent(status)}` : ""}`),
  reconcileQuotaBilling: (statement: QuotaBillingStatementInput) => request<{ total: number; matched: number; discrepancies: number; unmatched: number; items: QuotaBillingRecord[] }>("/developer/quota/billing/reconcile", { method: "POST", body: JSON.stringify({ statements: [statement] }) }),
  repairQuotaBilling: (billingId: string, reason: string, idempotencyKey: string) => request<QuotaBillingRecord>(`/developer/quota/billing/${encodeURIComponent(billingId)}/repair`, { method: "POST", body: JSON.stringify({ reason, idempotency_key: idempotencyKey }) }),
  giftQuotaCredits: (input: QuotaCreditOperationInput) => request<QuotaCreditOperation>("/developer/quota/credits/gift", { method: "POST", body: JSON.stringify(input) }),
  giftQuotaRoleCredits: (input: QuotaRoleCreditOperationInput) => request<QuotaRoleCreditOperationResult>("/developer/quota/credits/gift-role", { method: "POST", body: JSON.stringify(input) }),
  resetQuotaCredits: (input: QuotaCreditOperationInput) => request<QuotaCreditOperation>("/developer/quota/credits/reset", { method: "POST", body: JSON.stringify(input) }),
  listQuotaCreditOperations: (limit = 100) => request<{ items: QuotaCreditOperation[] }>(`/developer/quota/credits?limit=${limit}`),
  listQuotaAlerts: (status?: string, limit = 100) => request<{ items: QuotaAlert[] }>(`/developer/quota/alerts?limit=${limit}${status ? `&status=${encodeURIComponent(status)}` : ""}`),
  updateQuotaAlert: (alertId: string, status: "acknowledged" | "resolved", reason: string) => request<QuotaAlert>(`/developer/quota/alerts/${encodeURIComponent(alertId)}`, { method: "PATCH", body: JSON.stringify({ status, reason }) }),
  archiveQuotaUsage: (before: string, batchSize = 10_000) => request<{ batch_id: string | null; archived_events: number; cutoff_at: string; deleted_events: number }>("/developer/quota/archive", { method: "POST", body: JSON.stringify({ before, batch_size: batchSize }) }),
  purgeQuotaUsage: (before: string, batchSize = 10_000) => request<{ purged_events: number; deleted_events: number; cutoff_at: string }>("/developer/quota/archive/purge", { method: "POST", body: JSON.stringify({ before, batch_size: batchSize }) }),
  listQuotaArchiveBatches: (limit = 100) => request<{ items: QuotaArchiveBatch[] }>(`/developer/quota/archive?limit=${limit}`),
  listQuotaBuckets: (ownerType?: string, ownerId?: string, limit = 200) => {
    const query = new URLSearchParams({ limit: String(limit) });
    if (ownerType) query.set("owner_type", ownerType);
    if (ownerId) query.set("owner_id", ownerId);
    return request<{ items: QuotaBucketCandidate[] }>(`/developer/quota/buckets?${query.toString()}`);
  },
  replayQuotaBucket: (bucketId: string) => request<QuotaBucketReplay>(`/developer/quota/buckets/${encodeURIComponent(bucketId)}/replay`),
  repairQuotaBucket: (bucketId: string, reason: string, idempotencyKey: string) => request<QuotaBucketReplay>(`/developer/quota/buckets/${encodeURIComponent(bucketId)}/repair`, { method: "POST", body: JSON.stringify({ reason, idempotency_key: idempotencyKey }) }),
  createQuotaAdjustment: (input: Omit<QuotaAdjustment, "adjustment_id" | "actor_user_id" | "created_at">) => request<QuotaAdjustment>("/developer/quota/adjustments", { method: "POST", body: JSON.stringify(input) }),
  updateToolPolicies: (policies: Record<string, unknown>) =>
    request<Record<string, unknown>>("/developer/tools/policies", { method: "PUT", body: JSON.stringify({ policies }) }),
  updateCustomTools: (custom: Record<string, unknown>) => request<{ restart_required: boolean; reason: string }>("/developer/tools/custom", { method: "PUT", body: JSON.stringify({ custom }) }),
  updateModelPresets: (presets: Record<string, unknown>) => request<Record<string, unknown>>("/developer/models/presets", { method: "PUT", body: JSON.stringify({ presets }) }),
  saveMcp: (name: string, config: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/developer/mcp/${encodeURIComponent(name)}`, { method: "PUT", body: JSON.stringify({ config }) }),
  testMcp: (name: string, config: Record<string, unknown>) =>
    request<{ ok: boolean; server: string; tools: string[] }>(`/developer/mcp/${encodeURIComponent(name)}/test`, { method: "POST", body: JSON.stringify({ config }) }),
  deleteMcp: (name: string) => request<void>(`/developer/mcp/${encodeURIComponent(name)}`, { method: "DELETE" }),
  getSkill: (name: string) => request<{ name: string; content: string }>(`/developer/skills/${encodeURIComponent(name)}`),
  saveSkill: (name: string, content: string) => request<Record<string, unknown>>(`/developer/skills/${encodeURIComponent(name)}`, { method: "PUT", body: JSON.stringify({ content }) }),
  deleteSkill: (name: string) => request<void>(`/developer/skills/${encodeURIComponent(name)}`, { method: "DELETE" }),
  saveWorkerProfile: (name: string, profile: Record<string, unknown>) => request<Record<string, unknown>>(`/developer/worker-profiles/${encodeURIComponent(name)}`, { method: "PUT", body: JSON.stringify({ profile }) }),
  deleteWorkerProfile: (name: string) => request<void>(`/developer/worker-profiles/${encodeURIComponent(name)}`, { method: "DELETE" }),
  saveModelProvider: (name: string, config: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/developer/models/providers/${encodeURIComponent(name)}`, { method: "PUT", body: JSON.stringify({ config }) }),
  saveModelPreset: (name: string, config: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/developer/models/presets/${encodeURIComponent(name)}`, { method: "PUT", body: JSON.stringify({ config }) }),
  saveModelRoute: (name: string, config: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/developer/models/routes/${encodeURIComponent(name)}`, { method: "PUT", body: JSON.stringify({ config }) }),
  saveModelProfile: (name: string, config: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/developer/models/profiles/${encodeURIComponent(name)}`, { method: "PUT", body: JSON.stringify({ config }) }),
  listReleaseNotes: () => request<{ items: ReleaseNoteEntry[] }>("/developer/release-notes"),
  createReleaseNote: (note: Omit<ReleaseNoteEntry, "id">) =>
    request<ReleaseNoteEntry>("/developer/release-notes", { method: "POST", body: JSON.stringify(note) }),
  updateReleaseNote: (noteId: string, note: Omit<ReleaseNoteEntry, "id">) =>
    request<ReleaseNoteEntry>(`/developer/release-notes/${encodeURIComponent(noteId)}`, { method: "PUT", body: JSON.stringify(note) }),
  deleteReleaseNote: (noteId: string) => request<void>(`/developer/release-notes/${encodeURIComponent(noteId)}`, { method: "DELETE" }),
  getLearningCatalog: (workspaceId = "default") => request<{ catalog: LearningCatalog }>(`/learning/catalog/${encodeURIComponent(workspaceId)}`),
  // ---- Admin module (用户) ----
  listUsers: (offset = 0, limit = 12, status?: string, keyword?: string, includeDeleted = false) =>
    request<UserListResponse>(
      `/users?offset=${offset}&limit=${limit}${status ? `&status=${encodeURIComponent(status)}` : ""}${keyword ? `&keyword=${encodeURIComponent(keyword)}` : ""}${includeDeleted ? "&include_deleted=true" : ""}`,
    ),
  createUser: (input: { username: string; display_name: string; password: string; role_codes?: string[] }) =>
    request<UserListResponse["users"][number]>("/users", { method: "POST", body: JSON.stringify(input) }),
  updateUser: (userId: string, input: { display_name?: string; status?: "active" | "disabled" | "locked" }) =>
    request<UserListResponse["users"][number]>(`/users/${encodeURIComponent(userId)}`, { method: "PATCH", body: JSON.stringify(input) }),
  disableUser: (userId: string) =>
    request<void>(`/users/${encodeURIComponent(userId)}/disable`, { method: "POST" }),
  enableUser: (userId: string) =>
    request<void>(`/users/${encodeURIComponent(userId)}/enable`, { method: "POST" }),
  restoreUser: (userId: string) =>
    request<UserListResponse["users"][number]>(`/users/${encodeURIComponent(userId)}/restore`, { method: "POST", body: "{}" }),
  deleteUser: (userId: string) =>
    request<void>(`/users/${encodeURIComponent(userId)}`, { method: "DELETE" }),
  hardDeleteUser: (userId: string) =>
    request<void>(`/users/${encodeURIComponent(userId)}/permanent`, { method: "DELETE" }),
  revokeUserSessions: (userId: string) =>
    request<void>(`/users/${encodeURIComponent(userId)}/sessions/revoke`, { method: "POST", body: "{}" }),
  resetUserPassword: (userId: string, new_password: string) =>
    request<void>(`/users/${encodeURIComponent(userId)}/password`, { method: "POST", body: JSON.stringify({ new_password }) }),
  getUserRoles: (userId: string) => request<{ user_id: string; role_codes: string[] }>(`/users/${encodeURIComponent(userId)}/roles`),
  replaceUserRoles: (userId: string, role_codes: string[]) =>
    request<{ user_id: string; role_codes: string[] }>(`/users/${encodeURIComponent(userId)}/roles`, { method: "PUT", body: JSON.stringify({ role_codes }) }),
  listRoles: () => request<{ items: RbacRole[] }>("/roles"),
  listPermissions: () => request<{ items: RbacPermission[] }>("/permissions"),
  listRolePermissions: (roleCode: string) => request<{ role_code: string; permissions: Record<string, string[]> }>(`/system/roles/${encodeURIComponent(roleCode)}/permissions`),
  replaceRolePermissions: (roleCode: string, permission_codes: string[], scopes: Record<string, string[]>) =>
    request<void>(`/system/roles/${encodeURIComponent(roleCode)}/permissions`, { method: "PUT", body: JSON.stringify({ permission_codes, scopes }) }),
  listVisibleMenus: () => request<{ items: SystemMenu[] }>("/system/menus/visible"),
  listAuthorizationAudit: (params?: { limit?: number; offset?: number; actorUserId?: string; decision?: string; reasonCode?: string }) => {
    const query = new URLSearchParams();
    if (params?.limit != null) query.set("limit", String(params.limit));
    if (params?.offset != null) query.set("offset", String(params.offset));
    if (params?.actorUserId) query.set("actor_user_id", params.actorUserId);
    if (params?.decision) query.set("decision", params.decision);
    if (params?.reasonCode) query.set("reason_code", params.reasonCode);
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return request<AuthorizationAuditListResponse>(`/audit/authorization${suffix}`);
  },
  getAuthorizationAuditStats: (days = 30) => request<AuthorizationAuditSummary>(`/audit/authorization/stats?days=${days}`),
  // ---------------------------------------------------------------------------
  // Registration (public)
  // ---------------------------------------------------------------------------
  getCaptcha: () =>
    request<{ captcha_id: string; image: string }>("/auth/captcha"),
  register: (data: { email: string; email_code: string; password: string; display_name?: string; captcha_id: string; captcha_code: string }) =>
    request<UserProfile>("/auth/register", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  sendEmailCode: (email: string, captchaId: string, captchaCode: string) =>
    request<{ message: string }>("/auth/email/send", {
      method: "POST",
      body: JSON.stringify({ email, captcha_id: captchaId, captcha_code: captchaCode }),
    }),

  // ---------------------------------------------------------------------------
  // Self-service profile (当前用户)
  // ---------------------------------------------------------------------------
  getCurrentUser: () => request<UserProfile>("/users/me"),
  updateProfile: (data: { display_name: string }) =>
    request<UserProfile>("/users/me", {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  changePassword: (data: { current_password: string; new_password: string }) =>
    request<void>("/users/me/password", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  deleteAccount: (password: string) =>
    request<void>("/users/me", { method: "DELETE", body: JSON.stringify({ password }) }, true, { ignoreAuthExpired: true }),
  verifyPassword: (password: string) =>
    request<void>("/users/me/password/verify", { method: "POST", body: JSON.stringify({ password }) }, true, { ignoreAuthExpired: true }),
};
