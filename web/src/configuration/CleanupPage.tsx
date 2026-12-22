import { useCallback, useEffect, useState } from 'react'
import { ApiHttpError } from '../api'
import {
  createScan,
  fetchTypes,
  getScan,
  listCleanupHistory,
  restoreHistoryItem,
  runDeletions,
  type CleanupCandidate,
  type ConfigType,
} from './api'
import { ErrorText, GhostButton, PageShell, PrimaryButton, TypeSelector, TypeUnavailable } from './ui'

type HistItem = {
  id: string
  object_id: string
  object_name: string
  object_type: string
  status: string
  actor: string
  deleted_at: string
  restore_supported: boolean
  error: string | null
}

export function CleanupPage({ onLogout }: { onLogout: () => void }) {
  const [types, setTypes] = useState<ConfigType[]>([])
  const [configType, setConfigType] = useState('permission')
  const [objectType, setObjectType] = useState<'permission_group' | 'permission_role'>('permission_group')
  const [scanId, setScanId] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [candidates, setCandidates] = useState<CleanupCandidate[]>([])
  const [excludedCount, setExcludedCount] = useState(0)
  const [excludedReasons, setExcludedReasons] = useState<Record<string, number>>({})
  const [notes, setNotes] = useState<string[]>([])
  const [writes, setWrites] = useState(false)
  const [writeBlocker, setWriteBlocker] = useState<string | null>(null)
  const [picked, setPicked] = useState<string[]>([])
  const [confirm, setConfirm] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [history, setHistory] = useState<HistItem[]>([])
  const [detail, setDetail] = useState<CleanupCandidate | null>(null)

  const handleErr = (e: unknown) => {
    if (e instanceof ApiHttpError && e.status === 401) {
      onLogout()
      return
    }
    setErr(e instanceof Error ? e.message : 'Request failed')
  }

  const refreshHistory = useCallback(async () => {
    const h = await listCleanupHistory()
    setHistory(h.items)
    setWrites(h.writes_enabled)
  }, [])

  useEffect(() => {
    Promise.all([fetchTypes(), refreshHistory()])
      .then(([t]) => {
        setTypes(t.types)
        const perm = t.types.find((x) => x.id === 'permission')
        setWriteBlocker(perm?.cleanup_write_blocker ?? null)
        setWrites(Boolean(perm?.operations.cleanup_delete))
      })
      .catch(handleErr)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshHistory])

  useEffect(() => {
    if (!scanId) return
    let cancelled = false
    const tick = async () => {
      try {
        const s = await getScan(scanId)
        if (cancelled) return
        setStatus(s.status)
        setWrites(s.writes_enabled)
        if (s.status === 'ready') {
          setCandidates(s.candidates ?? [])
          setExcludedCount(s.excluded_count ?? 0)
          setExcludedReasons(s.excluded_reason_counts ?? {})
          setNotes(s.notes ?? [])
          setBusy(false)
        }
        if (s.status === 'failed') {
          setErr(s.error || 'Scan failed')
          setBusy(false)
        }
      } catch (e) {
        if (!cancelled) handleErr(e)
      }
    }
    const id = window.setInterval(() => void tick(), 2000)
    void tick()
    return () => {
      cancelled = true
      window.clearInterval(id)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scanId])

  const startScan = async () => {
    setErr(null)
    setBusy(true)
    setPicked([])
    setCandidates([])
    try {
      const s = await createScan(objectType)
      setScanId(s.id)
      setStatus(s.status)
    } catch (e) {
      setBusy(false)
      handleErr(e)
    }
  }

  const toggle = (id: string) => {
    setPicked((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]))
  }

  const selectPage = () => {
    setPicked(candidates.map((c) => c.object_id))
  }

  const doDelete = async () => {
    if (!scanId || picked.length === 0) return
    setErr(null)
    try {
      const out = await runDeletions({ scan_id: scanId, object_ids: picked, confirmation: confirm })
      const failed = out.items.filter((i) => i.status === 'failed' || i.status === 'skipped')
      if (failed.length) {
        setErr(
          `Finished with mixed results: ${out.items.map((i) => `${i.object_id}=${i.status}`).join(', ')}`,
        )
      }
      setPicked([])
      setConfirm('')
      await refreshHistory()
      const s = await getScan(scanId)
      setCandidates(s.candidates ?? [])
    } catch (e) {
      handleErr(e)
    }
  }

  const perm = types.find((t) => t.id === 'permission')
  const selectedType = types.find((t) => t.id === configType)
  const typeAvailable = configType === 'permission' && selectedType?.available !== false

  const onTypeChange = (id: string) => {
    setConfigType(id)
    setScanId(null)
    setStatus(null)
    setCandidates([])
    setPicked([])
    setDetail(null)
    setErr(null)
  }

  return (
    <PageShell
      title="Configuration Cleanup"
      subtitle="Choose a configuration type first. Permission can scan groups and roles live. Empty and dynamic groups are never eligible. Delete/restore stay off until SFADMIN_CLEANUP_WRITES is enabled."
    >
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-8">
        <ErrorText>{err}</ErrorText>
        <TypeSelector types={types} value={configType} onChange={onTypeChange} />
        {!typeAvailable ? (
          <TypeUnavailable label={selectedType?.label || configType} />
        ) : (
        <>
        {writeBlocker ? <p className="text-sm text-amber-300/90">{writeBlocker}</p> : null}

        <section className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/40 p-4">
          <h2 className="text-sm font-medium text-zinc-200">Live scan</h2>
          <label className="block text-xs uppercase tracking-wide text-zinc-500">
            Object type
            <select
              className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm"
              value={objectType}
              onChange={(e) => setObjectType(e.target.value as 'permission_group' | 'permission_role')}
            >
              {(perm?.cleanup_object_types as { id: string; label: string }[] | undefined)?.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.label}
                </option>
              )) ?? (
                <>
                  <option value="permission_group">Permission Group</option>
                  <option value="permission_role">Permission Role</option>
                </>
              )}
            </select>
          </label>
          <PrimaryButton disabled={busy} onClick={() => void startScan()}>
            {busy ? `Scanning${status ? ` (${status})` : ''}…` : 'Scan live SuccessFactors'}
          </PrimaryButton>
          {status ? <p className="text-xs text-zinc-500">Scan {scanId}: {status}</p> : null}
          {notes.map((n) => (
            <p key={n} className="text-xs text-zinc-500">
              {n}
            </p>
          ))}
        </section>

        {candidates.length > 0 || excludedCount > 0 ? (
          <section className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-medium text-zinc-200">
                Eligible candidates ({candidates.length}) · excluded {excludedCount}
              </h2>
              <GhostButton onClick={selectPage} disabled={candidates.length === 0}>
                Select all on this page
              </GhostButton>
            </div>
            {Object.keys(excludedReasons).length > 0 ? (
              <p className="text-xs text-zinc-500">
                Excluded reasons:{' '}
                {Object.entries(excludedReasons)
                  .map(([k, v]) => `${k}=${v}`)
                  .join(', ')}
              </p>
            ) : null}
            <table className="w-full text-left text-xs text-zinc-300">
              <thead className="text-zinc-500">
                <tr>
                  <th className="py-1 w-8" />
                  <th>Name</th>
                  <th>ID</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {candidates.length === 0 ? (
                  <tr>
                    <td colSpan={4} className="py-3 text-zinc-600">
                      No eligible candidates.
                    </td>
                  </tr>
                ) : (
                  candidates.map((c) => (
                    <tr key={c.object_id} className="border-t border-zinc-800">
                      <td className="py-2">
                        <input
                          type="checkbox"
                          checked={picked.includes(c.object_id)}
                          onChange={() => toggle(c.object_id)}
                        />
                      </td>
                      <td>{c.object_name}</td>
                      <td className="font-mono text-[11px]">{c.object_id}</td>
                      <td>
                        <button
                          type="button"
                          className="text-violet-300 hover:text-violet-200"
                          onClick={() => setDetail(c)}
                        >
                          Evidence
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
            {detail ? (
              <pre className="overflow-auto rounded-lg border border-zinc-800 bg-zinc-950 p-3 text-[11px] text-zinc-400">
                {JSON.stringify(detail.evidence, null, 2)}
              </pre>
            ) : null}
            <div className="flex flex-wrap items-end gap-2">
              <label className="text-xs uppercase tracking-wide text-zinc-500">
                Type DELETE to confirm
                <input
                  className="mt-1 block rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm"
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                />
              </label>
              <PrimaryButton
                disabled={!writes || picked.length === 0 || confirm !== 'DELETE'}
                onClick={() => void doDelete()}
              >
                Delete selected
              </PrimaryButton>
            </div>
          </section>
        ) : null}

        <section className="space-y-2">
          <h2 className="text-sm font-medium text-zinc-200">History</h2>
          <table className="w-full text-left text-xs text-zinc-300">
            <thead className="text-zinc-500">
              <tr>
                <th className="py-1">When</th>
                <th>Type</th>
                <th>Object</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {history.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-3 text-zinc-600">
                    No cleanup operations yet.
                  </td>
                </tr>
              ) : (
                history.map((h) => (
                  <tr key={h.id} className="border-t border-zinc-800">
                    <td className="py-2 pr-2">{h.deleted_at}</td>
                    <td>{h.object_type}</td>
                    <td>
                      {h.object_name}
                      <span className="block font-mono text-[10px] text-zinc-600">{h.object_id}</span>
                    </td>
                    <td>
                      {h.status}
                      {h.error ? <span className="block text-red-400">{h.error}</span> : null}
                    </td>
                    <td>
                      {h.restore_supported ? (
                        <GhostButton
                          disabled={!writes}
                          onClick={() => void restoreHistoryItem(h.id).then(refreshHistory).catch(handleErr)}
                        >
                          Restore
                        </GhostButton>
                      ) : (
                        <span className="text-zinc-600">No restore</span>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </section>
        </>
        )}
      </div>
    </PageShell>
  )
}
