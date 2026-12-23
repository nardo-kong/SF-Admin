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
import { DiffValue } from './DiffValue'
import {
  ChangeBadge,
  ErrorText,
  formatWhen,
  PageShell,
  PageTabs,
  PrimaryButton,
  TypeSelector,
  TypeUnavailable,
} from './ui'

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
  const [pane, setPane] = useState<'diff' | 'users'>('diff')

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

  const versionLabel = (v: Version) =>
    `${v.label} · ${formatWhen(v.capture_finished_at ?? v.capture_started_at)}`

  return (
    <PageShell
      title="Comparison"
      toolbar={<TypeSelector types={types} value={configType} onChange={setConfigType} />}
      action={
        typeAvailable && versions.length >= 2 ? (
          <PrimaryButton disabled={busy || !pairOk} onClick={() => void run()}>
            {busy ? 'Comparing…' : 'Compare'}
          </PrimaryButton>
        ) : null
      }
    >
      <div className="flex flex-col gap-4">
        <ErrorText>{err}</ErrorText>
        {!typeAvailable ? (
          <TypeUnavailable label={selectedType?.label || configType} />
        ) : versions.length < 2 ? (
          <p className="py-10 text-center text-sm text-zinc-500">
            Need two Ready versions to compare. Generate another snapshot first.
          </p>
        ) : (
          <>
            <div className="flex flex-wrap items-end gap-3">
              <label className="min-w-[12rem] flex-1 text-xs text-zinc-500">
                Previous
                <select
                  className="sf-toolbar-select mt-1 w-full"
                  value={baseId}
                  onChange={(e) => setBaseId(e.target.value)}
                >
                  <option value="">Select…</option>
                  {versions.map((v) => (
                    <option key={v.id} value={v.id}>
                      {versionLabel(v)}
                    </option>
                  ))}
                </select>
              </label>
              <label className="min-w-[12rem] flex-1 text-xs text-zinc-500">
                Target
                <select
                  className="sf-toolbar-select mt-1 w-full"
                  value={targetId}
                  onChange={(e) => setTargetId(e.target.value)}
                >
                  <option value="">Select…</option>
                  {versions.map((v) => (
                    <option key={v.id} value={v.id}>
                      {versionLabel(v)}
                    </option>
                  ))}
                </select>
              </label>
              <div className="flex flex-wrap gap-2 pb-0.5">
                {ALL_COMPONENTS.map((c) => (
                  <button
                    key={c.id}
                    type="button"
                    className={`sf-chip ${selected.includes(c.id) ? 'sf-chip-on' : ''}`}
                    onClick={() =>
                      setSelected((cur) => (cur.includes(c.id) ? cur.filter((x) => x !== c.id) : [...cur, c.id]))
                    }
                  >
                    {c.label}
                  </button>
                ))}
              </div>
            </div>

            <PageTabs
              tabs={[
                { id: 'diff', label: 'Changes' },
                { id: 'users', label: 'Users' },
              ]}
              value={pane}
              onChange={(id) => setPane(id as 'diff' | 'users')}
            />

            {pane === 'diff' ? (
              summary ? (
                <section className="space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="grid grid-cols-4 gap-2">
                      {(['added', 'removed', 'modified', 'unchanged'] as const).map((k) => (
                        <div key={k} className="sf-stat min-w-[6.5rem]">
                          <p className="text-[11px] uppercase tracking-wide text-zinc-500">{k}</p>
                          <p className="sf-stat-n text-zinc-100">{summary.counts[k] ?? 0}</p>
                        </div>
                      ))}
                    </div>
                    {cmpId ? (
                      <a
                        className="sf-row-link"
                        href={comparisonDownloadUrl(cmpId)}
                        download
                      >
                        Download XLSX
                      </a>
                    ) : null}
                  </div>
                  {summary.not_comparable.length > 0 ? (
                    <p className="text-sm text-amber-400">
                      Not captured: {summary.not_comparable.map((n) => n.component).join(', ')}
                    </p>
                  ) : null}
                  <div className="overflow-x-auto">
                    <table className="sf-data-table sf-diff-table">
                      <colgroup>
                        <col className="col-comp" />
                        <col className="col-obj" />
                        <col className="col-field" />
                        <col className="col-prev" />
                        <col className="col-tgt" />
                        <col className="col-chg" />
                      </colgroup>
                      <thead>
                        <tr>
                          <th>Component</th>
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
                            <td colSpan={6} className="py-8 text-center text-zinc-500">
                              No changed entries.
                            </td>
                          </tr>
                        ) : (
                          rows.map((r, i) => (
                            <tr
                              key={`${r.object_id}-${r.field}-${i}`}
                              className={
                                r.change_type === 'added'
                                  ? 'sf-diff-row-added'
                                  : r.change_type === 'removed'
                                    ? 'sf-diff-row-removed'
                                    : undefined
                              }
                            >
                              <td>{r.component}</td>
                              <td>
                                <span className="sf-diff-object">{r.object_name}</span>
                                <span className="sf-diff-object-id">{r.object_id}</span>
                              </td>
                              <td className="sf-diff-field" title={r.field}>
                                {r.field}
                              </td>
                              <td>
                                <DiffValue previous={r.previous} target={r.target} side="previous" />
                              </td>
                              <td>
                                <DiffValue previous={r.previous} target={r.target} side="target" />
                              </td>
                              <td>
                                <ChangeBadge change={r.change_type} />
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </section>
              ) : (
                <p className="py-10 text-center text-sm text-zinc-500">Choose two versions and compare.</p>
              )
            ) : (
              <section className="space-y-3">
                <div className="flex flex-wrap gap-2">
                  <input
                    className="sf-toolbar-select min-w-[12rem] flex-1"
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
                  <ul className="divide-y divide-zinc-800 overflow-hidden rounded-xl border border-zinc-800">
                    {users.map((u) => (
                      <li key={u.user_id}>
                        <button
                          type="button"
                          className={`w-full px-3 py-2.5 text-left text-sm hover:bg-zinc-800/80 ${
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
                ) : (
                  <p className="py-6 text-center text-sm text-zinc-500">Search a user in the selected versions.</p>
                )}
                {coverageNote ? <p className="text-xs text-zinc-500">{coverageNote}</p> : null}
                {userRoles.length > 0 ? (
                  <table className="sf-data-table sf-diff-table">
                    <colgroup>
                      <col className="col-obj" />
                      <col className="col-chg" />
                      <col className="col-prev" />
                      <col className="col-tgt" />
                    </colgroup>
                    <thead>
                      <tr>
                        <th>Role</th>
                        <th>Change</th>
                        <th>Previous groups</th>
                        <th>Target groups</th>
                      </tr>
                    </thead>
                    <tbody>
                      {userRoles.map((r) => (
                        <tr
                          key={r.role_id}
                          className={
                            r.change_type === 'added'
                              ? 'sf-diff-row-added'
                              : r.change_type === 'removed'
                                ? 'sf-diff-row-removed'
                                : undefined
                          }
                        >
                          <td>
                            <span className="sf-diff-object">{r.role_name}</span>
                            <span className="sf-diff-object-id">{r.role_id}</span>
                          </td>
                          <td>
                            <ChangeBadge change={r.change_type} />
                          </td>
                          <td>
                            <DiffValue
                              previous={r.previous_groups.join(', ')}
                              target={r.target_groups.join(', ')}
                              side="previous"
                            />
                          </td>
                          <td>
                            <DiffValue
                              previous={r.previous_groups.join(', ')}
                              target={r.target_groups.join(', ')}
                              side="target"
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : null}
              </section>
            )}
          </>
        )}
      </div>
    </PageShell>
  )
}
