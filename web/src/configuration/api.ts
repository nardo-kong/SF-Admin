import { ApiHttpError } from '../api'

export const ALL_COMPONENTS = [
  { id: 'role_settings', label: 'Role Settings' },
  { id: 'group', label: 'Group' },
  { id: 'role_assignment', label: 'Role Assignment' },
] as const

const jsonHeaders = { 'Content-Type': 'application/json' }

function formatApiError(detail: unknown, fallback: string): string {
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object') {
    const d = detail as { message?: string; code?: string }
    if (typeof d.message === 'string' && d.message) return d.message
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
  if (r.status === 204) return {} as T
  return (await r.json()) as T
}

export type ConfigComponent = {
  id: string
  label: string
  description: string
  supported: boolean
  operations: string[]
  coverage_note?: string
}

export type ConfigType = {
  id: string
  label: string
  available: boolean
  coming_soon?: boolean
  components: ConfigComponent[]
  operations: Record<string, boolean>
  scheduling_blocker?: string | null
  cleanup_write_blocker?: string | null
  cleanup_object_types?: { id: string; label: string }[]
}

export type TypesPayload = { types: ConfigType[] }

export type Job = {
  id: string
  status: string
  stage: string | null
  components: string[]
  trigger: string
  schedule_id?: string | null
  progress_done: number
  progress_total: number
  error_code: string | null
  error_message: string | null
  started_at: string | null
  finished_at: string | null
  version_id: string | null
}

export type Version = {
  id: string
  label: string
  sequence: number
  components: string[]
  capture_started_at: string
  capture_finished_at: string | null
  created_by: string | null
  status: string
  checksum: string | null
  trigger?: string | null
  job_id?: string | null
}

export type Schedule = {
  id: string
  name: string
  mode: string
  timezone: string
  next_run_at: string | null
  enabled: number
  status: string
  components: string[]
  recurrence: Record<string, unknown>
  skip_policy: string | null
  missed_count: number
  last_job_id: string | null
  last_run_at?: string | null
}

export type ComparisonSummary = {
  counts: { added: number; removed: number; modified: number; unchanged: number }
  count_unit: string
  not_comparable: { component: string; reason: string }[]
}

export type DiffRow = {
  component: string
  object_id: string
  object_name: string
  field: string
  previous: unknown
  target: unknown
  change_type: string
}

export type CleanupCandidate = {
  object_id: string
  object_name: string
  eligible: boolean
  reasons: string[]
  evidence: Record<string, unknown>
}

export async function fetchTypes(): Promise<TypesPayload> {
  const r = await fetch('/api/configurations/types', { credentials: 'include' })
  return assertOkJson(r, 'Failed to load configuration types')
}

export async function createJob(body: { config_type: string; components: string[] }): Promise<{ id: string; status: string }> {
  const r = await fetch('/api/configurations/jobs', {
    method: 'POST',
    credentials: 'include',
    headers: jsonHeaders,
    body: JSON.stringify(body),
  })
  return assertOkJson(r, 'Failed to start job')
}

export async function listJobs(): Promise<{ items: Job[] }> {
  const r = await fetch('/api/configurations/jobs', { credentials: 'include' })
  return assertOkJson(r, 'Failed to list jobs')
}

export async function getJob(id: string): Promise<Job> {
  const r = await fetch(`/api/configurations/jobs/${encodeURIComponent(id)}`, { credentials: 'include' })
  return assertOkJson(r, 'Failed to load job')
}

export async function listVersions(configType = 'permission'): Promise<{ items: Version[] }> {
  const u = new URL('/api/configurations/versions', window.location.origin)
  u.searchParams.set('config_type', configType)
  const r = await fetch(u.pathname + u.search, { credentials: 'include' })
  return assertOkJson(r, 'Failed to list versions')
}

export function versionDownloadUrl(id: string): string {
  return `/api/configurations/versions/${encodeURIComponent(id)}/download`
}

export type WorkbookSheetInfo = {
  id: string
  title: string
  kind: 'workbook' | 'derived'
  row_count: number
}

export type WorkbookCatalog = {
  version: Version
  sheets: WorkbookSheetInfo[]
}

export type WorkbookSheet = {
  id: string
  title: string
  kind: string
  columns: { key: string; title: string }[]
  rows: Record<string, string>[]
  row_count: number
  note: string | null
  yes_from: number | null
}

export async function fetchWorkbook(versionId: string): Promise<WorkbookCatalog> {
  const r = await fetch(`/api/configurations/versions/${encodeURIComponent(versionId)}/workbook`, {
    credentials: 'include',
  })
  return assertOkJson(r, 'Failed to load workbook')
}

export async function fetchWorkbookSheet(versionId: string, sheetId: string): Promise<WorkbookSheet> {
  const r = await fetch(
    `/api/configurations/versions/${encodeURIComponent(versionId)}/workbook/${encodeURIComponent(sheetId)}`,
    { credentials: 'include' },
  )
  return assertOkJson(r, 'Failed to load sheet')
}

export async function listSchedules(): Promise<{
  items: Schedule[]
  scheduling_available: boolean
  scheduling_blocker: string | null
}> {
  const r = await fetch('/api/configurations/schedules', { credentials: 'include' })
  return assertOkJson(r, 'Failed to list schedules')
}

export async function previewSchedule(body: {
  mode: string
  timezone: string
  recurrence: Record<string, unknown>
}): Promise<{ next_run_at: string | null; skip_policy: string | null }> {
  const r = await fetch('/api/configurations/schedules/preview', {
    method: 'POST',
    credentials: 'include',
    headers: jsonHeaders,
    body: JSON.stringify(body),
  })
  return assertOkJson(r, 'Failed to preview schedule')
}

export async function createSchedule(body: Record<string, unknown>): Promise<Schedule> {
  const r = await fetch('/api/configurations/schedules', {
    method: 'POST',
    credentials: 'include',
    headers: jsonHeaders,
    body: JSON.stringify(body),
  })
  return assertOkJson(r, 'Failed to create schedule')
}

export async function patchSchedule(id: string, body: Record<string, unknown>): Promise<Schedule> {
  const r = await fetch(`/api/configurations/schedules/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    credentials: 'include',
    headers: jsonHeaders,
    body: JSON.stringify(body),
  })
  return assertOkJson(r, 'Failed to update schedule')
}

export async function deleteSchedule(id: string): Promise<void> {
  const r = await fetch(`/api/configurations/schedules/${encodeURIComponent(id)}`, {
    method: 'DELETE',
    credentials: 'include',
  })
  await assertOkJson(r, 'Failed to delete schedule')
}

export async function runSchedule(id: string): Promise<{ id: string }> {
  const r = await fetch(`/api/configurations/schedules/${encodeURIComponent(id)}/run`, {
    method: 'POST',
    credentials: 'include',
  })
  return assertOkJson(r, 'Failed to run schedule')
}

export async function createComparison(body: {
  base_version_id: string
  target_version_id: string
  components: string[]
  user_id?: string
  role_ids?: string[]
}): Promise<{ id: string; summary: ComparisonSummary }> {
  const r = await fetch('/api/configurations/comparisons', {
    method: 'POST',
    credentials: 'include',
    headers: jsonHeaders,
    body: JSON.stringify(body),
  })
  return assertOkJson(r, 'Failed to compare versions')
}

export async function getComparison(id: string): Promise<{
  id: string
  base_version_id: string
  target_version_id: string
  summary: ComparisonSummary
  items: DiffRow[]
  total: number
  user: { user_id: string; roles: { role_id: string; role_name: string; change_type: string }[] } | null
}> {
  const r = await fetch(`/api/configurations/comparisons/${encodeURIComponent(id)}`, {
    credentials: 'include',
  })
  return assertOkJson(r, 'Failed to load comparison')
}

export function comparisonDownloadUrl(id: string): string {
  return `/api/configurations/comparisons/${encodeURIComponent(id)}/download`
}

export async function searchComparisonUsers(
  base: string,
  target: string,
  q: string,
): Promise<{ items: { user_id: string; user_name: string; display_name: string }[] }> {
  const u = new URL('/api/configurations/comparison-users', window.location.origin)
  u.searchParams.set('base_version_id', base)
  u.searchParams.set('target_version_id', target)
  u.searchParams.set('q', q)
  const r = await fetch(u.pathname + u.search, { credentials: 'include' })
  return assertOkJson(r, 'Failed to search users')
}

export async function fetchUserRoles(
  base: string,
  target: string,
  userId: string,
): Promise<{
  user_id: string
  roles: { role_id: string; role_name: string; change_type: string; previous_groups: string[]; target_groups: string[] }[]
  coverage: { previous: string; target: string; limitation: string }
}> {
  const u = new URL('/api/configurations/comparison-user-roles', window.location.origin)
  u.searchParams.set('base_version_id', base)
  u.searchParams.set('target_version_id', target)
  u.searchParams.set('user_id', userId)
  const r = await fetch(u.pathname + u.search, { credentials: 'include' })
  return assertOkJson(r, 'Failed to load user roles')
}

export async function createScan(objectType: string): Promise<{ id: string; status: string }> {
  const r = await fetch('/api/configurations/cleanup/scans', {
    method: 'POST',
    credentials: 'include',
    headers: jsonHeaders,
    body: JSON.stringify({ config_type: 'permission', object_type: objectType }),
  })
  return assertOkJson(r, 'Failed to start scan')
}

export async function getScan(id: string): Promise<{
  id: string
  status: string
  object_type: string
  scanned_at: string | null
  expires_at: string | null
  writes_enabled: boolean
  candidates?: CleanupCandidate[]
  excluded_count?: number
  excluded_reason_counts?: Record<string, number>
  notes?: string[]
  coverage?: string
  error?: string
}> {
  const r = await fetch(`/api/configurations/cleanup/scans/${encodeURIComponent(id)}`, {
    credentials: 'include',
  })
  return assertOkJson(r, 'Failed to load scan')
}

export async function runDeletions(body: {
  scan_id: string
  object_ids: string[]
  confirmation: string
}): Promise<{ id: string; items: { object_id: string; status: string; error?: string }[] }> {
  const r = await fetch('/api/configurations/cleanup/deletions', {
    method: 'POST',
    credentials: 'include',
    headers: jsonHeaders,
    body: JSON.stringify(body),
  })
  return assertOkJson(r, 'Delete failed')
}

export async function listCleanupHistory(): Promise<{
  items: {
    id: string
    object_id: string
    object_name: string
    object_type: string
    status: string
    actor: string
    deleted_at: string
    restore_supported: boolean
    error: string | null
  }[]
  writes_enabled: boolean
}> {
  const r = await fetch('/api/configurations/cleanup/history', { credentials: 'include' })
  return assertOkJson(r, 'Failed to load history')
}

export async function restoreHistoryItem(id: string): Promise<{ new_id: string; note: string }> {
  const r = await fetch(`/api/configurations/cleanup/history/${encodeURIComponent(id)}/restore`, {
    method: 'POST',
    credentials: 'include',
    headers: jsonHeaders,
    body: JSON.stringify({ confirmation: 'RESTORE' }),
  })
  return assertOkJson(r, 'Restore failed')
}
