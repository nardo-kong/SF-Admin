/**
 * Optional login prefill for local `npm run dev` only (never enabled in production builds).
 *
 * Create `web/.env.local` (gitignored) with your own values — do not commit real credentials:
 *
 *   VITE_DEV_LOGIN_API_HOST=https://api10preview.sapsf.com
 *   VITE_DEV_LOGIN_COMPANY_ID=your_company_id
 *   VITE_DEV_LOGIN_USERNAME=your_username
 *   VITE_DEV_LOGIN_PASSWORD=your_password
 *
 * All four must be non-empty for prefill to apply. Copy from `web/.env.local.example`.
 */

function trimEnv(v: unknown): string {
  return typeof v === 'string' ? v.trim() : ''
}

function devLoginPrefillFromEnv():
  | {
      apiHost: string
      companyId: string
      username: string
      password: string
    }
  | null {
  if (!import.meta.env.DEV) return null

  const apiHost = trimEnv(import.meta.env.VITE_DEV_LOGIN_API_HOST)
  const companyId = trimEnv(import.meta.env.VITE_DEV_LOGIN_COMPANY_ID)
  const username = trimEnv(import.meta.env.VITE_DEV_LOGIN_USERNAME)
  const password = trimEnv(import.meta.env.VITE_DEV_LOGIN_PASSWORD)

  if (!apiHost || !companyId || !username || !password) return null

  return { apiHost, companyId, username, password }
}

export const DEV_LOGIN_TEST_PREFILL = devLoginPrefillFromEnv()
