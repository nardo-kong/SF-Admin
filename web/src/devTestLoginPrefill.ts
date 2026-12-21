/**
 * Optional login prefill for local `npm run dev` only (never enabled in production builds).
 *
 * Create `web/.env.local` (gitignored) with your own values — do not commit real credentials:
 *
 *   VITE_DEV_LOGIN_USERNAME=demo
 *   VITE_DEV_LOGIN_PASSWORD=demo
 *
 * Both must be non-empty for prefill to apply. Copy from `web/.env.local.example`.
 */

function trimEnv(v: unknown): string {
  return typeof v === 'string' ? v.trim() : ''
}

function devLoginPrefillFromEnv(): { username: string; password: string } | null {
  if (!import.meta.env.DEV) return null

  const username = trimEnv(import.meta.env.VITE_DEV_LOGIN_USERNAME)
  const password = trimEnv(import.meta.env.VITE_DEV_LOGIN_PASSWORD)

  if (!username || !password) return null

  return { username, password }
}

export const DEV_LOGIN_TEST_PREFILL = devLoginPrefillFromEnv()
