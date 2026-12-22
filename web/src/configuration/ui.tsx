import type { ReactNode } from 'react'
import type { ConfigType } from './api'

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
    <label className="block max-w-sm text-xs uppercase tracking-wide text-zinc-500">
      Configuration type
      <select
        className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        {types.map((t) => (
          <option key={t.id} value={t.id}>
            {t.label}
            {t.coming_soon || !t.available ? ' (Coming soon)' : ''}
          </option>
        ))}
      </select>
    </label>
  )
}

export function TypeUnavailable({ label }: { label: string }) {
  return (
    <div className="rounded-xl border border-zinc-800 bg-zinc-900/40 px-4 py-8">
      <p className="text-sm font-medium text-zinc-200">{label} is coming soon</p>
      <p className="mt-2 text-sm text-zinc-500">
        Permission is the only configuration type available in this release. Employee Central and other
        modules will use this same selector when they ship — they are not run as Permission.
      </p>
    </div>
  )
}

export function PageShell({
  title,
  subtitle,
  action,
  children,
}: {
  title: string
  subtitle?: string
  action?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex shrink-0 items-start justify-between gap-3 border-b border-zinc-800 px-6 py-3">
        <div className="min-w-0">
          <h1 className="text-sm font-medium text-zinc-200">{title}</h1>
          {subtitle ? <p className="mt-1 text-xs text-zinc-500 whitespace-pre-wrap">{subtitle}</p> : null}
        </div>
        {action ? <div className="shrink-0">{action}</div> : null}
      </header>
      <div className="min-h-0 flex-1 overflow-auto p-6">{children}</div>
    </div>
  )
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
