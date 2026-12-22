const jsonHeaders = { 'Content-Type': 'application/json' }

/** Thrown when the API returns an error status (e.g. 401 session lost). */
export class ApiHttpError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiHttpError'
    this.status = status
  }
}

function formatApiError(detail: unknown, fallback: string): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail))
    return detail
      .map((x: { msg?: string }) => (typeof x?.msg === 'string' ? x.msg : JSON.stringify(x)))
      .join('; ')
  if (detail && typeof detail === 'object') {
    const d = detail as { message?: string; code?: string; msg?: string }
    if (typeof d.message === 'string' && d.message) return d.message
    if (typeof d.msg === 'string' && d.msg) return d.msg
  }
  return fallback
}

async function assertOkJson<T>(r: Response, fallback: string): Promise<T> {
  if (r.status === 401) {
    const err = (await r.json().catch(() => ({}))) as { detail?: unknown }
    throw new ApiHttpError(401, formatApiError(err.detail, 'Not authenticated'))
  }
  if (!r.ok) {
    const err = (await r.json().catch(() => ({}))) as { detail?: unknown }
    throw new ApiHttpError(r.status, formatApiError(err.detail, fallback))
  }
  return (await r.json()) as T
}

export type ChatMessage = {
  role: string
  content: string
  at: string
  meta?: {
    export?: {
      json: string
      excel: string
      row_count: number
      digest?: string | null
      audit?: string | null
    }
  } | null
}

export type WorkplaceExportItem = {
  json: string
  kind: string
  digest: string | null
  audit: string | null
  sizeBytes: number
}

export type SessionListItem = {
  id: string
  title: string
  updated_at: string
}

export async function authDefaults(): Promise<{ oauth_configured: boolean }> {
  const r = await fetch('/api/auth/defaults')
  if (!r.ok) throw new Error('Failed to load defaults')
  return r.json()
}

export type AuthMe = {
  authenticated: boolean
  username?: string
}

export async function authMe(): Promise<AuthMe> {
  const r = await fetch('/api/auth/me', { credentials: 'include' })
  if (!r.ok) return { authenticated: false }
  const d = (await r.json()) as AuthMe
  return {
    authenticated: Boolean(d.authenticated),
    username: typeof d.username === 'string' ? d.username : undefined,
  }
}

export type LlmInfo = {
  origin: string
  model: string
  /** Present when a distinct failover model is configured. */
  fallback_model?: string
}

/** OpenAI-compatible LLM host + model from server config (after login). */
export async function fetchLlmInfo(): Promise<LlmInfo> {
  const r = await fetch('/api/llm/info', { credentials: 'include' })
  return assertOkJson<LlmInfo>(r, 'LLM info failed')
}

export async function login(body: {
  username: string
  password: string
}): Promise<{ username: string }> {
  const r = await fetch('/api/auth/login', {
    method: 'POST',
    credentials: 'include',
    headers: jsonHeaders,
    body: JSON.stringify({
      username: body.username,
      password: body.password,
    }),
  })
  if (!r.ok) {
    const err = (await r.json().catch(() => ({}))) as { detail?: unknown }
    throw new Error(formatApiError(err.detail, r.statusText))
  }
  const d = (await r.json().catch(() => ({}))) as { username?: string }
  return { username: d.username || body.username }
}

export async function logout(): Promise<void> {
  await fetch('/api/auth/logout', { method: 'POST', credentials: 'include' })
}

export async function listSessions(): Promise<SessionListItem[]> {
  const r = await fetch('/api/sessions', { credentials: 'include' })
  return assertOkJson<SessionListItem[]>(r, 'Sessions list failed')
}

export async function createSession(): Promise<string> {
  const r = await fetch('/api/sessions', {
    method: 'POST',
    credentials: 'include',
  })
  const d = await assertOkJson<{ id: string }>(r, 'Create session failed')
  return d.id
}

export async function getSession(
  id: string,
): Promise<{ meta: Record<string, unknown>; messages: ChatMessage[] }> {
  const r = await fetch(`/api/sessions/${id}`, { credentials: 'include' })
  return assertOkJson(r, 'Load session failed')
}

export type JobProgress = {
  phase: string
  done: number
  total: number
  error_count: number
  percent: number | null
  detail: string | null
}

export async function fetchJobProgress(sessionId: string): Promise<JobProgress> {
  const r = await fetch(`/api/sessions/${sessionId}/job-progress`, {
    credentials: 'include',
  })
  return assertOkJson<JobProgress>(r, 'Progress failed')
}

/** Persist a “user stopped” note and return the full message list. */
export async function recordRequestStopped(sessionId: string): Promise<ChatMessage[]> {
  const r = await fetch(`/api/sessions/${sessionId}/stopped`, {
    method: 'POST',
    credentials: 'include',
  })
  const d = await assertOkJson<{ messages: ChatMessage[] }>(r, 'Could not record stop')
  return d.messages
}

export async function deleteSession(sessionId: string): Promise<void> {
  const r = await fetch(`/api/sessions/${sessionId}`, {
    method: 'DELETE',
    credentials: 'include',
  })
  await assertOkJson<{ status: string }>(r, 'Delete session failed')
}

export type SendMessageOptions = {
  signal?: AbortSignal
  /** When set, the model is grounded on this workplace JSON basename. Omit for auto (latest). */
  active_export?: { kind?: string | null; json_basename?: string | null }
  /** Required for chat-triggered permission group extract (option 1 / “extract …”). */
  allow_live_sf?: boolean
}

export async function sendMessage(
  sessionId: string,
  content: string,
  options?: SendMessageOptions,
): Promise<ChatMessage[]> {
  const body: Record<string, unknown> = {
    content,
    allow_live_sf: Boolean(options?.allow_live_sf),
  }
  if (options?.active_export && options.active_export.json_basename) {
    body.active_export = {
      json_basename: options.active_export.json_basename,
      kind: options.active_export.kind ?? null,
    }
  }
  const r = await fetch(`/api/sessions/${sessionId}/messages`, {
    method: 'POST',
    credentials: 'include',
    headers: jsonHeaders,
    body: JSON.stringify(body),
    signal: options?.signal,
  })
  const d = await assertOkJson<{ messages: ChatMessage[] }>(r, r.statusText)
  return d.messages
}

export async function listWorkplaceExports(): Promise<WorkplaceExportItem[]> {
  const r = await fetch('/api/workplace/exports', { credentials: 'include' })
  const d = await assertOkJson<{ exports: WorkplaceExportItem[] }>(r, 'List exports failed')
  return d.exports
}

export function excelDownloadUrl(filename: string): string {
  return `/api/export/excel?name=${encodeURIComponent(filename)}`
}

export function jsonDownloadUrl(filename: string): string {
  return `/api/export/json?name=${encodeURIComponent(filename)}`
}

/** Load a permission export JSON from the workplace (same auth as downloads). */
export async function fetchExportJson(filename: string): Promise<unknown> {
  const r = await fetch(jsonDownloadUrl(filename), { credentials: 'include' })
  return assertOkJson<unknown>(r, 'Failed to load export JSON')
}

export type PermissionGroupExportResponse = {
  json: string
  excel: string
  digest?: string | null
  audit?: string | null
  row_count: number
  exportedAt: string | null
}

/** Long-running: polls job-progress on the client while this request runs. */
export async function runPermissionGroupExport(
  sessionId: string,
  options?: { signal?: AbortSignal },
): Promise<PermissionGroupExportResponse> {
  const r = await fetch(`/api/sessions/${sessionId}/export/permission-groups`, {
    method: 'POST',
    credentials: 'include',
    signal: options?.signal,
  })
  return assertOkJson<PermissionGroupExportResponse>(r, 'Permission group export failed')
}

export type RbpMatrixExportResponse = {
  json: string
  excel: string
  digest?: string | null
  audit?: string | null
  row_count: number
  exportedAt: string | null
}

export async function runRbpMatrixExport(
  sessionId: string,
  options?: { signal?: AbortSignal },
): Promise<RbpMatrixExportResponse> {
  const r = await fetch(`/api/sessions/${sessionId}/export/rbp-role-matrix`, {
    method: 'POST',
    credentials: 'include',
    signal: options?.signal,
  })
  return assertOkJson<RbpMatrixExportResponse>(r, 'Role permission matrix export failed')
}
