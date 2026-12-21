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
import { ErrorText, GhostButton, PageShell, PrimaryButton } from './ui'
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
      listVersions(),
      listSchedules(),
    ])
    setTypes(t.types)
    setJobs(j.items)
    setVersions(v.items)
    setSchedules(s.items)
    setSchedulingAvailable(s.scheduling_available)
    setSchedulingBlocker(s.scheduling_blocker)
  }, [])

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

  return (
    <PageShell
      title="Configuration Generation"
      subtitle="Capture an immutable Permission version from live SuccessFactors. Generate now, once, or on a recurring schedule — all use the server OAuth credential."
      action={
        <PrimaryButton onClick={openWizard} disabled={configType !== 'permission'}>
          Generate Configuration
        </PrimaryButton>
      }
    >
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-6">
        <ErrorText>{err}</ErrorText>
        {!schedulingAvailable && schedulingBlocker ? (
          <p className="rounded-lg border border-amber-800/80 bg-amber-950/40 px-3 py-2 text-sm text-amber-200">
            {schedulingBlocker}
          </p>
        ) : null}
        {liveJob ? (
          <p className="rounded-lg border border-zinc-800 bg-zinc-900/60 px-3 py-2 text-sm text-zinc-300">
            Job {liveJob.id} · {liveJob.status}
            {liveJob.stage ? ` · ${liveJob.stage}` : ''}
            {liveJob.error_message ? (
              <span className="mt-1 block text-red-400">{liveJob.error_message}</span>
            ) : (
              <span className="mt-1 block text-xs text-zinc-500">You can leave this page; the job keeps running.</span>
            )}
          </p>
        ) : null}

        <label className="block max-w-sm text-xs uppercase tracking-wide text-zinc-500">
          Configuration type
          <select
            className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
            value={configType}
            onChange={(e) => setConfigType(e.target.value)}
          >
            {types.map((t) => (
              <option key={t.id} value={t.id} disabled={!t.available}>
                {t.label}
                {t.coming_soon ? ' (Coming soon)' : ''}
              </option>
            ))}
          </select>
        </label>

        <div className="flex gap-1 border-b border-zinc-800">
          {([
            ['versions', 'Versions'],
            ['schedules', 'Scheduled Jobs'],
          ] as const).map(([id, label]) => (
            <button
              key={id}
              type="button"
              className={`-mb-px border-b-2 px-3 py-2 text-sm ${
                tab === id
                  ? 'border-violet-500 text-zinc-100'
                  : 'border-transparent text-zinc-500 hover:text-zinc-300'
              }`}
              onClick={() => setTab(id)}
            >
              {label}
            </button>
          ))}
        </div>

        {tab === 'versions' ? (
          <section className="overflow-x-auto">
            <table className="w-full min-w-[40rem] text-left text-xs text-zinc-300">
              <thead className="text-zinc-500">
                <tr>
                  <th className="py-1">Version</th>
                  <th>Components</th>
                  <th>Captured at</th>
                  <th>Trigger</th>
                  <th>Status</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {versions.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-6 text-zinc-600">
                      No Ready versions yet. Use Generate Configuration to capture one.
                    </td>
                  </tr>
                ) : (
                  versions.map((v) => (
                    <tr key={v.id} className="border-t border-zinc-800">
                      <td className="py-2 pr-2 font-medium text-zinc-200">{v.label}</td>
                      <td>{formatComponents(v.components)}</td>
                      <td>{v.capture_finished_at ?? v.capture_started_at}</td>
                      <td>{formatTrigger(v.trigger)}</td>
                      <td className="capitalize">{v.status}</td>
                      <td className="space-x-3 text-right">
                        <button
                          type="button"
                          className="text-violet-300 hover:text-violet-200"
                          onClick={() => setViewingVersionId(v.id)}
                        >
                          View
                        </button>
                        <a className="text-violet-300 hover:text-violet-200" href={versionDownloadUrl(v.id)} download>
                          Download
                        </a>
                        {onCompare ? (
                          <button
                            type="button"
                            className="text-violet-300 hover:text-violet-200"
                            onClick={() => onCompare(v.id)}
                          >
                            Compare
                          </button>
                        ) : null}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
            {jobs.some((j) => j.status === 'failed') ? (
              <div className="mt-6">
                <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-zinc-500">Failed jobs</h3>
                <ul className="space-y-1 text-xs text-zinc-400">
                  {jobs
                    .filter((j) => j.status === 'failed')
                    .slice(0, 8)
                    .map((j) => (
                      <li key={j.id}>
                        <span className="font-mono text-[11px] text-zinc-500">{j.id}</span>
                        {' · '}
                        {j.error_message || j.error_code || 'failed'}
                      </li>
                    ))}
                </ul>
              </div>
            ) : null}
          </section>
        ) : (
          <section className="overflow-x-auto">
            <table className="w-full min-w-[48rem] text-left text-xs text-zinc-300">
              <thead className="text-zinc-500">
                <tr>
                  <th className="py-1">Name</th>
                  <th>Type</th>
                  <th>Components</th>
                  <th>Schedule</th>
                  <th>Time zone</th>
                  <th>Next run</th>
                  <th>Last run</th>
                  <th>Status</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {schedules.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="py-6 text-zinc-600">
                      No scheduled jobs. Generate Configuration can create a once or recurring schedule.
                    </td>
                  </tr>
                ) : (
                  schedules.map((s) => (
                    <tr key={s.id} className="border-t border-zinc-800 align-top">
                      <td className="py-2 pr-2">{s.name}</td>
                      <td>Permission</td>
                      <td>{formatComponents(s.components)}</td>
                      <td>{formatScheduleRule(s)}</td>
                      <td>{s.timezone}</td>
                      <td>{s.next_run_at ?? '—'}</td>
                      <td>{s.last_run_at ?? '—'}</td>
                      <td>
                        {s.status}
                        {s.missed_count ? ` · missed ${s.missed_count}` : ''}
                      </td>
                      <td className="space-x-2 whitespace-nowrap text-right">
                        <GhostButton onClick={() => setHistoryFor(historyFor === s.id ? null : s.id)}>
                          History
                        </GhostButton>
                        <GhostButton
                          onClick={() =>
                            void patchSchedule(s.id, { enabled: !s.enabled }).then(refresh).catch(handleErr)
                          }
                        >
                          {s.enabled ? 'Pause' : 'Resume'}
                        </GhostButton>
                        <GhostButton
                          disabled={!schedulingAvailable}
                          onClick={() => void runSchedule(s.id).then(refresh).catch(handleErr)}
                        >
                          Run now
                        </GhostButton>
                        <GhostButton onClick={() => void deleteSchedule(s.id).then(refresh).catch(handleErr)}>
                          Delete
                        </GhostButton>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
            {historyFor ? (
              <div className="mt-4 rounded-lg border border-zinc-800 bg-zinc-900/40 p-3">
                <p className="mb-2 text-xs text-zinc-500">
                  Job history for {schedules.find((s) => s.id === historyFor)?.name || historyFor}
                </p>
                {historyJobs.length === 0 ? (
                  <p className="text-xs text-zinc-600">No executions yet.</p>
                ) : (
                  <ul className="space-y-1 text-xs text-zinc-300">
                    {historyJobs.map((j) => (
                      <li key={j.id}>
                        {j.id} · {j.status}
                        {j.stage ? ` · ${j.stage}` : ''}
                        {j.version_id ? ` · ${j.version_id}` : ''}
                        {j.error_message ? <span className="text-red-400"> · {j.error_message}</span> : null}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ) : null}
          </section>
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
