import { useCallback, useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  ApiHttpError,
  authDefaults,
  authMe,
  createSession,
  deleteSession,
  excelDownloadUrl,
  fetchExportJson,
  fetchJobProgress,
  fetchLlmInfo,
  getSession,
  jsonDownloadUrl,
  listSessions,
  listWorkplaceExports,
  login,
  logout,
  recordRequestStopped,
  sendMessage,
  type ChatMessage,
  type JobProgress,
  type SessionListItem,
  type WorkplaceExportItem,
} from './api'
import { DEV_LOGIN_TEST_PREFILL } from './devTestLoginPrefill'
import { loadGroupTableCache, saveGroupTableCache, type GroupTableCache } from './groupTableCache'
import {
  exportOrderingKeyFromFilename,
  rowsFromPermissionExportJson,
} from './permissionExportJson'
import { CleanupPage } from './configuration/CleanupPage'
import { ComparisonPage } from './configuration/ComparisonPage'
import { GenerationPage } from './configuration/GenerationPage'
import { PlatformHub } from './platform/PlatformHub'
import {
  IconChat,
  IconChevron,
  IconCleanup,
  IconCompare,
  IconConfig,
  IconGenerate,
  IconGrid,
  IconHome,
  IconUsers,
} from './shell/navIcons'
import { ThemeToggle } from './theme'
import { UserManagementPage } from './user-management/UserManagementPage'

function jobProgressLines(jp: JobProgress | null): { title: string; sub: string } {
  if (!jp || jp.phase === 'idle') {
    return {
      title: 'Working on your request',
      sub: 'OData export and model replies can take several minutes. You can stop below.',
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
  if (jp.phase === 'llm') {
    return {
      title: 'Waiting for model',
      sub: jp.detail ?? 'The model is generating a reply…',
    }
  }
  return { title: 'Working', sub: jp.detail ?? '…' }
}

type MainViewId = 'home' | 'user-management' | 'generation' | 'comparison' | 'cleanup'

const CONFIG_VIEWS: MainViewId[] = ['generation', 'comparison', 'cleanup']

function pickLatestExportFromMessages(messages: ChatMessage[]): { json: string } | null {
  for (let i = messages.length - 1; i >= 0; i--) {
    const json = messages[i].meta?.export?.json
    if (json) return { json }
  }
  return null
}

function chatExportStorageKey(sessionId: string) {
  return `sfadmin_chat_export_json_${sessionId}`
}

function LoginScreen({ onDone }: { onDone: (username: string) => void }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [oauthConfigured, setOauthConfigured] = useState<boolean | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (DEV_LOGIN_TEST_PREFILL) {
      setUsername(DEV_LOGIN_TEST_PREFILL.username)
      setPassword(DEV_LOGIN_TEST_PREFILL.password)
    }
    authDefaults()
      .then((d) => setOauthConfigured(Boolean(d.oauth_configured)))
      .catch(() => setOauthConfigured(false))
  }, [])

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setErr(null)
    setBusy(true)
    try {
      const out = await login({ username, password })
      onDone(out.username)
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : 'Login failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="relative min-h-screen flex items-center justify-center bg-zinc-950 p-6">
      <div className="absolute right-4 top-4">
        <ThemeToggle />
      </div>
      <form
        onSubmit={submit}
        className="w-full max-w-md space-y-4 rounded-xl border border-zinc-800 bg-zinc-900/80 p-8 shadow-xl"
      >
        <h1 className="text-xl font-semibold text-zinc-100">SF AI</h1>
        <p className="text-sm text-zinc-400">
          Sign in to the SuccessFactors AI platform. SuccessFactors itself is
          connected by the server OAuth credential, not this form.
        </p>
        <label className="block text-left text-xs text-zinc-500 uppercase tracking-wide">
          Username
          <input
            className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
            required
            autoFocus
          />
        </label>
        <label className="block text-left text-xs text-zinc-500 uppercase tracking-wide">
          Password
          <input
            type="password"
            className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            required
          />
        </label>
        {oauthConfigured === false ? (
          <p className="text-xs text-amber-300/90">
            Server OAuth is not configured. You can still sign in; live SuccessFactors
            jobs will stay unavailable until OAuth is set.
          </p>
        ) : null}
        {err && (
          <p className="text-sm text-red-400" role="alert">
            {err}
          </p>
        )}
        <button
          type="submit"
          disabled={busy}
          className="w-full rounded-lg bg-violet-600 py-2.5 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-50"
        >
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
      </form>
    </div>
  )
}

function MessageBubble({ m }: { m: ChatMessage }) {
  const isUser = m.role === 'user'
  return (
    <div
      className={`flex ${isUser ? 'justify-end' : 'justify-start'} mb-4`}
    >
      <div
        className={`max-w-[min(100%,52rem)] rounded-2xl px-4 py-3 text-sm ${
          isUser
            ? 'bg-violet-600/90 text-white'
            : 'bg-zinc-800/90 text-zinc-100 border border-zinc-700/80'
        }`}
      >
        {isUser ? (
          <p className="whitespace-pre-wrap">{m.content}</p>
        ) : (
          <div className="prose prose-invert prose-sm max-w-none">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown>
          </div>
        )}
        {m.meta?.export && (
          <div className="mt-3 flex flex-wrap gap-2 border-t border-zinc-600/50 pt-3">
            <a
              href={excelDownloadUrl(m.meta.export.excel)}
              className="inline-flex items-center rounded-md bg-emerald-700/90 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-600"
              download
            >
              Download Excel
            </a>
            <a
              href={jsonDownloadUrl(m.meta.export.json)}
              className="inline-flex items-center rounded-md bg-zinc-700 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-600"
              download
            >
              Download JSON
            </a>
            {m.meta.export.digest ? (
              <a
                href={jsonDownloadUrl(m.meta.export.digest)}
                className="inline-flex items-center rounded-md bg-zinc-700/80 px-3 py-1.5 text-xs font-medium text-zinc-300 hover:bg-zinc-600"
                download
              >
                Digest
              </a>
            ) : null}
            {m.meta.export.audit ? (
              <a
                href={jsonDownloadUrl(m.meta.export.audit)}
                className="inline-flex items-center rounded-md bg-zinc-700/80 px-3 py-1.5 text-xs font-medium text-zinc-300 hover:bg-zinc-600"
                download
              >
                Audit
              </a>
            ) : null}
            <span className="text-xs text-zinc-400 self-center">
              {m.meta.export.row_count} rows
            </span>
          </div>
        )}
      </div>
    </div>
  )
}

function ChatWorkspace({
  onLogout,
  onBackToPlatform,
}: {
  onLogout: () => void
  onBackToPlatform: () => void
}) {
  const [sessions, setSessions] = useState<SessionListItem[]>([])
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(true)
  const [sending, setSending] = useState(false)
  const [jobProgress, setJobProgress] = useState<JobProgress | null>(null)
  const [mainView, setMainView] = useState<MainViewId>('home')
  const [compareTargetId, setCompareTargetId] = useState<string | null>(null)
  const [leftNavOpen, setLeftNavOpen] = useState(true)
  const [configExpanded, setConfigExpanded] = useState(false)
  const [rightPanelOpen, setRightPanelOpen] = useState(false)
  const [workplaceExports, setWorkplaceExports] = useState<WorkplaceExportItem[]>([])
  /** Empty string = server picks latest snapshot for this session. */
  const [chatContextJson, setChatContextJson] = useState('')
  const [allowLiveSf, setAllowLiveSf] = useState(false)
  const [llmSubtitle, setLlmSubtitle] = useState<string>('LLM — loading…')
  const bottomRef = useRef<HTMLDivElement>(null)
  const sendAbortRef = useRef<AbortController | null>(null)
  const exportSyncRef = useRef<{ json: string; key: string }>({ json: '', key: '' })
  const suppressExportMessageSyncRef = useRef(false)

  const refreshSessions = useCallback(async () => {
    const list = await listSessions()
    setSessions(list)
    return list
  }, [])

  const loadSession = useCallback(
    async (id: string) => {
      try {
        const data = await getSession(id)
        setSessionId(id)
        setMessages(data.messages)
        try {
          const raw = window.localStorage.getItem(chatExportStorageKey(id))
          setChatContextJson(raw && typeof raw === 'string' ? raw : '')
        } catch {
          setChatContextJson('')
        }
      } catch (e) {
        if (e instanceof ApiHttpError && e.status === 401) {
          onLogout()
          return
        }
        throw e
      }
    },
    [onLogout],
  )

  const refreshWorkplaceExports = useCallback(async () => {
    try {
      const list = await listWorkplaceExports()
      setWorkplaceExports(list)
    } catch (e) {
      if (e instanceof ApiHttpError && e.status === 401) onLogout()
    }
  }, [onLogout])

  useEffect(() => {
    void refreshWorkplaceExports()
  }, [refreshWorkplaceExports, sessionId])

  useEffect(() => {
    if (!rightPanelOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setRightPanelOpen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [rightPanelOpen])

  useEffect(() => {
    void fetchLlmInfo()
      .then((d) => {
        const fb = d.fallback_model ? ` → ${d.fallback_model}` : ''
        setLlmSubtitle(`OpenRouter · ${d.origin} · ${d.model}${fb}`)
      })
      .catch((e) => {
        if (e instanceof ApiHttpError && e.status === 401) onLogout()
        else setLlmSubtitle('OpenRouter (see .configure/llm.json)')
      })
  }, [onLogout])

  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        const list = await refreshSessions()
        if (cancelled) return
        if (list.length === 0) {
          const id = await createSession()
          if (cancelled) return
          await refreshSessions()
          await loadSession(id)
        } else {
          await loadSession(list[0].id)
        }
      } catch (e) {
        if (e instanceof ApiHttpError && e.status === 401) {
          onLogout()
          return
        }
        if (!cancelled) setMessages([])
      } finally {
        if (!cancelled) setLoading(false)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [loadSession, refreshSessions, onLogout])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, sending, jobProgress])

  useEffect(() => {
    if (!sending || !sessionId) {
      setJobProgress(null)
      return
    }
    const poll = () => {
      void fetchJobProgress(sessionId)
        .then(setJobProgress)
        .catch((e) => {
          if (e instanceof ApiHttpError && e.status === 401) onLogout()
        })
    }
    poll()
    const t = window.setInterval(poll, 650)
    return () => window.clearInterval(t)
  }, [sending, sessionId, onLogout])

  useEffect(() => {
    void loadGroupTableCache().then((c) => {
      if (!c) return
      exportSyncRef.current = {
        json: c.jsonFile,
        key: exportOrderingKeyFromFilename(c.jsonFile),
      }
    })
  }, [])

  useEffect(() => {
    if (suppressExportMessageSyncRef.current) return
    const ex = pickLatestExportFromMessages(messages)
    if (!ex?.json) return
    const msgKey = exportOrderingKeyFromFilename(ex.json)
    const cachedKey = exportSyncRef.current.key
    const sameFile = ex.json === exportSyncRef.current.json
    const newerByTs = Boolean(msgKey && msgKey > cachedKey)
    if (!newerByTs && sameFile) return

    let cancelled = false
    void (async () => {
      try {
        const raw = await fetchExportJson(ex.json)
        if (cancelled) return
        const { rows, exportedAt } = rowsFromPermissionExportJson(raw)
        const retrievedAt = exportedAt ?? new Date().toISOString()
        const rec: GroupTableCache = { jsonFile: ex.json, retrievedAt, rows }
        await saveGroupTableCache(rec)
        exportSyncRef.current = { json: ex.json, key: msgKey }
      } catch (e) {
        console.error('group export sync failed', e)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [messages])

  const newSession = async () => {
    if (sending) return
    try {
      const id = await createSession()
      await refreshSessions()
      await loadSession(id)
    } catch (e) {
      if (e instanceof ApiHttpError && e.status === 401) onLogout()
    }
  }

  const stopSending = () => {
    sendAbortRef.current?.abort()
  }

  const confirmStop = () => {
    if (
      !window.confirm(
        'Stop waiting for this response?\n\n' +
          'The browser will cancel the request. Long OData exports or model calls may still finish on the server—you can refresh or send another message to see the latest chat.',
      )
    ) {
      return
    }
    stopSending()
  }

  const onSend = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!sessionId || !input.trim() || sending) return
    const text = input.trim()
    setInput('')
    setSending(true)
    sendAbortRef.current?.abort()
    const ac = new AbortController()
    sendAbortRef.current = ac
    const optimistic: ChatMessage = {
      role: 'user',
      content: text,
      at: new Date().toISOString(),
    }
    setMessages((prev) => [...prev, optimistic])
    try {
      const pick = workplaceExports.find((x) => x.json === chatContextJson)
      const next = await sendMessage(sessionId, text, {
        signal: ac.signal,
        allow_live_sf: allowLiveSf,
        active_export: chatContextJson
          ? { json_basename: chatContextJson, kind: pick?.kind }
          : undefined,
      })
      setMessages(next)
      await refreshSessions()
      void refreshWorkplaceExports()
    } catch (err) {
      if (err instanceof ApiHttpError && err.status === 401) {
        onLogout()
        return
      }
      const aborted =
        err instanceof DOMException
          ? err.name === 'AbortError'
          : err instanceof Error && err.name === 'AbortError'
      if (aborted) {
        try {
          const msgs = await recordRequestStopped(sessionId)
          setMessages(msgs)
        } catch (e) {
          if (e instanceof ApiHttpError && e.status === 401) {
            onLogout()
            return
          }
          try {
            const data = await getSession(sessionId)
            setMessages(data.messages)
          } catch (e2) {
            if (e2 instanceof ApiHttpError && e2.status === 401) {
              onLogout()
              return
            }
            setMessages((prev) => prev.filter((m) => m !== optimistic))
          }
        }
        await refreshSessions().catch((e) => {
          if (e instanceof ApiHttpError && e.status === 401) onLogout()
        })
      } else {
        try {
          const data = await getSession(sessionId)
          setMessages(data.messages)
        } catch (e) {
          if (e instanceof ApiHttpError && e.status === 401) {
            onLogout()
            return
          }
          setMessages((prev) => [
            ...prev.filter((m) => m !== optimistic),
            {
              role: 'assistant',
              content: `**Error:** ${err instanceof Error ? err.message : 'Request failed'}`,
              at: new Date().toISOString(),
            },
          ])
        }
      }
    } finally {
      sendAbortRef.current = null
      setSending(false)
    }
  }

  const keyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void onSend(e as unknown as React.FormEvent)
    }
  }

  const removeSession = async (id: string) => {
    if (sending) return
    if (!window.confirm('Delete this chat? This cannot be undone.')) return
    try {
      await deleteSession(id)
      const list = await refreshSessions()
      if (sessionId === id) {
        if (list.length > 0) {
          await loadSession(list[0].id)
        } else {
          const nid = await createSession()
          await refreshSessions()
          await loadSession(nid)
        }
      }
    } catch (e) {
      if (e instanceof ApiHttpError && e.status === 401) onLogout()
    }
  }

  const lines = jobProgressLines(jobProgress)

  if (loading) {
    return (
      <div className="h-screen flex items-center justify-center bg-zinc-950 text-zinc-400">
        Loading…
      </div>
    )
  }

  const chatPanel = (
    <>
      <div
        className="flex shrink-0 items-stretch gap-0.5 overflow-x-auto border-b border-zinc-800 bg-zinc-900/90 px-1 py-1"
        role="tablist"
        aria-label="Chat sessions"
      >
        <button
          type="button"
          title="New chat"
          disabled={sending}
          onClick={() => void newSession()}
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-dashed border-zinc-600 text-lg leading-none text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200 disabled:opacity-40"
        >
          +
        </button>
        {sessions.map((s) => (
          <div
            key={s.id}
            className={`flex min-w-0 max-w-[11rem] shrink-0 items-stretch rounded-md border ${
              s.id === sessionId
                ? 'border-violet-500/60 bg-violet-950/35'
                : 'border-zinc-700/80 bg-zinc-800/40 hover:border-zinc-600'
            }`}
          >
            <button
              type="button"
              role="tab"
              aria-selected={s.id === sessionId}
              disabled={sending}
              onClick={() => void loadSession(s.id)}
              className="min-w-0 flex-1 truncate px-2 py-1.5 text-left text-xs font-medium text-zinc-200 disabled:opacity-40"
            >
              {s.title || 'Untitled'}
            </button>
            <button
              type="button"
              title="Close session"
              aria-label={`Close ${s.title || 'chat'}`}
              disabled={sending}
              onClick={() => void removeSession(s.id)}
              className="shrink-0 px-1.5 text-zinc-500 hover:bg-red-950/60 hover:text-red-300 disabled:opacity-40"
            >
              ×
            </button>
          </div>
        ))}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-3 py-3">
        {messages.map((m, i) => (
          <MessageBubble key={`${m.at}-${i}`} m={m} />
        ))}
        {sending && (
          <div className="mb-4 flex justify-start">
            <div className="flex max-w-full items-center gap-2 rounded-xl border border-zinc-700/80 bg-zinc-900/90 px-3 py-2.5 text-xs text-zinc-400">
              <span
                className="inline-block size-3.5 shrink-0 animate-spin rounded-full border-2 border-zinc-600 border-t-violet-400"
                aria-hidden
              />
              <div>
                <p className="font-medium text-zinc-300">{lines.title}</p>
                <p className="text-[11px] text-zinc-500">{lines.sub}</p>
              </div>
            </div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>
      <form
        onSubmit={onSend}
        className="relative shrink-0 border-t border-zinc-800 bg-zinc-950 p-3"
      >
        {sending && (
          <div
            className="pointer-events-none absolute inset-x-0 top-0 h-0.5 overflow-hidden bg-zinc-800"
            role="progressbar"
            aria-valuenow={
              jobProgress?.percent != null && jobProgress.total > 0
                ? jobProgress.percent
                : undefined
            }
            aria-label="Request in progress"
          >
            {jobProgress?.percent != null && jobProgress.total > 0 ? (
              <div
                className="h-full bg-violet-500 transition-[width] duration-300 ease-out"
                style={{ width: `${jobProgress.percent}%` }}
              />
            ) : (
              <div className="chat-progress-indeterminate h-full w-2/5 rounded-full bg-violet-500/90" />
            )}
          </div>
        )}
        <div className="flex flex-col gap-2">
          {sending ? (
            <div className="flex gap-2">
              <div className="flex min-h-[44px] min-w-0 flex-1 flex-col justify-center gap-0.5 rounded-lg border border-zinc-800 bg-zinc-900/60 px-3 py-2 text-xs text-zinc-500">
                <div className="flex items-center gap-2">
                  <span
                    className="inline-block size-3.5 shrink-0 animate-spin rounded-full border-2 border-zinc-600 border-t-violet-400"
                    aria-hidden
                  />
                  <span className="font-medium text-zinc-400">{lines.title}</span>
                </div>
                <p className="pl-[22px] text-[11px] text-zinc-600">{lines.sub}</p>
              </div>
              <button
                type="button"
                onClick={confirmStop}
                className="shrink-0 self-end rounded-lg border border-red-500/40 bg-red-950/40 px-3 py-2 text-xs font-medium text-red-200 hover:bg-red-950/70"
              >
                Stop
              </button>
            </div>
          ) : (
            <>
              <div className="flex flex-col gap-2 text-left">
                <label className="text-[11px] font-medium text-zinc-500">
                  Assistant uses downloaded data
                  <select
                    className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-1.5 text-xs text-zinc-200 focus:border-violet-500 focus:outline-none"
                    value={chatContextJson}
                    onChange={(e) => {
                      const v = e.target.value
                      setChatContextJson(v)
                      if (sessionId) {
                        try {
                          if (v) window.localStorage.setItem(chatExportStorageKey(sessionId), v)
                          else window.localStorage.removeItem(chatExportStorageKey(sessionId))
                        } catch {
                          /* ignore quota */
                        }
                      }
                    }}
                    disabled={!sessionId}
                  >
                    <option value="">Auto (latest export)</option>
                    {workplaceExports.map((ex) => (
                      <option key={ex.json} value={ex.json}>
                        {ex.kind === 'rbp_matrix' ? 'RBP matrix' : 'Permission groups'} · {ex.json}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex cursor-pointer items-start gap-2 text-[11px] leading-snug text-zinc-400">
                  <input
                    type="checkbox"
                    checked={allowLiveSf}
                    onChange={(e) => setAllowLiveSf(e.target.checked)}
                    className="mt-0.5 rounded border-zinc-600"
                  />
                  <span>
                    Allow live SuccessFactors from chat (required for option&nbsp;1 / “extract permission groups”
                    in this panel; worksheet Export does not need this).
                  </span>
                </label>
              </div>
              <textarea
                className="min-h-[72px] w-full resize-y rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-violet-500 focus:outline-none"
                rows={3}
                placeholder="Ask about your data… (Enter to send, Shift+Enter for newline)"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={keyDown}
                disabled={!sessionId}
              />
              <button
                type="submit"
                disabled={!sessionId || !input.trim()}
                className="w-full rounded-lg bg-violet-600 py-2 text-xs font-medium text-white hover:bg-violet-500 disabled:opacity-40"
              >
                Send
              </button>
            </>
          )}
        </div>
      </form>
    </>
  )

  const goTo = (id: MainViewId) => {
    setMainView(id)
    if (CONFIG_VIEWS.includes(id)) setConfigExpanded(true)
  }

  const navItem = (active: boolean, tone?: 'gen' | 'cmp' | 'cln') =>
    `sf-nav-item ${active ? 'sf-nav-item-active' : ''} ${active && tone ? `sf-nav-item-${tone}` : ''}`

  return (
    <div className="flex h-screen flex-col bg-zinc-950 text-zinc-100">
      <header className="sf-shell-header flex shrink-0 items-center justify-between gap-3 border-b border-zinc-800 bg-zinc-900 px-3">
        <div className="flex min-w-0 items-center gap-2">
          <button
            type="button"
            className="sf-icon-btn"
            title="Back to SF AI platform"
            aria-label="Back to SF AI platform"
            onClick={onBackToPlatform}
          >
            <IconGrid />
          </button>
          <span className="sf-hub-mark hidden sm:inline-flex" aria-hidden>
            SF
          </span>
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold tracking-tight text-zinc-100">Admin Ops</p>
            <p className="hidden text-[11px] text-zinc-500 sm:block">SuccessFactors configuration</p>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            className="sf-icon-btn"
            title={rightPanelOpen ? 'Close Assistant' : 'Open Assistant'}
            aria-label={rightPanelOpen ? 'Close Assistant' : 'Open Assistant'}
            aria-pressed={rightPanelOpen}
            onClick={() => setRightPanelOpen((o) => !o)}
          >
            <IconChat />
          </button>
          <ThemeToggle compact />
          <button
            type="button"
            onClick={() => void logout().then(onLogout)}
            className="rounded-lg px-2.5 py-1.5 text-sm text-zinc-500 hover:bg-zinc-800 hover:text-zinc-300"
          >
            Sign out
          </button>
        </div>
      </header>

      <div className="relative flex min-h-0 flex-1 overflow-hidden">
        <aside
          className={`sf-nav-aside flex shrink-0 flex-col border-r border-zinc-800 transition-[width] duration-200 ease-out ${
            leftNavOpen ? 'w-[13.5rem]' : 'sf-nav-collapsed w-14'
          }`}
          aria-label="Main navigation"
        >
          <button
            type="button"
            className="sf-nav-collapse"
            title={leftNavOpen ? 'Collapse menu' : 'Expand menu'}
            aria-label={leftNavOpen ? 'Collapse menu' : 'Expand menu'}
            aria-pressed={!leftNavOpen}
            onClick={() => setLeftNavOpen((o) => !o)}
          >
            <IconChevron left={leftNavOpen} />
          </button>
          <nav className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto px-1.5 py-3">
            <button
              type="button"
              className={navItem(mainView === 'home')}
              title="Home"
              onClick={() => goTo('home')}
            >
              <span className="sf-nav-icon">
                <IconHome />
              </span>
              <span className="sf-nav-label truncate">Home</span>
            </button>
            <button
              type="button"
              className={navItem(mainView === 'user-management')}
              title="User Management"
              onClick={() => goTo('user-management')}
            >
              <span className="sf-nav-icon">
                <IconUsers />
              </span>
              <span className="sf-nav-label truncate">User Management</span>
            </button>
            <button
              type="button"
              className={`${navItem(CONFIG_VIEWS.includes(mainView) && !configExpanded)} mt-1`}
              title="Configuration"
              aria-expanded={configExpanded}
              onClick={() => {
                setConfigExpanded((open) => !open)
                if (!leftNavOpen) setLeftNavOpen(true)
              }}
            >
              <span className="sf-nav-icon">
                <IconConfig />
              </span>
              <span className="sf-nav-label min-w-0 flex-1 truncate">Configuration</span>
              <span className={`sf-nav-folder-chevron ${configExpanded ? 'open' : ''}`} aria-hidden>
                <IconChevron />
              </span>
            </button>
            {configExpanded ? (
              <div className="sf-nav-children" role="group" aria-label="Configuration">
                <button
                  type="button"
                  className={navItem(mainView === 'generation', 'gen')}
                  onClick={() => goTo('generation')}
                  title="Generation"
                >
                  <span className="sf-nav-icon">
                    <IconGenerate />
                  </span>
                  <span className="sf-nav-label truncate">Generation</span>
                </button>
                <button
                  type="button"
                  className={navItem(mainView === 'comparison', 'cmp')}
                  onClick={() => goTo('comparison')}
                  title="Comparison"
                >
                  <span className="sf-nav-icon">
                    <IconCompare />
                  </span>
                  <span className="sf-nav-label truncate">Comparison</span>
                </button>
                <button
                  type="button"
                  className={navItem(mainView === 'cleanup', 'cln')}
                  onClick={() => goTo('cleanup')}
                  title="Cleanup"
                >
                  <span className="sf-nav-icon">
                    <IconCleanup />
                  </span>
                  <span className="sf-nav-label truncate">Cleanup</span>
                </button>
              </div>
            ) : null}
          </nav>
        </aside>

        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
          {mainView === 'home' ? (
            <div className="flex min-h-0 flex-1 flex-col overflow-auto px-8 py-8">
              <div className="mx-auto w-full max-w-5xl">
                <h2 className="text-2xl font-semibold tracking-tight text-zinc-100">Home</h2>
                <p className="mt-1 text-sm text-zinc-500">
                  Configuration tools are live. User Management is reserved for the next release.
                </p>
                <div className="mt-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                  <button type="button" className="sf-home-tile" onClick={() => goTo('generation')}>
                    <span className="sf-home-tile-icon sf-tile-gen">
                      <IconGenerate />
                    </span>
                    <p className="mt-3 text-sm font-semibold text-zinc-100">Generation</p>
                    <p className="mt-1 text-xs leading-relaxed text-zinc-500">
                      Capture immutable Permission versions now or on a schedule.
                    </p>
                  </button>
                  <button type="button" className="sf-home-tile" onClick={() => goTo('comparison')}>
                    <span className="sf-home-tile-icon sf-tile-cmp">
                      <IconCompare />
                    </span>
                    <p className="mt-3 text-sm font-semibold text-zinc-100">Comparison</p>
                    <p className="mt-1 text-xs leading-relaxed text-zinc-500">
                      Diff two historical snapshots without treating missing data as removed.
                    </p>
                  </button>
                  <button type="button" className="sf-home-tile" onClick={() => goTo('cleanup')}>
                    <span className="sf-home-tile-icon sf-tile-cln">
                      <IconCleanup />
                    </span>
                    <p className="mt-3 text-sm font-semibold text-zinc-100">Cleanup</p>
                    <p className="mt-1 text-xs leading-relaxed text-zinc-500">
                      Scan live groups and roles. Deletes stay off until writes are enabled.
                    </p>
                  </button>
                  <button type="button" className="sf-home-tile" onClick={() => goTo('user-management')}>
                    <span className="sf-home-tile-icon sf-tile-usr">
                      <IconUsers />
                    </span>
                    <p className="mt-3 text-sm font-semibold text-zinc-100">User Management</p>
                    <p className="mt-1 text-xs leading-relaxed text-zinc-500">Coming soon</p>
                  </button>
                </div>
              </div>
            </div>
          ) : null}
          {mainView === 'user-management' ? <UserManagementPage /> : null}
          {mainView === 'generation' ? (
            <GenerationPage
              onLogout={onLogout}
              onCompare={(versionId) => {
                setCompareTargetId(versionId)
                goTo('comparison')
              }}
            />
          ) : null}
          {mainView === 'comparison' ? (
            <ComparisonPage onLogout={onLogout} initialTargetId={compareTargetId} />
          ) : null}
          {mainView === 'cleanup' ? <CleanupPage onLogout={onLogout} /> : null}
        </div>
      </div>

      <aside
        className={`sf-assistant-drawer ${rightPanelOpen ? 'open' : ''}`}
        aria-label="Assistant"
        aria-hidden={!rightPanelOpen}
      >
        <div className="flex shrink-0 items-start justify-between gap-2 border-b border-zinc-800 px-4 py-3">
          <div className="min-w-0">
            <p className="text-sm font-semibold text-zinc-100">Assistant</p>
            <p className="text-[11px] text-zinc-500 break-all" title={llmSubtitle}>
              {llmSubtitle}
            </p>
          </div>
          <button
            type="button"
            className="sf-icon-btn"
            title="Close Assistant"
            aria-label="Close Assistant"
            onClick={() => setRightPanelOpen(false)}
          >
            ×
          </button>
        </div>
        <div className="flex min-h-0 flex-1 flex-col">{chatPanel}</div>
      </aside>
    </div>
  )
}

export default function App() {
  const [authed, setAuthed] = useState<boolean | null>(null)
  const [username, setUsername] = useState('')
  const [workspace, setWorkspace] = useState<'hub' | 'admin'>('hub')

  const handleLogout = useCallback(() => {
    setAuthed(false)
    setUsername('')
    setWorkspace('hub')
  }, [])

  useEffect(() => {
    authMe().then((me) => {
      setAuthed(me.authenticated)
      setUsername(me.username || '')
      if (me.authenticated) setWorkspace('hub')
    })
  }, [])

  if (authed === null) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-zinc-950 text-zinc-500">
        Loading…
      </div>
    )
  }

  if (!authed) {
    return (
      <LoginScreen
        onDone={(name) => {
          setUsername(name)
          setWorkspace('hub')
          setAuthed(true)
        }}
      />
    )
  }

  if (workspace === 'hub') {
    return (
      <PlatformHub
        username={username}
        onOpenAdmin={() => setWorkspace('admin')}
        onLogout={handleLogout}
      />
    )
  }

  return <ChatWorkspace onLogout={handleLogout} onBackToPlatform={() => setWorkspace('hub')} />
}
