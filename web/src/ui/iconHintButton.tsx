import type { AriaAttributes, ReactNode } from 'react'

/** Shared style: compact icon control with native `title` tooltip (hover hint). */
export const iconHintButtonClass =
  'flex size-9 shrink-0 items-center justify-center rounded-md border border-zinc-700/80 bg-zinc-800/90 text-zinc-400 shadow-sm transition-colors hover:bg-zinc-800 hover:text-zinc-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500/60 disabled:cursor-not-allowed disabled:opacity-40'

export const dangerIconHintButtonClass =
  'flex size-9 shrink-0 items-center justify-center rounded-md border border-red-500/50 bg-red-950/35 text-red-200 shadow-sm transition-colors hover:bg-red-950/60 hover:text-red-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-red-500/50 disabled:cursor-not-allowed disabled:opacity-40'

type Props = {
  title: string
  'aria-label'?: string
  'aria-expanded'?: boolean
  'aria-haspopup'?: AriaAttributes['aria-haspopup']
  id?: string
  disabled?: boolean
  onClick: () => void
  children: ReactNode
  tone?: 'default' | 'danger'
}

/** Icon-only control; rely on `title` for the hover explanation (app UI theme). */
export function IconHintButton({
  title,
  'aria-label': ariaLabel,
  'aria-expanded': ariaExpanded,
  'aria-haspopup': ariaHaspopup,
  id,
  disabled,
  onClick,
  children,
  tone = 'default',
}: Props) {
  const cls = tone === 'danger' ? dangerIconHintButtonClass : iconHintButtonClass
  return (
    <button
      type="button"
      className={cls}
      title={title}
      aria-label={ariaLabel ?? title}
      aria-expanded={ariaExpanded}
      aria-haspopup={ariaHaspopup}
      id={id}
      disabled={disabled}
      onClick={onClick}
    >
      {children}
    </button>
  )
}
