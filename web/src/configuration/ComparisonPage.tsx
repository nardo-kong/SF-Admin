import { useCallback, useEffect, useMemo, useState } from 'react'
import { ApiHttpError } from '../api'
import {
  comparisonDownloadUrl,
  createComparison,
  fetchTypes,
  fetchUserRoles,
  getComparison,
  listVersions,
  searchComparisonUsers,
  type ComparisonSummary,
  ALL_COMPONENTS,
  type ConfigType,
  type DiffRow,
  type Version,
} from './api'
import { ErrorText, PageShell, PrimaryButton, TypeSelector, TypeUnavailable } from './ui'

function cell(v: unknown): string {
  if (v == null) return ''
  if (typeof v === 'string') return v
  try {
    return JSON.stringify(v)
  } catch {
    return String(v)
  }
}

export function ComparisonPage({
  onLogout,
  initialTargetId,
}: {
  onLogout: () => void
  initialTargetId?: string | null
}) {
  const [types, setTypes] = useState<ConfigType[]>([])
  const [configType, setConfigType] = useState('permission')
  const [versions, setVersions] = useState<Version[]>([])
  const [baseId, setBaseId] = useState('')
  const [targetId, setTargetId] = useState('')
  const [selected, setSelected] = useState<string[]>(ALL_COMPONENTS.map((c) => c.id))
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [cmpId, setCmpId] = useState<string | null>(null)
  const [summary, setSummary] = useState<ComparisonSummary | null>(null)
  const [rows, setRows] = useState<DiffRow[]>([])
  const [q, setQ] = useState('')
  const [users, setUsers] = useState<{ user_id: string; user_name: string; display_name: string }[]>([])
  const [pickedUser, setPickedUser] = useState('')
  const [userRoles, setUserRoles] = useState<
    { role_id: string; role_name: string; change_type: string; previous_groups: string[]; target_groups: string[] }[]
  >([])
  const [coverageNote, setCoverageNote] = useState<string | null>(null)

  const handleErr = (e: unknown) => {
    if (e instanceof ApiHttpError && e.status === 401) {
      onLogout()
      return
    }
    setErr(e instanceof Error ? e.message : 'Request failed')
  }

  const refreshVersions = useCallback(async () => {
    const v = await listVersions(configType)
    setVersions(v.items)
    setBaseId('')
    setTargetId('')
    const hinted =
      configType === 'permission' && initialTargetId && v.items.some((item) => item.id === initialTargetId)
        ? initialTargetId
        : null
    if (hinted) {
      setTargetId(hinted)
      const other = v.items.find((item) => item.id !== hinted)
      setBaseId(other?.id || '')
      return
    }
    if (v.items.length >= 2) {
      setTargetId(v.items[0].id)
      setBaseId(v.items[1].id)
    } else if (v.items.length === 1) {
      setTargetId(v.items[0].id)
    }
  }, [configType, initialTargetId])

  useEffect(() => {
    fetchTypes()
      .then((t) => setTypes(t.types))
      .catch(handleErr)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    setCmpId(null)
    setSummary(null)
    setRows([])
    setUsers([])
    setPickedUser('')
    setUserRoles([])
    setCoverageNote(null)
    refreshVersions().catch(handleErr)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshVersions])

  const typeAvailable = types.find((t) => t.id === configType)?.available !== false && configType === 'permission'
  const selectedType = types.find((t) => t.id === configType)

  const pairOk = useMemo(() => Boolean(baseId && targetId && baseId !== targetId), [baseId, targetId])

  const run = async () => {
    setErr(null)
    if (!pairOk) {
      setErr('Choose two different Ready versions.')
      return
    }
    if (selected.length === 0) {
      setErr('Select at least one component.')
      return
    }
    setBusy(true)
    try {
      const created = await createComparison({
        base_version_id: baseId,
        target_version_id: targetId,
        components: selected,
      })
      const full = await getComparison(created.id)
      setCmpId(full.id)
      setSummary(full.summary)
      setRows(full.items)
    } catch (e) {
      handleErr(e)
    } finally {
      setBusy(false)
    }
  }

  const searchUsers = async () => {
    setErr(null)
    try {
      const res = await searchComparisonUsers(baseId, targetId, q)
      setUsers(res.items)
    } catch (e) {
      handleErr(e)
    }
  }

  const loadUser = async (userId: string) => {
    setPickedUser(userId)
    setErr(null)
    try {
      const res = await fetchUserRoles(baseId, targetId, userId)
      setUserRoles(res.roles)
      setCoverageNote(
        `Coverage previous=${res.coverage.previous}; target=${res.coverage.target}. ${res.coverage.limitation}`,
      )
    } catch (e) {
      handleErr(e)
    }
  }

  return (
    <PageShell
      title="Configuration Comparison"
      subtitle="Choose a configuration type first. Diff uses stored snapshots of that type. Missing components are Not captured — never Removed."
    >
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-8">
        <ErrorText>{err}</ErrorText>
        <TypeSelector types={types} value={configType} onChange={setConfigType} />
        {!typeAvailable ? (
          <TypeUnavailable label={selectedType?.label || configType} />
        ) : (
        <>
        {versions.length < 2 ? (
          <p className="text-sm text-zinc-400">Generate at least two Ready {selectedType?.label || 'Permission'} versions before comparing.</p>
        ) : null}

        <section className="grid gap-3 rounded-xl border border-zinc-800 bg-zinc-900/40 p-4 sm:grid-cols-2">
          <label className="text-xs uppercase tracking-wide text-zinc-500">
            Previous version
            <select
              className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm"
              value={baseId}
              onChange={(e) => setBaseId(e.target.value)}
            >
              <option value="">Select…</option>
              {versions.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.label} · {v.capture_finished_at ?? v.capture_started_at}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs uppercase tracking-wide text-zinc-500">
            Target version
            <select
              className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm"
              value={targetId}
              onChange={(e) => setTargetId(e.target.value)}
            >
              <option value="">Select…</option>
              {versions.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.label} · {v.capture_finished_at ?? v.capture_started_at}
                </option>
              ))}
            </select>
          </label>
          <div className="flex flex-col gap-2 sm:col-span-2">
            {ALL_COMPONENTS.map((c) => (
              <label key={c.id} className="flex items-center gap-2 text-sm text-zinc-300">
                <input
                  type="checkbox"
                  className="rounded border-zinc-600"
                  checked={selected.includes(c.id)}
                  onChange={() =>
                    setSelected((cur) => (cur.includes(c.id) ? cur.filter((x) => x !== c.id) : [...cur, c.id]))
                  }
                />
                {c.label}
              </label>
            ))}
          </div>
          <div className="sm:col-span-2">
            <PrimaryButton disabled={busy || !pairOk} onClick={() => void run()}>
              {busy ? 'Comparing…' : 'Compare'}
            </PrimaryButton>
          </div>
        </section>

        {summary ? (
          <section className="space-y-3">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <h2 className="text-sm font-medium text-zinc-200">Summary</h2>
                <p className="text-xs text-zinc-500">{summary.count_unit}</p>
              </div>
              {cmpId ? (
                <a className="text-sm text-violet-300 hover:text-violet-200" href={comparisonDownloadUrl(cmpId)} download>
                  Download comparison XLSX
                </a>
              ) : null}
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {(['added', 'removed', 'modified', 'unchanged'] as const).map((k) => (
                <div key={k} className="rounded-lg border border-zinc-800 bg-zinc-900/60 px-3 py-2">
                  <p className="text-[11px] uppercase tracking-wide text-zinc-500">{k}</p>
                  <p className="text-lg text-zinc-100">{summary.counts[k] ?? 0}</p>
                </div>
              ))}
            </div>
            {summary.not_comparable.length > 0 ? (
              <p className="text-sm text-amber-300/90">
                Not captured (not counted as removed):{' '}
                {summary.not_comparable.map((n) => `${n.component}`).join(', ')}
              </p>
            ) : null}
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs text-zinc-300">
                <thead className="text-zinc-500">
                  <tr>
                    <th className="py-1">Component</th>
                    <th>Object</th>
                    <th>Field</th>
                    <th>Previous</th>
                    <th>Target</th>
                    <th>Change</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="py-3 text-zinc-600">
                        No changed entries.
                      </td>
                    </tr>
                  ) : (
                    rows.map((r, i) => (
                      <tr key={`${r.object_id}-${r.field}-${i}`} className="border-t border-zinc-800 align-top">
                        <td className="py-2 pr-2">{r.component}</td>
                        <td>
                          {r.object_name}
                          <span className="block font-mono text-[10px] text-zinc-600">{r.object_id}</span>
                        </td>
                        <td>{r.field}</td>
                        <td className="max-w-[14rem] break-all">{cell(r.previous)}</td>
                        <td className="max-w-[14rem] break-all">{cell(r.target)}</td>
                        <td>{r.change_type}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        ) : null}

        <section className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/40 p-4">
          <h2 className="text-sm font-medium text-zinc-200">User comparison</h2>
          <p className="text-xs text-zinc-500">
            Search users present in either snapshot. Role union requires role_assignment in both versions.
          </p>
          <div className="flex flex-wrap gap-2">
            <input
              className="min-w-[12rem] flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm"
              placeholder="Search user id / name"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              disabled={!pairOk}
            />
            <PrimaryButton disabled={!pairOk} onClick={() => void searchUsers()}>
              Search
            </PrimaryButton>
          </div>
          {users.length > 0 ? (
            <ul className="divide-y divide-zinc-800 rounded-lg border border-zinc-800">
              {users.map((u) => (
                <li key={u.user_id}>
                  <button
                    type="button"
                    className={`w-full px-3 py-2 text-left text-sm hover:bg-zinc-800 ${
                      pickedUser === u.user_id ? 'bg-violet-950/50 text-violet-100' : 'text-zinc-300'
                    }`}
                    onClick={() => void loadUser(u.user_id)}
                  >
                    {u.display_name || u.user_name || u.user_id}
                    <span className="ml-2 font-mono text-[11px] text-zinc-500">{u.user_id}</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : null}
          {coverageNote ? <p className="text-xs text-zinc-500">{coverageNote}</p> : null}
          {userRoles.length > 0 ? (
            <table className="w-full text-left text-xs text-zinc-300">
              <thead className="text-zinc-500">
                <tr>
                  <th className="py-1">Role</th>
                  <th>Change</th>
                  <th>Previous groups</th>
                  <th>Target groups</th>
                </tr>
              </thead>
              <tbody>
                {userRoles.map((r) => (
                  <tr key={r.role_id} className="border-t border-zinc-800">
                    <td className="py-2">
                      {r.role_name}
                      <span className="block font-mono text-[10px] text-zinc-600">{r.role_id}</span>
                    </td>
                    <td>{r.change_type}</td>
                    <td>{r.previous_groups.join(', ') || '—'}</td>
                    <td>{r.target_groups.join(', ') || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : null}
        </section>
        </>
        )}
      </div>
    </PageShell>
  )
}
