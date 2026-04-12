import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import {
  ApiHttpError,
  fetchExportJson,
  fetchJobProgress,
  runPermissionGroupExport,
  type JobProgress,
} from './api'
import { ExcelLikeDataTable } from './ExcelLikeDataTable'
import { saveGroupTableCache, type GroupTableCache } from './groupTableCache'
import {
  exportOrderingKeyFromFilename,
  rowsFromPermissionExportJson,
} from './permissionExportJson'
import { downloadTableCsv, downloadTableXlsx } from './tableExport'
import { IconHintButton } from './ui/iconHintButton'
import { GROUP_DT_COLUMNS } from './workbookSheetColumns'

const EMPTY_GROUP_ROWS: Record<string, string>[] = []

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
  return `permission_groups_${stamp}`
}

function exportProgressLines(jp: JobProgress | null): { title: string; sub: string } {
  if (!jp || jp.phase === 'idle') {
    return {
      title: 'Connecting to SuccessFactors',
      sub: 'Starting permission group export…',
    }
  }
  if (jp.phase === 'listing') {
    return {
      title: 'Preparing export',
      sub: jp.detail ?? 'Loading permission group list…',
    }
  }
  if (jp.phase === 'export' && jp.total > 0) {
    const err = jp.error_count > 0 ? ` · ${jp.error_count} group errors` : ''
    return {
      title: 'Exporting permission groups',
      sub: `${jp.done} / ${jp.total} processed (${jp.percent ?? 0}% complete)${err}`,
    }
  }
  if (jp.phase === 'export') {
    return { title: 'Exporting', sub: 'Starting parallel fetch…' }
  }
  return { title: 'Working', sub: jp.detail ?? '…' }
}

const CONFIRM_MSG =
  'Loading permission groups from SuccessFactors usually takes several minutes (large tenants can take longer).\n\n' +
  'The table will be cleared first, then filled with fresh data when the export finishes.\n\n' +
  'Do you want to proceed?'

const CONFIRM_CANCEL_MSG =
  'Stop the in-progress export?\n\n' +
  'The browser will cancel waiting for the response. A long SuccessFactors export may still run on the server—you can use Load / refresh again later if you need the latest data.'

function isAbortError(e: unknown): boolean {
  return (
    (e instanceof DOMException && e.name === 'AbortError') ||
    (e instanceof Error && e.name === 'AbortError')
  )
}

type Props = {
  sessionId: string | null
  groupSnapshot: GroupTableCache | null
  setGroupSnapshot: Dispatch<SetStateAction<GroupTableCache | null>>
  exportSyncRef: { current: { json: string; key: string } }
  suppressExportMessageSyncRef: { current: boolean }
  onLogout: () => void
  /** When false, main column is full-width under the fixed nav toggle — extra left inset avoids overlap. */
  mainNavOpen: boolean
}

export function GroupPermissionPage({
  sessionId,
  groupSnapshot,
  setGroupSnapshot,
  exportSyncRef,
  suppressExportMessageSyncRef,
  onLogout,
  mainNavOpen,
}: Props) {
  const [exportBusy, setExportBusy] = useState(false)
  const [exportProgress, setExportProgress] = useState<JobProgress | null>(null)
  const [exportError, setExportError] = useState<string | null>(null)
  const pollRef = useRef<number | null>(null)
  const exportMenuRef = useRef<HTMLDivElement | null>(null)
  const [exportMenuOpen, setExportMenuOpen] = useState(false)
  const exportAbortRef = useRef<AbortController | null>(null)
  const previousExportRef = useRef<{
    snapshot: GroupTableCache | null
    sync: { json: string; key: string }
  } | null>(null)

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
    if ((groupSnapshot?.rows ?? EMPTY_GROUP_ROWS).length === 0) setExportMenuOpen(false)
  }, [groupSnapshot])

  const lines = exportProgressLines(exportProgress)

  const onLoadOrRefresh = () => {
    if (!sessionId) {
      window.alert('No chat session is available. Open the assistant and try again.')
      return
    }
    if (exportBusy) return
    if (!window.confirm(CONFIRM_MSG)) return

    suppressExportMessageSyncRef.current = true
    previousExportRef.current = {
      snapshot: groupSnapshot,
      sync: { ...exportSyncRef.current },
    }
    setGroupSnapshot(null)
    exportSyncRef.current = { json: '', key: '' }
    setExportError(null)
    setExportBusy(true)
    exportAbortRef.current?.abort()
    const ac = new AbortController()
    exportAbortRef.current = ac

    void (async () => {
      try {
        const res = await runPermissionGroupExport(sessionId, { signal: ac.signal })
        const raw = await fetchExportJson(res.json)
        const { rows, exportedAt } = rowsFromPermissionExportJson(raw)
        const retrievedAt =
          typeof exportedAt === 'string' && exportedAt ? exportedAt : new Date().toISOString()
        const rec: GroupTableCache = { jsonFile: res.json, retrievedAt, rows }
        await saveGroupTableCache(rec)
        exportSyncRef.current = {
          json: res.json,
          key: exportOrderingKeyFromFilename(res.json),
        }
        setGroupSnapshot(rec)
      } catch (e) {
        if (isAbortError(e)) {
          const prev = previousExportRef.current
          if (prev) {
            setGroupSnapshot(prev.snapshot)
            exportSyncRef.current = { ...prev.sync }
          }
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
        suppressExportMessageSyncRef.current = false
      }
    })()
  }

  const onCancelExport = () => {
    if (!exportBusy) return
    if (!window.confirm(CONFIRM_CANCEL_MSG)) return
    exportAbortRef.current?.abort()
  }

  const tableRows = groupSnapshot?.rows ?? EMPTY_GROUP_ROWS
  const subtitle = exportBusy
    ? `${lines.title} — ${lines.sub}`
    : groupSnapshot
      ? `Last retrieval: ${new Date(groupSnapshot.retrievedAt).toLocaleString()} · ${groupSnapshot.rows.length} rows · ${groupSnapshot.jsonFile}`
      : 'No data loaded. Use the reload control (hover for details) to fetch permission groups from SuccessFactors.'

  const hasTableData = tableRows.length > 0
  const fileBase = exportFilenameBase(groupSnapshot)
  const padLMain =
    mainNavOpen ? 'pl-6' : 'pl-14 sm:pl-16 md:pl-[3.75rem]'

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header
        className={`shrink-0 space-y-3 border-b border-zinc-800 py-3 pr-14 md:pr-20 ${padLMain}`}
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h1 className="text-sm font-medium text-zinc-200">Group — permission groups</h1>
            <p className="mt-1 text-xs text-zinc-500 whitespace-pre-wrap">{subtitle}</p>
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
                      id="group-export-menu-button"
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
                        id="group-export-menu"
                        role="menu"
                        aria-labelledby="group-export-menu-button"
                        className="absolute right-0 top-[calc(100%+0.25rem)] z-50 min-w-[11rem] rounded-lg border border-zinc-600 bg-zinc-900 py-1 shadow-xl ring-1 ring-black/40"
                      >
                        <button
                          type="button"
                          role="menuitem"
                          className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs text-zinc-200 hover:bg-zinc-800"
                          onClick={() => {
                            setExportMenuOpen(false)
                            void downloadTableXlsx(
                              GROUP_DT_COLUMNS,
                              tableRows,
                              fileBase,
                              'Permission groups',
                            )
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
                            downloadTableCsv(GROUP_DT_COLUMNS, tableRows, fileBase)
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
                  title="Reload permission groups from SuccessFactors (clears the table first; export can take several minutes — you will be asked to confirm)."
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
        <ExcelLikeDataTable id="dt-group" columns={GROUP_DT_COLUMNS} data={tableRows} pageLength={25} />
      </div>
    </div>
  )
}
