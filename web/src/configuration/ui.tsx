import type { ReactNode } from 'react'
import type { ConfigType } from './api'

export function formatWhen(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export function TypeSelector({
  types,
  value,
  onChange,
}: {
  types: ConfigType[]
  value: string
  onChange: (id: string) => void
}) {
  return (
    <select
      aria-label="Configuration type"
      className="sf-toolbar-select"
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      {types.map((t) => (
        <option key={t.id} value={t.id}>
          {t.label}
          {t.coming_soon || !t.available ? ' (soon)' : ''}
        </option>
      ))}
    </select>
  )
}

export function TypeUnavailable({ label }: { label: string }) {
  return (
    <div className="rounded-xl border border-zinc-800 bg-zinc-900/40 px-5 py-10 text-center">
      <p className="text-sm font-medium text-zinc-200">{label} is coming soon</p>
      <p className="mt-1 text-sm text-zinc-500">Only Permission is available in this release.</p>
    </div>
  )
}

export function PageShell({
  title,
  subtitle,
  action,
  toolbar,
  children,
}: {
  title: string
  subtitle?: string
  action?: ReactNode
  toolbar?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex shrink-0 flex-wrap items-center gap-3 border-b border-zinc-800 px-6 py-3">
        <h1 className="text-lg font-semibold tracking-tight text-zinc-100">{title}</h1>
        {toolbar}
        {subtitle ? <p className="w-full text-xs text-zinc-500 sm:w-auto">{subtitle}</p> : null}
        {action ? <div className="ml-auto flex shrink-0 items-center gap-2">{action}</div> : null}
      </header>
      <div className="min-h-0 flex-1 overflow-auto p-6">{children}</div>
    </div>
  )
}

export function PageTabs({
  tabs,
  value,
  onChange,
}: {
  tabs: { id: string; label: string }[]
  value: string
  onChange: (id: string) => void
}) {
  return (
    <div className="sf-tabs">
      {tabs.map((t) => (
        <button
          key={t.id}
          type="button"
          className={`sf-tab ${value === t.id ? 'sf-tab-on' : ''}`}
          onClick={() => onChange(t.id)}
        >
          {t.label}
        </button>
      ))}
    </div>
  )
}

export function StatusBadge({ status }: { status: string }) {
  const s = status.toLowerCase()
  const tone =
    s === 'ready' || s === 'succeeded' || s === 'completed' || s === 'ok'
      ? 'ok'
      : s === 'failed' || s === 'error'
        ? 'bad'
        : s === 'running' || s === 'queued' || s === 'scanning' || s === 'pending'
          ? 'busy'
          : 'muted'
  return <span className={`sf-badge sf-badge-${tone}`}>{status}</span>
}

export function ChangeBadge({ change }: { change: string }) {
  const s = change.toLowerCase()
  const tone = s.includes('add') ? 'ok' : s.includes('remov') ? 'bad' : s.includes('mod') ? 'busy' : 'muted'
  return <span className={`sf-badge sf-badge-${tone}`}>{change}</span>
}

export function ErrorText({ children }: { children: ReactNode }) {
  if (!children) return null
  return (
    <p className="text-sm text-red-400" role="alert">
      {children}
    </p>
  )
}

export function PrimaryButton({
  children,
  disabled,
  onClick,
  type = 'button',
}: {
  children: ReactNode
  disabled?: boolean
  onClick?: () => void
  type?: 'button' | 'submit'
}) {
  return (
    <button
      type={type}
      disabled={disabled}
      onClick={onClick}
      className="rounded-lg bg-violet-600 px-3 py-2 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-40"
    >
      {children}
    </button>
  )
}

export function GhostButton({
  children,
  disabled,
  onClick,
}: {
  children: ReactNode
  disabled?: boolean
  onClick?: () => void
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className="rounded-lg border border-zinc-700 px-3 py-2 text-sm text-zinc-300 hover:bg-zinc-800 disabled:opacity-40"
    >
      {children}
    </button>
  )
}

export function RowLink({
  children,
  onClick,
  href,
}: {
  children: ReactNode
  onClick?: () => void
  href?: string
}) {
  const className = 'sf-row-link'
  if (href) {
    return (
      <a className={className} href={href} download>
        {children}
      </a>
    )
  }
  return (
    <button type="button" className={className} onClick={onClick}>
      {children}
    </button>
  )
}
