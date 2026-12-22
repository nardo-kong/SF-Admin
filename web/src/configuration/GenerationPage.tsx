import { useCallback, useEffect, useMemo, useState } from 'react'
import { ApiHttpError } from '../api'
import {
  ALL_COMPONENTS,
  createJob,
  createSchedule,
  deleteSchedule,
  fetchTypes,
  getJob,
  listJobs,
  listSchedules,
  listVersions,
  patchSchedule,
  previewSchedule,
  runSchedule,
  versionDownloadUrl,
  type ConfigType,
  type Job,
  type Schedule,
  type Version,
} from './api'
import {
  ErrorText,
  formatWhen,
  GhostButton,
  PageShell,
  PageTabs,
  PrimaryButton,
  RowLink,
  StatusBadge,
  TypeSelector,
  TypeUnavailable,
} from './ui'
import { WorkbookViewer } from './WorkbookViewer'

type ExecMode = 'now' | 'once' | 'recurring'
type TabId = 'versions' | 'schedules'

function pad(n: number): string {
  return String(n).padStart(2, '0')
}

function defaultOnceLocal(): string {
  const d = new Date()
  d.setDate(d.getDate() + 1)
  d.setHours(9, 0, 0, 0)
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function componentLabel(id: string): string {
  return ALL_COMPONENTS.find((c) => c.id === id)?.label ?? id
}

function formatComponents(ids: string[] | undefined): string {
  const list = ids || []
  if (list.length === ALL_COMPONENTS.length) return 'All (3)'
  if (list.length === 0) return '—'
  return list.map(componentLabel).join(', ')
}

function formatTrigger(trigger: string | null | undefined): string {
  if (trigger === 'run_now') return 'Now'
  if (trigger === 'schedule' || trigger === 'manual_schedule') return 'Schedule'
  return trigger || '—'
}

function formatScheduleRule(s: Schedule): string {
  if (s.mode === 'once') return `Once · ${String(s.recurrence.run_at || '—')}`
  const freq = String(s.recurrence.frequency || '')
  const time = String(s.recurrence.time || '')
  if (freq === 'weekly') return `Weekly ${String(s.recurrence.weekday || '')} ${time}`
  if (freq === 'monthly') return `Monthly day ${String(s.recurrence.day || '')} ${time}`
  return `Daily ${time}`
}

export function GenerationPage({
  onLogout,
  onCompare,
}: {
  onLogout: () => void
  onCompare?: (versionId: string) => void
}) {
  const [types, setTypes] = useState<ConfigType[]>([])
  const [configType, setConfigType] = useState('permission')
  const [selected, setSelected] = useState<string[]>(ALL_COMPONENTS.map((c) => c.id))
  const [jobs, setJobs] = useState<Job[]>([])
  const [versions, setVersions] = useState<Version[]>([])
  const [schedules, setSchedules] = useState<Schedule[]>([])
  const [schedulingAvailable, setSchedulingAvailable] = useState(false)
  const [schedulingBlocker, setSchedulingBlocker] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [activeJob, setActiveJob] = useState<string | null>(null)
  const [tab, setTab] = useState<TabId>('versions')
  const [wizardOpen, setWizardOpen] = useState(false)
  const [step, setStep] = useState(1)
  const [execMode, setExecMode] = useState<ExecMode>('recurring')
  const [schedName, setSchedName] = useState('Permission Configuration')
  const [freq, setFreq] = useState<'daily' | 'weekly' | 'monthly'>('daily')
  const [time, setTime] = useState('02:00')
  const [weekday, setWeekday] = useState('mon')
  const [monthDay, setMonthDay] = useState('1')
  const [runAt, setRunAt] = useState(defaultOnceLocal)
  const [tz, setTz] = useState('Asia/Hong_Kong')
  const [nextPreview, setNextPreview] = useState<string | null>(null)
  const [skipPolicy, setSkipPolicy] = useState<string | null>(null)
  const [historyFor, setHistoryFor] = useState<string | null>(null)
  const [viewingVersionId, setViewingVersionId] = useState<string | null>(null)

  const handleErr = (e: unknown) => {
    if (e instanceof ApiHttpError && e.status === 401) {
      onLogout()
      return
    }
    setErr(e instanceof Error ? e.message : 'Request failed')
  }

  const refresh = useCallback(async () => {
    const [t, j, v, s] = await Promise.all([
      fetchTypes(),
      listJobs(),
      listVersions(configType),
      listSchedules(),
    ])
    setTypes(t.types)
    setJobs(j.items)
    setVersions(v.items)
    setSchedules(s.items)
    setSchedulingAvailable(s.scheduling_available)
    setSchedulingBlocker(s.scheduling_blocker)
  }, [configType])

  useEffect(() => {
    refresh().catch(handleErr)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refresh])

  useEffect(() => {
    if (!activeJob) return
    let cancelled = false
    const tick = async () => {
      try {
        const job = await getJob(activeJob)
        if (cancelled) return
        setJobs((prev) => {
          const exists = prev.some((j) => j.id === job.id)
          return exists ? prev.map((j) => (j.id === job.id ? job : j)) : [job, ...prev]
        })
        if (job.status === 'succeeded' || job.status === 'failed' || job.status === 'cancelled') {
          setActiveJob(null)
          setBusy(false)
          await refresh()
          return
        }
      } catch (e) {
        if (!cancelled) handleErr(e)
      }
    }
    const id = window.setInterval(() => void tick(), 1500)
    void tick()
    return () => {
      cancelled = true
      window.clearInterval(id)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeJob, refresh])

  const perm = types.find((t) => t.id === 'permission')
  const recurrence = useMemo(() => {
    if (execMode === 'once') return { run_at: runAt.length === 16 ? `${runAt}:00` : runAt }
    if (freq === 'weekly') return { frequency: freq, time, weekday }
    if (freq === 'monthly') return { frequency: freq, time, day: Number(monthDay) }
    return { frequency: freq, time }
  }, [execMode, freq, monthDay, runAt, time, weekday])

  useEffect(() => {
    if (!wizardOpen || execMode === 'now') {
      setNextPreview(null)
      setSkipPolicy(null)
      return
    }
    let cancelled = false
    void previewSchedule({
      mode: execMode === 'once' ? 'once' : 'recurring',
      timezone: tz,
      recurrence,
    })
      .then((p) => {
        if (cancelled) return
        setNextPreview(p.next_run_at)
        setSkipPolicy(p.skip_policy)
      })
      .catch(() => {
        if (!cancelled) {
          setNextPreview(null)
          setSkipPolicy(null)
        }
      })
    return () => {
      cancelled = true
    }
  }, [execMode, recurrence, tz, wizardOpen])

  const toggle = (id: string) => {
    setSelected((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]))
  }

  const openWizard = () => {
    setErr(null)
    setStep(1)
    setExecMode('recurring')
    setSchedName('Permission Configuration')
    setWizardOpen(true)
  }

  const submitWizard = async () => {
    setErr(null)
    if (configType !== 'permission') {
      setErr('Employee Central is coming soon.')
      return
    }
    if (selected.length === 0) {
      setErr('Select at least one component.')
      return
    }
    if (!schedulingAvailable) {
      setErr(schedulingBlocker || 'OAuth is not configured.')
      return
    }
    setBusy(true)
    try {
      if (execMode === 'now') {
        const job = await createJob({ config_type: 'permission', components: selected })
        setActiveJob(job.id)
        setWizardOpen(false)
        setTab('versions')
        await refresh()
        return
      }
      await createSchedule({
        name: schedName.trim() || 'Permission Configuration',
        config_type: 'permission',
        components: selected,
        mode: execMode === 'once' ? 'once' : 'recurring',
        timezone: tz,
        recurrence,
      })
      setWizardOpen(false)
      setTab('schedules')
      await refresh()
    } catch (e) {
      handleErr(e)
    } finally {
      setBusy(false)
    }
  }

  const historyJobs = historyFor ? jobs.filter((j) => j.schedule_id === historyFor) : []
  const liveJob = jobs.find((j) => j.id === activeJob) || jobs.find((j) => j.status === 'running' || j.status === 'queued')

  if (viewingVersionId) {
    return (
      <WorkbookViewer
        versionId={viewingVersionId}
        onBack={() => setViewingVersionId(null)}
        onCompare={onCompare}
        onLogout={onLogout}
      />
    )
  }

  const failedJobs = jobs.filter((j) => j.status === 'failed').slice(0, 5)

  return (
    <PageShell
      title="Generation"
      toolbar={<TypeSelector types={types} value={configType} onChange={setConfigType} />}
      action={
        <PrimaryButton onClick={openWizard} disabled={configType !== 'permission'}>
          Generate
        </PrimaryButton>
      }
    >
      <div className="flex flex-col gap-4">
        <ErrorText>{err}</ErrorText>
        {liveJob ? (
          <p className="rounded-lg border border-zinc-800 bg-zinc-900/60 px-3 py-2 text-sm text-zinc-300">
            <StatusBadge status={liveJob.status} />
            <span className="ml-2">{liveJob.stage || 'Running'}</span>
            {liveJob.error_message ? (
              <span className="mt-1 block truncate text-red-400" title={liveJob.error_message}>
                {liveJob.error_message}
              </span>
            ) : (
              <span className="ml-2 text-xs text-zinc-500">You can leave this page.</span>
            )}
          </p>
        ) : null}

        {configType !== 'permission' ? (
          <TypeUnavailable label={types.find((t) => t.id === configType)?.label || configType} />
        ) : (
        <>
        <PageTabs
          tabs={[
            { id: 'versions', label: `Versions (${versions.length})` },
            { id: 'schedules', label: `Schedules (${schedules.length})` },
          ]}
          value={tab}
          onChange={(id) => setTab(id as TabId)}
        />

        {tab === 'versions' ? (
          <section className="overflow-x-auto">
            <table className="sf-data-table min-w-[44rem]">
              <thead>
                <tr>
                  <th>Version</th>
                  <th>Scope</th>
                  <th>Captured</th>
                  <th>Trigger</th>
                  <th>Status</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {versions.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-10 text-center text-zinc-500">
                      No versions yet. Generate to capture one.
                    </td>
                  </tr>
                ) : (
                  versions.map((v) => (
                    <tr key={v.id}>
                      <td className="font-medium text-zinc-100">{v.label}</td>
                      <td>{formatComponents(v.components)}</td>
                      <td>{formatWhen(v.capture_finished_at ?? v.capture_started_at)}</td>
                      <td>{formatTrigger(v.trigger)}</td>
                      <td>
                        <StatusBadge status={v.status} />
                      </td>
                      <td className="space-x-3 whitespace-nowrap text-right">
                        <RowLink onClick={() => setViewingVersionId(v.id)}>View</RowLink>
                        <RowLink href={versionDownloadUrl(v.id)}>Download</RowLink>
                        {onCompare ? <RowLink onClick={() => onCompare(v.id)}>Compare</RowLink> : null}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
            {failedJobs.length > 0 ? (
              <details className="mt-4 text-sm text-zinc-500">
                <summary className="cursor-pointer text-red-400">
                  {failedJobs.length} failed job{failedJobs.length === 1 ? '' : 's'}
                </summary>
                <ul className="mt-2 space-y-1">
                  {failedJobs.map((j) => (
                    <li key={j.id} className="truncate" title={j.error_message || j.error_code || 'failed'}>
                      {j.error_message || j.error_code || 'failed'}
                    </li>
                  ))}
                </ul>
              </details>
            ) : null}
          </section>
        ) : (
          <section className="overflow-x-auto">
            <table className="sf-data-table min-w-[52rem]">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Scope</th>
                  <th>Schedule</th>
                  <th>Next</th>
                  <th>Last</th>
                  <th>Status</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {schedules.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="py-10 text-center text-zinc-500">
                      No schedules yet. Generate can create a once or recurring job.
                    </td>
                  </tr>
                ) : (
                  schedules.map((s) => (
                    <tr key={s.id}>
                      <td className="font-medium text-zinc-100">{s.name}</td>
                      <td>{formatComponents(s.components)}</td>
                      <td>
                        {formatScheduleRule(s)}
                        <span className="mt-0.5 block text-xs text-zinc-500">{s.timezone}</span>
                      </td>
                      <td>{formatWhen(s.next_run_at)}</td>
                      <td>{formatWhen(s.last_run_at)}</td>
                      <td>
                        <StatusBadge status={s.status} />
                        {s.missed_count ? (
                          <span className="ml-1 text-xs text-amber-400">missed {s.missed_count}</span>
                        ) : null}
                      </td>
                      <td className="space-x-3 whitespace-nowrap text-right">
                        <RowLink onClick={() => setHistoryFor(historyFor === s.id ? null : s.id)}>History</RowLink>
                        <RowLink
                          onClick={() =>
                            void patchSchedule(s.id, { enabled: !s.enabled }).then(refresh).catch(handleErr)
                          }
                        >
                          {s.enabled ? 'Pause' : 'Resume'}
                        </RowLink>
                        {schedulingAvailable ? (
                          <RowLink onClick={() => void runSchedule(s.id).then(refresh).catch(handleErr)}>
                            Run
                          </RowLink>
                        ) : null}
                        <RowLink onClick={() => void deleteSchedule(s.id).then(refresh).catch(handleErr)}>
                          Delete
                        </RowLink>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
            {historyFor ? (
              <div className="mt-4 rounded-xl border border-zinc-800 p-3 text-sm">
                <p className="mb-2 text-zinc-500">
                  {schedules.find((s) => s.id === historyFor)?.name || 'Schedule'}
                </p>
                {historyJobs.length === 0 ? (
                  <p className="text-zinc-500">No executions yet.</p>
                ) : (
                  <ul className="space-y-1 text-zinc-300">
                    {historyJobs.map((j) => (
                      <li key={j.id}>
                        <StatusBadge status={j.status} />
                        <span className="ml-2">{formatWhen(j.finished_at || j.started_at)}</span>
                        {j.error_message ? (
                          <span className="ml-2 truncate text-red-400">{j.error_message}</span>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ) : null}
          </section>
        )}
        </>
        )}
      </div>

      {wizardOpen ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="max-h-[90vh] w-full max-w-xl overflow-auto rounded-xl border border-zinc-700 bg-zinc-900 p-5 shadow-xl">
            <div className="mb-4 flex items-start justify-between gap-3">
              <div>
                <h2 className="text-sm font-medium text-zinc-100">Generate Configuration</h2>
                <p className="mt-1 text-xs text-zinc-500">Step {step} of 3</p>
              </div>
              <GhostButton onClick={() => setWizardOpen(false)}>Close</GhostButton>
            </div>
            {!schedulingAvailable && schedulingBlocker ? (
              <p className="mb-4 rounded-lg border border-amber-800/80 bg-amber-950/40 px-3 py-2 text-sm text-amber-200">
                {schedulingBlocker}
              </p>
            ) : null}
            <ErrorText>{err}</ErrorText>

            {step === 1 ? (
              <div className="space-y-3">
                <p className="text-xs uppercase tracking-wide text-zinc-500">Select configuration</p>
                <p className="text-sm text-zinc-300">
                  Type: {configType === 'permission' ? 'Permission' : configType}
                </p>
                <div className="flex flex-col gap-2">
                  {ALL_COMPONENTS.map((c) => (
                    <label key={c.id} className="flex items-start gap-2 text-sm text-zinc-300">
                      <input
                        type="checkbox"
                        className="mt-0.5 rounded border-zinc-600"
                        checked={selected.includes(c.id)}
                        onChange={() => toggle(c.id)}
                      />
                      <span>
                        {c.label}
                        <span className="mt-0.5 block text-xs text-zinc-500">
                          {perm?.components.find((x) => x.id === c.id)?.description}
                        </span>
                        {perm?.components.find((x) => x.id === c.id)?.coverage_note ? (
                          <span className="mt-0.5 block text-xs text-zinc-500">
                            {perm.components.find((x) => x.id === c.id)?.coverage_note}
                          </span>
                        ) : null}
                      </span>
                    </label>
                  ))}
                </div>
              </div>
            ) : null}

            {step === 2 ? (
              <div className="space-y-3">
                <p className="text-xs uppercase tracking-wide text-zinc-500">Execution</p>
                <div className="grid gap-2">
                  {(
                    [
                      ['now', 'Generate now'],
                      ['once', 'Schedule once'],
                      ['recurring', 'Recurring job'],
                    ] as const
                  ).map(([id, label]) => (
                    <label key={id} className="flex items-center gap-2 text-sm text-zinc-200">
                      <input
                        type="radio"
                        name="exec-mode"
                        checked={execMode === id}
                        onChange={() => setExecMode(id)}
                      />
                      {label}
                    </label>
                  ))}
                </div>
                {execMode !== 'now' ? (
                  <div className="grid gap-3 sm:grid-cols-2">
                    <label className="text-xs uppercase tracking-wide text-zinc-500 sm:col-span-2">
                      Job name
                      <input
                        className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
                        value={schedName}
                        onChange={(e) => setSchedName(e.target.value)}
                      />
                    </label>
                    <label className="text-xs uppercase tracking-wide text-zinc-500">
                      Timezone
                      <input
                        className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm"
                        value={tz}
                        onChange={(e) => setTz(e.target.value)}
                      />
                    </label>
                    {execMode === 'once' ? (
                      <label className="text-xs uppercase tracking-wide text-zinc-500">
                        Run at
                        <input
                          type="datetime-local"
                          className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm"
                          value={runAt}
                          onChange={(e) => setRunAt(e.target.value)}
                        />
                      </label>
                    ) : (
                      <>
                        <label className="text-xs uppercase tracking-wide text-zinc-500">
                          Frequency
                          <select
                            className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm"
                            value={freq}
                            onChange={(e) => setFreq(e.target.value as 'daily' | 'weekly' | 'monthly')}
                          >
                            <option value="daily">Daily</option>
                            <option value="weekly">Weekly</option>
                            <option value="monthly">Monthly</option>
                          </select>
                        </label>
                        <label className="text-xs uppercase tracking-wide text-zinc-500">
                          Time
                          <input
                            type="time"
                            className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm"
                            value={time}
                            onChange={(e) => setTime(e.target.value)}
                          />
                        </label>
                        {freq === 'weekly' ? (
                          <label className="text-xs uppercase tracking-wide text-zinc-500">
                            Weekday
                            <select
                              className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm"
                              value={weekday}
                              onChange={(e) => setWeekday(e.target.value)}
                            >
                              {['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'].map((d) => (
                                <option key={d} value={d}>
                                  {d}
                                </option>
                              ))}
                            </select>
                          </label>
                        ) : null}
                        {freq === 'monthly' ? (
                          <label className="text-xs uppercase tracking-wide text-zinc-500">
                            Day of month
                            <input
                              className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm"
                              value={monthDay}
                              onChange={(e) => setMonthDay(e.target.value)}
                            />
                          </label>
                        ) : null}
                      </>
                    )}
                    <p className="sm:col-span-2 text-sm text-zinc-400">
                      Next run: {nextPreview || '—'}
                      {skipPolicy ? <span className="mt-1 block text-xs text-zinc-500">{skipPolicy}</span> : null}
                    </p>
                  </div>
                ) : (
                  <p className="text-sm text-zinc-400">Starts immediately using the server OAuth credential.</p>
                )}
              </div>
            ) : null}

            {step === 3 ? (
              <div className="space-y-2 text-sm text-zinc-300">
                <p className="text-xs uppercase tracking-wide text-zinc-500">Review</p>
                <p>Type: Permission</p>
                <p>Components: {formatComponents(selected)}</p>
                <p>
                  Execution:{' '}
                  {execMode === 'now'
                    ? 'Generate now'
                    : execMode === 'once'
                      ? `Once · ${runAt} · ${tz}`
                      : `${formatScheduleRule({
                          id: '',
                          name: schedName,
                          mode: 'recurring',
                          timezone: tz,
                          next_run_at: nextPreview,
                          enabled: 1,
                          status: 'active',
                          components: selected,
                          recurrence,
                          skip_policy: skipPolicy,
                          missed_count: 0,
                          last_job_id: null,
                        })} · ${tz}`}
                </p>
                {execMode !== 'now' ? <p>Job name: {schedName}</p> : null}
                {nextPreview && execMode !== 'now' ? <p>Next run: {nextPreview}</p> : null}
                <p>Version policy: every successful run creates a new immutable version.</p>
              </div>
            ) : null}

            <div className="mt-5 flex justify-between gap-2">
              <GhostButton
                disabled={step === 1}
                onClick={() => {
                  setErr(null)
                  setStep((s) => Math.max(1, s - 1))
                }}
              >
                Back
              </GhostButton>
              {step < 3 ? (
                <PrimaryButton
                  onClick={() => {
                    setErr(null)
                    if (step === 1 && selected.length === 0) {
                      setErr('Select at least one component.')
                      return
                    }
                    setStep((s) => s + 1)
                  }}
                >
                  Next
                </PrimaryButton>
              ) : (
                <PrimaryButton disabled={busy} onClick={() => void submitWizard()}>
                  {busy
                    ? 'Working…'
                    : execMode === 'now'
                      ? 'Generate now'
                      : 'Create schedule'}
                </PrimaryButton>
              )}
            </div>
          </div>
        </div>
      ) : null}
    </PageShell>
  )
}
