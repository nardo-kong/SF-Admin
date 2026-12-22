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
import {
  ErrorText,
  formatWhen,
  PageShell,
  PageTabs,
  PrimaryButton,
  RowLink,
  StatusBadge,
  TypeSelector,
  TypeUnavailable,
} from './ui'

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
  const [tab, setTab] = useState<'scan' | 'history'>('scan')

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

  const objectOptions =
    (perm?.cleanup_object_types as { id: string; label: string }[] | undefined) ?? [
      { id: 'permission_group', label: 'Permission Group' },
      { id: 'permission_role', label: 'Permission Role' },
    ]

  return (
    <PageShell
      title="Cleanup"
      toolbar={
        <>
          <TypeSelector types={types} value={configType} onChange={onTypeChange} />
          {typeAvailable ? (
            <select
              aria-label="Object type"
              className="sf-toolbar-select"
              value={objectType}
              onChange={(e) => setObjectType(e.target.value as 'permission_group' | 'permission_role')}
            >
              {objectOptions.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.label}
                </option>
              ))}
            </select>
          ) : null}
        </>
      }
      action={
        typeAvailable ? (
          <PrimaryButton disabled={busy} onClick={() => void startScan()}>
            {busy ? `Scanning${status ? ` (${status})` : ''}…` : 'Scan'}
          </PrimaryButton>
        ) : null
      }
    >
      <div className="flex flex-col gap-4">
        <ErrorText>{err}</ErrorText>
        {!typeAvailable ? (
          <TypeUnavailable label={selectedType?.label || configType} />
        ) : (
          <>
            {writeBlocker ? (
              <p className="text-sm text-amber-400">Deletes are off until SFADMIN_CLEANUP_WRITES is enabled.</p>
            ) : null}

            <PageTabs
              tabs={[
                { id: 'scan', label: 'Scan' },
                { id: 'history', label: `History (${history.length})` },
              ]}
              value={tab}
              onChange={(id) => setTab(id as 'scan' | 'history')}
            />

            {tab === 'scan' ? (
              <section className="space-y-3">
                {status ? (
                  <p className="text-sm text-zinc-500">
                    <StatusBadge status={status} />
                    {notes.length ? <span className="ml-2">{notes.join(' · ')}</span> : null}
                  </p>
                ) : (
                  <p className="text-sm text-zinc-500">Scan live SuccessFactors for unused groups or roles.</p>
                )}
                {candidates.length > 0 || excludedCount > 0 ? (
                  <>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-sm text-zinc-300">
                        {candidates.length} eligible
                        {excludedCount ? ` · ${excludedCount} excluded` : ''}
                      </p>
                      <RowLink onClick={selectPage}>Select all</RowLink>
                    </div>
                    {Object.keys(excludedReasons).length > 0 ? (
                      <p className="text-xs text-zinc-500">
                        {Object.entries(excludedReasons)
                          .map(([k, v]) => `${k}=${v}`)
                          .join(', ')}
                      </p>
                    ) : null}
                    <div className="overflow-x-auto">
                      <table className="sf-data-table">
                        <thead>
                          <tr>
                            <th className="w-8" />
                            <th>Name</th>
                            <th>ID</th>
                            <th />
                          </tr>
                        </thead>
                        <tbody>
                          {candidates.length === 0 ? (
                            <tr>
                              <td colSpan={4} className="py-8 text-center text-zinc-500">
                                No eligible candidates.
                              </td>
                            </tr>
                          ) : (
                            candidates.map((c) => (
                              <tr key={c.object_id}>
                                <td>
                                  <input
                                    type="checkbox"
                                    checked={picked.includes(c.object_id)}
                                    onChange={() => toggle(c.object_id)}
                                  />
                                </td>
                                <td className="font-medium text-zinc-100">{c.object_name}</td>
                                <td className="font-mono text-[11px] text-zinc-500">{c.object_id}</td>
                                <td className="text-right">
                                  <RowLink onClick={() => setDetail(detail?.object_id === c.object_id ? null : c)}>
                                    Evidence
                                  </RowLink>
                                </td>
                              </tr>
                            ))
                          )}
                        </tbody>
                      </table>
                    </div>
                    {detail ? (
                      <pre className="overflow-auto rounded-xl border border-zinc-800 bg-zinc-950 p-3 text-[11px] text-zinc-400">
                        {JSON.stringify(detail.evidence, null, 2)}
                      </pre>
                    ) : null}
                    {candidates.length > 0 ? (
                      <div className="flex flex-wrap items-end gap-2">
                        <input
                          className="sf-toolbar-select"
                          placeholder="Type DELETE"
                          value={confirm}
                          onChange={(e) => setConfirm(e.target.value)}
                          aria-label="Type DELETE to confirm"
                        />
                        <PrimaryButton
                          disabled={!writes || picked.length === 0 || confirm !== 'DELETE'}
                          onClick={() => void doDelete()}
                        >
                          Delete selected
                        </PrimaryButton>
                      </div>
                    ) : null}
                  </>
                ) : null}
              </section>
            ) : (
              <section className="overflow-x-auto">
                <table className="sf-data-table">
                  <thead>
                    <tr>
                      <th>When</th>
                      <th>Type</th>
                      <th>Object</th>
                      <th>Status</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {history.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="py-10 text-center text-zinc-500">
                          No cleanup operations yet.
                        </td>
                      </tr>
                    ) : (
                      history.map((h) => (
                        <tr key={h.id}>
                          <td>{formatWhen(h.deleted_at)}</td>
                          <td>{h.object_type}</td>
                          <td>
                            {h.object_name}
                            <span className="mt-0.5 block font-mono text-[11px] text-zinc-500">{h.object_id}</span>
                          </td>
                          <td>
                            <StatusBadge status={h.status} />
                            {h.error ? <span className="mt-0.5 block text-red-400">{h.error}</span> : null}
                          </td>
                          <td className="text-right">
                            {h.restore_supported && writes ? (
                              <RowLink onClick={() => void restoreHistoryItem(h.id).then(refreshHistory).catch(handleErr)}>
                                Restore
                              </RowLink>
                            ) : (
                              <span className="text-zinc-500">—</span>
                            )}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </section>
            )}
          </>
        )}
      </div>
    </PageShell>
  )
}
