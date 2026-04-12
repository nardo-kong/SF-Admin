/**
 * QA login pre-fill. Remove or disable before shipping a public build.
 *
 * - Enabled when `npm run dev` runs (`import.meta.env.DEV`).
 * - Also enabled for production bundles if `VITE_ENABLE_LOGIN_PREFILL=true`
 *   (see `web/.env`). Override locally with `web/.env.local`.
 *
 * Parsed from SuccessFactors test login URL:
 * https://gcm10preview.sapsf.com/login?company=thehongk03T1
 * OData API host uses the standard preview pattern (api + same DC segment as gcm/bizx host).
 */
const TEST_SF_LOGIN_PAGE_URL =
  'https://gcm10preview.sapsf.com/login?company=thehongk03T1'

function parsedFromLoginUrl(loginUrl: string): { apiHost: string; companyId: string } {
  const u = new URL(loginUrl)
  const companyId = u.searchParams.get('company') ?? ''
  const host = u.hostname
  const m = host.match(/^[a-z]+(\d+preview)\.sapsf\.com$/i)
  const apiHost = m ? `https://api${m[1]}.sapsf.com` : `https://${host}`
  return { apiHost, companyId }
}

const _prefillCredentials = {
  ...parsedFromLoginUrl(TEST_SF_LOGIN_PAGE_URL),
  username: 'ZV_Admin_EC_DTT_Wyman',
  password: 'Init@0204',
}

const _prefillEnabled =
  import.meta.env.DEV ||
  String(import.meta.env.VITE_ENABLE_LOGIN_PREFILL ?? '').toLowerCase() === 'true'

export const DEV_LOGIN_TEST_PREFILL: {
  apiHost: string
  companyId: string
  username: string
  password: string
} | null = _prefillEnabled ? _prefillCredentials : null
