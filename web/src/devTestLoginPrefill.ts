/**
 * QA-only login pre-fill. DELETE this file and its import from App.tsx before production.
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

/** Only non-null in Vite development — stripped from production bundles. */
export const DEV_LOGIN_TEST_PREFILL: {
  apiHost: string
  companyId: string
  username: string
  password: string
} | null = import.meta.env.DEV
  ? {
      ...parsedFromLoginUrl(TEST_SF_LOGIN_PAGE_URL),
      username: 'ZV_Admin_EC_DTT_Wyman',
      password: 'Init@0204',
    }
  : null
