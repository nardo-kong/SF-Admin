export function UserManagementPage() {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex shrink-0 items-start justify-between gap-3 border-b border-zinc-800 px-6 py-3">
        <div className="min-w-0">
          <h1 className="text-sm font-medium text-zinc-200">User Management</h1>
          <p className="mt-1 text-xs text-zinc-500">
            User administration tools will ship in this module.
          </p>
        </div>
      </header>
      <div className="min-h-0 flex-1 overflow-auto p-6">
        <div className="mx-auto w-full max-w-5xl rounded-xl border border-zinc-800 bg-zinc-900/40 px-4 py-8">
          <p className="text-sm font-medium text-zinc-200">User Management is coming soon</p>
          <p className="mt-2 text-sm text-zinc-500">
            No user tools are available in this release. Use Configuration for Permission
            generation, comparison, and cleanup.
          </p>
        </div>
      </div>
    </div>
  )
}
