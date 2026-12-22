import type { ReactNode } from 'react'
import { logout } from '../api'
import { ThemeToggle } from '../theme'

export type PlatformModuleId = 'admin-ops' | 'testing-agent' | 'communication' | 'self-service'

type ModuleCard = {
  id: PlatformModuleId
  title: string
  description: string
  available: boolean
  icon: () => ReactNode
}

const MODULES: ModuleCard[] = [
  {
    id: 'admin-ops',
    title: 'Admin Ops',
    description: 'Generate, compare, and clean SuccessFactors configuration. Assistant stays on this module.',
    available: true,
    icon: IconAdminOps,
  },
  {
    id: 'testing-agent',
    title: 'Testing Agent',
    description: 'Automate SuccessFactors test scenarios from captured configuration and live tenants.',
    available: false,
    icon: IconTesting,
  },
  {
    id: 'communication',
    title: 'Communication',
    description: 'Draft and send HR communications with SuccessFactors context.',
    available: false,
    icon: IconCommunication,
  },
  {
    id: 'self-service',
    title: 'Self Service Agent',
    description: 'Employee self-service for SuccessFactors questions and routine requests.',
    available: false,
    icon: IconSelfService,
  },
]

function greetingHour(date = new Date()): string {
  const h = date.getHours()
  if (h < 12) return 'Good morning'
  if (h < 17) return 'Good afternoon'
  return 'Good evening'
}

export function displayName(raw: string): string {
  const s = raw.trim()
  if (!s) return ''
  const local = s.includes('@') ? s.split('@')[0] : s
  return local.replace(/[._-]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
}

export function PlatformHub({
  username,
  onOpenAdmin,
  onLogout,
}: {
  username: string
  onOpenAdmin: () => void
  onLogout: () => void
}) {
  const name = displayName(username)
  const hello = name ? `${greetingHour()}, ${name}` : greetingHour()

  return (
    <div className="flex min-h-screen flex-col bg-zinc-950 text-zinc-100">
      <header className="sf-hub-header flex shrink-0 items-center justify-between gap-3 bg-zinc-900 px-6 py-3">
        <div className="flex min-w-0 items-center gap-3">
          <span className="sf-hub-mark" aria-hidden>
            SF
          </span>
          <div className="min-w-0">
            <p className="truncate text-base font-semibold tracking-tight text-zinc-100">SF AI</p>
            <p className="text-[11px] text-zinc-500">SuccessFactors platform</p>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <ThemeToggle />
          <button
            type="button"
            onClick={() => void logout().then(onLogout)}
            className="rounded-lg px-3 py-1.5 text-sm text-zinc-500 hover:bg-zinc-800 hover:text-zinc-300"
          >
            Sign out
          </button>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-10 px-6 py-10 lg:flex-row lg:py-14">
        <div className="min-w-0 flex-1">
          <h1 className="text-3xl font-semibold tracking-tight text-zinc-100 sm:text-4xl">{hello}</h1>
          <p className="mt-2 max-w-xl text-sm text-zinc-500">
            Choose a module to continue. Admin Ops is live; the others are reserved on this home
            until they ship.
          </p>

          <div className="mt-8 grid gap-4 sm:grid-cols-2">
            {MODULES.map((m) => (
              <ModuleTile
                key={m.id}
                module={m}
                onOpen={m.id === 'admin-ops' ? onOpenAdmin : undefined}
              />
            ))}
          </div>
        </div>

        <aside className="w-full shrink-0 lg:w-72">
          <div className="rounded-2xl border border-zinc-800 bg-zinc-900/40 p-5">
            <p className="text-sm font-medium text-zinc-200">What&apos;s available</p>
            <p className="mt-2 text-sm leading-relaxed text-zinc-500">
              This is the entry for SuccessFactors AI tools. Open Admin Ops for configuration
              generation, comparison, cleanup, and the existing Assistant.
            </p>
            <p className="mt-3 text-sm leading-relaxed text-zinc-500">
              Testing Agent, Communication, and Self Service Agent are placeholders so the
              directory is already in place.
            </p>
          </div>
        </aside>
      </main>
    </div>
  )
}

function ModuleTile({
  module,
  onOpen,
}: {
  module: ModuleCard
  onOpen?: () => void
}) {
  const Icon = module.icon
  const className = `sf-hub-card flex h-full flex-col rounded-2xl border border-zinc-800 bg-zinc-900/80 p-5 text-left transition-all ${
    module.available ? 'sf-hub-card-live hover:-translate-y-0.5 hover:shadow-lg' : 'cursor-not-allowed opacity-70'
  }`

  const body = (
    <>
      <div className="flex items-start justify-between gap-3">
        <span className={`sf-hub-icon ${module.available ? 'sf-hub-icon-live' : ''}`}>
          <Icon />
        </span>
        {module.available ? (
          <span className="sf-hub-badge-live">Open</span>
        ) : (
          <span className="sf-hub-badge-soon">Coming soon</span>
        )}
      </div>
      <h2 className="mt-4 text-lg font-semibold text-zinc-100">{module.title}</h2>
      <p className="mt-2 flex-1 text-sm leading-relaxed text-zinc-500">{module.description}</p>
    </>
  )

  if (!module.available) {
    return (
      <div className={className} aria-disabled="true">
        {body}
      </div>
    )
  }

  return (
    <button type="button" className={className} onClick={onOpen}>
      {body}
    </button>
  )
}

function IconAdminOps() {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden>
      <path
        d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5v9A2.5 2.5 0 0 1 17.5 19h-11A2.5 2.5 0 0 1 4 16.5v-9Z"
        stroke="currentColor"
        strokeWidth="1.8"
      />
      <path d="M8 9h8M8 12.5h5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  )
}

function IconTesting() {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden>
      <path
        d="M9 3h6M10 3v5.2L6.2 15.5A3.4 3.4 0 0 0 9.1 21h5.8a3.4 3.4 0 0 0 2.9-5.5L14 8.2V3"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
    </svg>
  )
}

function IconCommunication() {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden>
      <path
        d="M5 16.5V7.5A2.5 2.5 0 0 1 7.5 5h9A2.5 2.5 0 0 1 19 7.5v6A2.5 2.5 0 0 1 16.5 16H9l-4 3.2V16.5Z"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
    </svg>
  )
}

function IconSelfService() {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden>
      <circle cx="12" cy="8" r="3.2" stroke="currentColor" strokeWidth="1.8" />
      <path
        d="M5.5 19c.8-3.2 3.3-5 6.5-5s5.7 1.8 6.5 5"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
    </svg>
  )
}
