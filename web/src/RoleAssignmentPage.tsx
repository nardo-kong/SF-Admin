import { useEffect, useMemo, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import {
  ApiHttpError,
  fetchExportJson,
  fetchJobProgress,
  runRbpMatrixExport,
  type JobProgress,
} from './api'
import { ExcelLikeDataTable } from './ExcelLikeDataTable'
import { RoleMatrixDataTable } from './RoleMatrixDataTable'
import { rowsFromRbpMatrixJson } from './rbpMatrixJson'
import { saveRoleMatrixCache, type RoleMatrixCache } from './roleMatrixCache'
import { downloadTableCsv, downloadTableXlsx, mapRowYesToCheckmark } from './tableExport'
import { IconHintButton } from './ui/iconHintButton'
import type { DtColumn } from './workbookSheetColumns'

function IconArrowPath({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <path d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
    </svg>
  )
}

function IconArrowDownTray({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <path d="M3 16.5v2.25A2.25 2.25 0 005.25 21h13.5A2.25 2.25 0 0021 18.75V16.5M16.5 12L12 16.5m0 0L7.5 12m4.5 4.5V3" />
    </svg>
  )
}

function IconStopSquare({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <path d="M5.25 7.5A2.25 2.25 0 017.5 5.25h9a2.25 2.25 0 012.25 2.25v9a2.25 2.25 0 01-2.25 2.25h-9a2.25 2.25 0 01-2.25-2.25v-9z" />
    </svg>
  )
}

function exportFilenameBase(snapshot: { retrievedAt: string } | null): string {
  const d = snapshot?.retrievedAt ? new Date(snapshot.retrievedAt) : new Date()
  const stamp = d.toISOString().slice(0, 19).replace(/[:-]/g, '').replace('T', '_')
  return `role_permission_matrix_${stamp}`
}

function rbpProgressLines(jp: JobProgress | null): { title: string; sub: string } {
  if (!jp || jp.phase === 'idle') {
    return {
      title: 'Connecting to SuccessFactors',
      sub: 'Starting role permission export…',
    }
  }
  if (jp.phase === 'listing') {
    return {
      title: 'Preparing export',
      sub: jp.detail ?? 'Discovering permission roles…',
    }
  }
  if (jp.phase === 'export' && jp.total > 0) {
    const err = jp.error_count > 0 ? ` · ${jp.error_count} errors` : ''
    const unit = jp.total === 1 ? 'role' : 'roles'
    return {
      title: 'Loading permission list',
      sub: `${jp.done} / ${jp.total} ${unit} (${jp.percent ?? 0}% complete)${err}`,
    }
  }
  if (jp.phase === 'export') {
    return { title: 'Exporting', sub: 'Fetching role permission lists…' }
  }
  return { title: 'Working', sub: jp.detail ?? '…' }
}

const CONFIRM_MSG =
  'This loads role permissions from SuccessFactors (RBPRole / PermissionRole OData). Rows are permission lines (Type, Section, Permission, Granted, View, …) like the Role sheet in Permission Setting.xlsx.\n\n' +
  'The server exports all permission roles by default (sorted by name). You can set SF_RBP_MAX_ROLES on the API host to limit how many roles are loaded, or SF_RBP_ROLE_FILTER for a name substring filter. The table will be cleared first.\n\n' +
  'Proceed?'

const CONFIRM_CANCEL_MSG =
  'Stop the in-progress export?\n\n' +
  'The browser will cancel waiting for the response. A long export may still run on the server—you can reload again later.'

function isAbortError(e: unknown): boolean {
  return (
    (e instanceof DOMException && e.name === 'AbortError') ||
    (e instanceof Error && e.name === 'AbortError')
  )
}

const PLACEHOLDER_COLUMNS: DtColumn[] = [
  { data: 'type', title: 'Type' },
  { data: 'section', title: 'Section' },
  { data: 'permission', title: 'Permission' },
]

function includePermissionTypeRow(row: Record<string, string>): boolean {
  const t = String(row.type ?? '').trim().toLowerCase()
  return t.includes('user') || t.includes('administrator')
}

type Props = {
  sessionId: string | null
  roleMatrixSnapshot: RoleMatrixCache | null
  setRoleMatrixSnapshot: Dispatch<SetStateAction<RoleMatrixCache | null>>
  onLogout: () => void
  mainNavOpen: boolean
}

export function RoleAssignmentPage({
  sessionId,
  roleMatrixSnapshot,
  setRoleMatrixSnapshot,
  onLogout,
  mainNavOpen,
}: Props) {
  const [exportBusy, setExportBusy] = useState(false)
  const [exportProgress, setExportProgress] = useState<JobProgress | null>(null)
  const [exportError, setExportError] = useState<string | null>(null)
  const pollRef = useRef<number | null>(null)
  const exportMenuRef = useRef<HTMLDivElement | null>(null)
  const [exportMenuOpen, setExportMenuOpen] = useState(false)
  const [showUserAdminOnly, setShowUserAdminOnly] = useState(true)
  const [selectedRoleName, setSelectedRoleName] = useState('')
  const [roleSearch, setRoleSearch] = useState('')
  const exportAbortRef = useRef<AbortController | null>(null)
  const previousExportRef = useRef<{ snapshot: RoleMatrixCache | null } | null>(null)

  useEffect(() => {
    return () => {
      if (pollRef.current != null) window.clearInterval(pollRef.current)
    }
  }, [])

  useEffect(() => {
    if (!exportBusy || !sessionId) {
      setExportProgress(null)
      return
    }
    const tick = () => {
      void fetchJobProgress(sessionId)
        .then(setExportProgress)
        .catch((e) => {
          if (e instanceof ApiHttpError && e.status === 401) onLogout()
        })
    }
    tick()
    pollRef.current = window.setInterval(tick, 650)
    return () => {
      if (pollRef.current != null) {
        window.clearInterval(pollRef.current)
        pollRef.current = null
      }
    }
  }, [exportBusy, sessionId, onLogout])

  useEffect(() => {
    if (!exportMenuOpen) return
    const close = () => setExportMenuOpen(false)
    const onDocMouseDown = (e: MouseEvent) => {
      if (exportMenuRef.current?.contains(e.target as Node)) return
      close()
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close()
    }
    document.addEventListener('mousedown', onDocMouseDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onDocMouseDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [exportMenuOpen])

  useEffect(() => {
    if (exportBusy) setExportMenuOpen(false)
  }, [exportBusy])

  useEffect(() => {
    if ((roleMatrixSnapshot?.rows ?? []).length === 0) setExportMenuOpen(false)
  }, [roleMatrixSnapshot])

  useEffect(() => {
    const blocks = roleMatrixSnapshot?.roleMatrices
    if (blocks && blocks.length > 0) {
      setSelectedRoleName((prev) =>
        blocks.some((b) => b.roleName === prev) ? prev : blocks[0].roleName,
      )
    } else {
      setSelectedRoleName('')
    }
    setRoleSearch('')
  }, [roleMatrixSnapshot?.jsonFile, roleMatrixSnapshot?.roleMatrices])

  const lines = rbpProgressLines(exportProgress)

  const onLoadOrRefresh = () => {
    if (!sessionId) {
      window.alert('No chat session is available. Open the assistant and try again.')
      return
    }
    if (exportBusy) return
    if (!window.confirm(CONFIRM_MSG)) return

    previousExportRef.current = { snapshot: roleMatrixSnapshot }
    setRoleMatrixSnapshot(null)
    setExportError(null)
    setExportBusy(true)
    exportAbortRef.current?.abort()
    const ac = new AbortController()
    exportAbortRef.current = ac

    void (async () => {
      try {
        const res = await runRbpMatrixExport(sessionId, { signal: ac.signal })
        const raw = await fetchExportJson(res.json)
        const {
          columns,
          rows,
          exportedAt,
          layoutVersion,
          roleFilter,
          roleNames,
          diagnostics,
          roleExportCap,
          roleMatrices,
        } = rowsFromRbpMatrixJson(raw)
        const retrievedAt =
          typeof exportedAt === 'string' && exportedAt ? exportedAt : new Date().toISOString()
        const rec: RoleMatrixCache = {
          jsonFile: res.json,
          retrievedAt,
          columns,
          rows,
          layoutVersion: layoutVersion ?? undefined,
          roleFilter: roleFilter ?? undefined,
          roleNames: roleNames ?? undefined,
          diagnostics: diagnostics ?? undefined,
          roleExportCap: roleExportCap ?? undefined,
          roleMatrices: roleMatrices ?? undefined,
        }
        await saveRoleMatrixCache(rec)
        setRoleMatrixSnapshot(rec)
      } catch (e) {
        if (isAbortError(e)) {
          const prev = previousExportRef.current
          if (prev) setRoleMatrixSnapshot(prev.snapshot)
          setExportError(null)
          return
        }
        if (e instanceof ApiHttpError && e.status === 401) {
          onLogout()
          return
        }
        const msg = e instanceof Error ? e.message : 'Export failed'
        setExportError(msg)
        window.alert(`Export failed:\n\n${msg}`)
      } finally {
        exportAbortRef.current = null
        previousExportRef.current = null
        setExportBusy(false)
        setExportProgress(null)
      }
    })()
  }

  const onCancelExport = () => {
    if (!exportBusy) return
    if (!window.confirm(CONFIRM_CANCEL_MSG)) return
    exportAbortRef.current?.abort()
  }

  const roleBlocks = roleMatrixSnapshot?.roleMatrices

  const rawRowsForTable = useMemo(() => {
    const blocks = roleMatrixSnapshot?.roleMatrices
    if (blocks && blocks.length > 0) {
      const b =
        blocks.find((x) => x.roleName === selectedRoleName) ?? blocks[0]
      return b?.rows ?? []
    }
    return roleMatrixSnapshot?.rows ?? []
  }, [roleMatrixSnapshot?.roleMatrices, roleMatrixSnapshot?.rows, selectedRoleName])

  const showRolePicker = !!roleBlocks && roleBlocks.length > 1

  const filteredRoleBlocks = useMemo(() => {
    if (!roleBlocks?.length) return []
    const q = roleSearch.trim().toLowerCase()
    if (!q) return roleBlocks
    return roleBlocks.filter((b) => b.roleName.toLowerCase().includes(q))
  }, [roleBlocks, roleSearch])

  useEffect(() => {
    if (!roleBlocks?.length || !filteredRoleBlocks.length) return
    if (!filteredRoleBlocks.some((b) => b.roleName === selectedRoleName)) {
      setSelectedRoleName(filteredRoleBlocks[0].roleName)
    }
  }, [filteredRoleBlocks, roleBlocks, selectedRoleName])

  const selectedRoleBlock = useMemo(() => {
    if (!roleBlocks?.length || !selectedRoleName) return null
    return roleBlocks.find((b) => b.roleName === selectedRoleName) ?? null
  }, [roleBlocks, selectedRoleName])

  const tableRows = useMemo(
    () =>
      showUserAdminOnly
        ? rawRowsForTable.filter(includePermissionTypeRow)
        : rawRowsForTable,
    [rawRowsForTable, showUserAdminOnly],
  )
  const dtColumns = useMemo((): DtColumn[] => {
    if (roleMatrixSnapshot && roleMatrixSnapshot.columns.length > 0) {
      return roleMatrixSnapshot.columns.map((c) => ({ data: c.key, title: c.title }))
    }
    return PLACEHOLDER_COLUMNS
  }, [roleMatrixSnapshot])

  const useRoleMatrixTable =
    roleMatrixSnapshot?.layoutVersion === 2 &&
    roleMatrixSnapshot.columns.length >= 3

  const useYesCheckmarks =
    roleMatrixSnapshot?.layoutVersion === 3 && dtColumns.length > 3

  const statusLines = useMemo(() => {
    if (exportBusy) {
      return { line1: `${lines.title} — ${lines.sub}`, line2: null as string | null }
    }
    if (!roleMatrixSnapshot) {
      return {
        line1: 'No data loaded. Use Reload — the server exports all roles by default (may take a while).',
        line2: null as string | null,
      }
    }
    const when = new Date(roleMatrixSnapshot.retrievedAt).toLocaleString()
    const shownN = tableRows.length
    const totalN = rawRowsForTable.length
    const rowsBit =
      shownN === totalN
        ? `${shownN} permission rows`
        : `${shownN} permission rows shown (${totalN} total)`
    const line1 = `Last retrieval: ${when} · ${rowsBit}`
    const roles = roleMatrixSnapshot.roleNames
    const roleBit =
      roles?.length === 1
        ? `role: ${roles[0]}`
        : roles && roles.length > 1
          ? `${roles.length} roles`
          : null
    const filterBit =
      (roleMatrixSnapshot.layoutVersion === 2 || roleMatrixSnapshot.layoutVersion === 3) &&
      roleMatrixSnapshot.roleFilter
        ? `filter: ${roleMatrixSnapshot.roleFilter}`
        : null
    const capBit =
      (roleMatrixSnapshot.layoutVersion === 2 || roleMatrixSnapshot.layoutVersion === 3) &&
      roleMatrixSnapshot.roleExportCap != null
        ? `max roles: ${roleMatrixSnapshot.roleExportCap}`
        : null
    const typeFilterBit = showUserAdminOnly ? 'table: User & Administrator types only' : 'table: all permission types'
    const metaBits = [roleBit, filterBit, capBit, typeFilterBit].filter(Boolean).join(' · ')
    const line2 = `${metaBits} · ${roleMatrixSnapshot.jsonFile}`
    return { line1, line2 }
  }, [
    exportBusy,
    lines.sub,
    lines.title,
    rawRowsForTable.length,
    roleMatrixSnapshot,
    showUserAdminOnly,
    tableRows.length,
  ])

  const exportRows = useMemo(
    () => tableRows.map((r) => mapRowYesToCheckmark(r)),
    [tableRows],
  )

  const hasTableData = tableRows.length > 0
  const fileBase = exportFilenameBase(roleMatrixSnapshot)
  const padLMain =
    mainNavOpen ? 'pl-6' : 'pl-14 sm:pl-16 md:pl-[3.75rem]'

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header
        className={`shrink-0 space-y-3 border-b border-zinc-800 py-3 pr-14 md:pr-20 ${padLMain}`}
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1 space-y-1">
            <h1 className="text-sm font-medium text-zinc-200">Role Settings</h1>
            <p className="text-xs text-zinc-500">{statusLines.line1}</p>
            {statusLines.line2 ? (
              <p className="break-all text-xs text-zinc-500">{statusLines.line2}</p>
            ) : null}
            {roleMatrixSnapshot && rawRowsForTable.length > 0 ? (
              <label className="flex cursor-pointer items-center gap-2 text-xs text-zinc-400">
                <input
                  type="checkbox"
                  className="rounded border-zinc-600 bg-zinc-900 text-violet-500 focus:ring-violet-500/40"
                  checked={showUserAdminOnly}
                  onChange={(e) => setShowUserAdminOnly(e.target.checked)}
                />
                <span>Show User &amp; Administrator types only</span>
              </label>
            ) : null}
            {roleMatrixSnapshot && tableRows.length === 0 ? (
              <div className="mt-2 space-y-2 text-xs text-amber-500/90" role="status">
                {roleMatrixSnapshot.rows.length === 0 ? (
                  <p>
                    Last export has no permission lines (empty{' '}
                    <code className="text-amber-400/90">rows</code> in the JSON). Use Reload after the API is
                    updated. The integration user usually needs permission to read RBP OData entities (e.g. Manage
                    Role-Based Permission Access).
                  </p>
                ) : (
                  <p>
                    Loaded rows exist, but none match the current table view
                    {showUserAdminOnly ? (
                      <>
                        {' '}
                        (<code className="text-amber-400/90">Type</code> contains User or Administrator). Turn off
                        &quot;Show User &amp; Administrator types only&quot; to list all types.
                      </>
                    ) : (
                      '.'
                    )}{' '}
                    The export JSON is unchanged.
                  </p>
                )}
                {roleMatrixSnapshot.rows.length === 0 && roleMatrixSnapshot.diagnostics ? (
                  <pre className="max-h-48 overflow-auto rounded border border-amber-500/30 bg-zinc-950/80 p-2 text-[11px] leading-snug text-amber-200/90">
                    {JSON.stringify(roleMatrixSnapshot.diagnostics, null, 2)}
                  </pre>
                ) : null}
              </div>
            ) : null}
          </div>
          <div className="flex shrink-0 flex-wrap items-center justify-end gap-1.5">
            {exportBusy ? (
              <IconHintButton
                tone="danger"
                title="Stop export — cancel loading from SuccessFactors (asks for confirmation first)."
                onClick={() => onCancelExport()}
              >
                <IconStopSquare />
              </IconHintButton>
            ) : (
              <>
                {hasTableData ? (
                  <div className="relative" ref={exportMenuRef}>
                    <IconHintButton
                      id="role-export-menu-button"
                      title="Download table — open menu to choose Excel (.xlsx) or CSV."
                      aria-label="Download table — choose format"
                      aria-haspopup="menu"
                      aria-expanded={exportMenuOpen}
                      onClick={() => setExportMenuOpen((o) => !o)}
                    >
                      <IconArrowDownTray />
                    </IconHintButton>
                    {exportMenuOpen ? (
                      <div
                        id="role-export-menu"
                        role="menu"
                        aria-labelledby="role-export-menu-button"
                        className="absolute right-0 top-[calc(100%+0.25rem)] z-50 min-w-[11rem] rounded-lg border border-zinc-600 bg-zinc-900 py-1 shadow-xl ring-1 ring-black/40"
                      >
                        <button
                          type="button"
                          role="menuitem"
                          className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs text-zinc-200 hover:bg-zinc-800"
                          onClick={() => {
                            setExportMenuOpen(false)
                            void downloadTableXlsx(dtColumns, exportRows, fileBase, 'Role')
                          }}
                        >
                          <span className="font-medium text-zinc-100">Excel</span>
                          <span className="text-zinc-500">.xlsx</span>
                        </button>
                        <button
                          type="button"
                          role="menuitem"
                          className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs text-zinc-200 hover:bg-zinc-800"
                          onClick={() => {
                            setExportMenuOpen(false)
                            downloadTableCsv(dtColumns, exportRows, fileBase)
                          }}
                        >
                          <span className="font-medium text-zinc-100">CSV</span>
                          <span className="text-zinc-500">UTF-8, BOM</span>
                        </button>
                      </div>
                    ) : null}
                  </div>
                ) : null}
                <IconHintButton
                  title="Reload role permissions from SuccessFactors (all roles by default; optional SF_RBP_MAX_ROLES / SF_RBP_ROLE_FILTER on server)."
                  disabled={!sessionId}
                  onClick={() => onLoadOrRefresh()}
                >
                  <IconArrowPath />
                </IconHintButton>
              </>
            )}
          </div>
        </div>
        {exportBusy ? (
          <div
            className="h-1 w-full overflow-hidden rounded-full bg-zinc-800"
            role="progressbar"
            aria-valuenow={
              exportProgress?.percent != null && exportProgress.total > 0
                ? exportProgress.percent
                : undefined
            }
            aria-label="Export progress"
          >
            {exportProgress?.percent != null && exportProgress.total > 0 ? (
              <div
                className="h-full bg-violet-500 transition-[width] duration-300 ease-out"
                style={{ width: `${exportProgress.percent}%` }}
              />
            ) : (
              <div className="chat-progress-indeterminate h-full w-2/5 rounded-full bg-violet-500/90" />
            )}
          </div>
        ) : null}
        {exportError && !exportBusy ? (
          <p className="text-xs text-red-400" role="alert">
            {exportError}
          </p>
        ) : null}
      </header>
      <div className={`min-h-0 flex-1 overflow-auto py-6 pr-6 ${padLMain}`}>
        {showRolePicker ? (
          <div className="mb-3 flex min-w-0 flex-wrap items-end gap-2">
            <label className="flex min-w-[10rem] max-w-md flex-1 flex-col gap-0.5 text-xs text-zinc-400">
              <span>Search roles</span>
              <input
                type="search"
                value={roleSearch}
                onChange={(e) => setRoleSearch(e.target.value)}
                placeholder="Type to filter the list…"
                className="rounded-md border border-zinc-600 bg-zinc-900 px-2 py-1.5 text-sm text-zinc-100 placeholder:text-zinc-600 focus:border-violet-500/60 focus:outline-none focus:ring-1 focus:ring-violet-500/40"
                aria-label="Filter permission roles"
              />
            </label>
            <label className="flex min-w-[12rem] flex-1 flex-col gap-0.5 text-xs text-zinc-400">
              <span>Permission role</span>
              <select
                value={
                  filteredRoleBlocks.some((b) => b.roleName === selectedRoleName)
                    ? selectedRoleName
                    : filteredRoleBlocks[0]?.roleName ?? ''
                }
                onChange={(e) => setSelectedRoleName(e.target.value)}
                className="rounded-md border border-zinc-600 bg-zinc-900 px-2 py-1.5 text-sm text-zinc-100 focus:border-violet-500/60 focus:outline-none focus:ring-1 focus:ring-violet-500/40"
                aria-label="Select permission role to display"
              >
                {filteredRoleBlocks.length === 0 ? (
                  <option value="">No matching roles</option>
                ) : (
                  filteredRoleBlocks.map((b) => (
                    <option key={b.roleName} value={b.roleName}>
                      {b.roleName}
                      {b.error ? ' (load error)' : ''}
                    </option>
                  ))
                )}
              </select>
            </label>
          </div>
        ) : null}
        {selectedRoleBlock?.error ? (
          <p className="mb-2 text-xs text-amber-500/95" role="status">
            Permissions for this role could not be loaded: {selectedRoleBlock.error}
          </p>
        ) : null}
        {useRoleMatrixTable && roleMatrixSnapshot ? (
          <RoleMatrixDataTable
            id="dt-role-assignment"
            columns={roleMatrixSnapshot.columns}
            data={tableRows}
            pageLength={25}
          />
        ) : (
          <ExcelLikeDataTable
            id="dt-role-assignment"
            columns={dtColumns}
            data={tableRows}
            pageLength={25}
            yesCheckmarkMinColumnIndex={useYesCheckmarks ? 3 : undefined}
          />
        )}
      </div>
    </div>
  )
}
