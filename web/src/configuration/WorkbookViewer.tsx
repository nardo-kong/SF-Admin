import { useEffect, useMemo, useState } from 'react'
import { ExcelLikeDataTable } from '../ExcelLikeDataTable'
import { ApiHttpError } from '../api'
import {
  fetchWorkbook,
  fetchWorkbookSheet,
  versionDownloadUrl,
  type Version,
  type WorkbookSheet,
  type WorkbookSheetInfo,
} from './api'
import { ErrorText, GhostButton, PageShell } from './ui'

export function WorkbookViewer({
  versionId,
  onBack,
  onCompare,
  onLogout,
}: {
  versionId: string
  onBack: () => void
  onCompare?: (versionId: string) => void
  onLogout: () => void
}) {
  const [version, setVersion] = useState<Version | null>(null)
  const [sheets, setSheets] = useState<WorkbookSheetInfo[]>([])
  const [sheetId, setSheetId] = useState<string | null>(null)
  const [sheet, setSheet] = useState<WorkbookSheet | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const handleErr = (e: unknown) => {
    if (e instanceof ApiHttpError && e.status === 401) {
      onLogout()
      return
    }
    setErr(e instanceof Error ? e.message : 'Failed to load workbook')
  }

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setErr(null)
    setSheet(null)
    void fetchWorkbook(versionId)
      .then((cat) => {
        if (cancelled) return
        setVersion(cat.version)
        setSheets(cat.sheets)
        const first = cat.sheets.find((s) => s.id !== 'metadata')?.id || cat.sheets[0]?.id || null
        setSheetId(first)
      })
      .catch((e) => {
        if (!cancelled) handleErr(e)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionId])

  useEffect(() => {
    if (!sheetId) return
    let cancelled = false
    setSheet(null)
    setErr(null)
    void fetchWorkbookSheet(versionId, sheetId)
      .then((s) => {
        if (!cancelled) setSheet(s)
      })
      .catch((e) => {
        if (!cancelled) handleErr(e)
      })
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionId, sheetId])

  const columns = useMemo(
    () => (sheet?.columns || []).map((c) => ({ data: c.key, title: c.title })),
    [sheet],
  )
  const rows = sheet?.rows || []
  const captured = (version?.capture_finished_at ?? version?.capture_started_at) || ''
  const currentMeta = sheets.find((s) => s.id === sheetId)

  return (
    <PageShell
      title={version ? `Browse ${version.label}` : 'Browse workbook'}
      subtitle={
        version
          ? `Captured ${captured}. Filter and sort in the browser — download remains the Excel copy of this version.`
          : 'Loading snapshot…'
      }
      action={
        <div className="flex flex-wrap items-center gap-2">
          <GhostButton onClick={onBack}>Back to versions</GhostButton>
          {onCompare && version ? (
            <GhostButton onClick={() => onCompare(version.id)}>Compare</GhostButton>
          ) : null}
          <a
            className="rounded-lg border border-zinc-700 px-3 py-2 text-sm text-zinc-300 hover:bg-zinc-800"
            href={versionDownloadUrl(versionId)}
            download
          >
            Download XLSX
          </a>
        </div>
      }
    >
      <div className="mx-auto flex w-full max-w-[90rem] flex-col gap-4">
        <ErrorText>{err}</ErrorText>
        {loading ? <p className="text-sm text-zinc-500">Loading workbook…</p> : null}

        <div className="flex flex-wrap gap-1 border-b border-zinc-800">
          {sheets.map((s) => (
            <button
              key={s.id}
              type="button"
              className={`-mb-px border-b-2 px-3 py-2 text-sm ${
                sheetId === s.id
                  ? 'border-violet-500 text-zinc-100'
                  : 'border-transparent text-zinc-500 hover:text-zinc-300'
              }`}
              onClick={() => setSheetId(s.id)}
            >
              {s.title}
              <span className="ml-1.5 text-[11px] text-zinc-500">{s.row_count}</span>
              {s.kind === 'derived' ? (
                <span className="ml-1 text-[10px] uppercase tracking-wide text-zinc-500">derived</span>
              ) : null}
            </button>
          ))}
        </div>

        {sheet ? (
          <>
            {sheet.note ? <p className="text-xs text-zinc-500">{sheet.note}</p> : null}
            {currentMeta?.kind === 'derived' ? (
              <p className="text-xs text-zinc-500">
                This tab is for lookup in the console. It is not a worksheet in the downloaded Excel file.
              </p>
            ) : null}
            {rows.length === 0 ? (
              <p className="py-6 text-sm text-zinc-600">No rows in this sheet.</p>
            ) : (
              <ExcelLikeDataTable
                id={`workbook-${versionId}-${sheet.id}`}
                columns={columns}
                data={rows}
                pageLength={sheet.id === 'metadata' ? 25 : 50}
                columnFilters={sheet.id !== 'metadata'}
                yesCheckmarkMinColumnIndex={sheet.yes_from ?? undefined}
              />
            )}
          </>
        ) : !loading && !err ? (
          <p className="text-sm text-zinc-500">Choose a sheet.</p>
        ) : !loading && err ? null : (
          <p className="text-sm text-zinc-500">Loading sheet…</p>
        )}
      </div>
    </PageShell>
  )
}
