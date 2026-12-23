export type DiffKind = 'eq' | 'del' | 'ins'

export type DiffPart = {
  kind: DiffKind
  text: string
}

const TOKEN = /(\s+|\(AND\)|[(),;])/
const LCS_CELL_CAP = 80_000

export function tokenize(value: string): string[] {
  if (!value) return []
  return value.split(TOKEN).filter((t) => t !== '')
}

function merge(parts: DiffPart[]): DiffPart[] {
  const out: DiffPart[] = []
  for (const p of parts) {
    const last = out[out.length - 1]
    if (last && last.kind === p.kind) last.text += p.text
    else out.push({ kind: p.kind, text: p.text })
  }
  return out
}

function prefixSuffix(a: string[], b: string[]): DiffPart[] {
  let i = 0
  while (i < a.length && i < b.length && a[i] === b[i]) i += 1
  let x = a.length
  let y = b.length
  while (x > i && y > i && a[x - 1] === b[y - 1]) {
    x -= 1
    y -= 1
  }
  const parts: DiffPart[] = []
  if (i) parts.push({ kind: 'eq', text: a.slice(0, i).join('') })
  if (x > i) parts.push({ kind: 'del', text: a.slice(i, x).join('') })
  if (y > i) parts.push({ kind: 'ins', text: b.slice(i, y).join('') })
  if (x < a.length) parts.push({ kind: 'eq', text: a.slice(x).join('') })
  return parts
}

function lcs(a: string[], b: string[]): DiffPart[] {
  const n = a.length
  const m = b.length
  const dp: Uint16Array[] = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1))
  for (let i = 1; i <= n; i += 1) {
    const ai = a[i - 1]
    const row = dp[i]
    const prev = dp[i - 1]
    for (let j = 1; j <= m; j += 1) {
      row[j] = ai === b[j - 1] ? prev[j - 1] + 1 : Math.max(prev[j], row[j - 1])
    }
  }
  const rev: DiffPart[] = []
  let i = n
  let j = m
  while (i > 0 || j > 0) {
    if (i > 0 && j > 0 && a[i - 1] === b[j - 1]) {
      rev.push({ kind: 'eq', text: a[i - 1] })
      i -= 1
      j -= 1
    } else if (j > 0 && (i === 0 || dp[i][j - 1] >= dp[i - 1][j])) {
      rev.push({ kind: 'ins', text: b[j - 1] })
      j -= 1
    } else {
      rev.push({ kind: 'del', text: a[i - 1] })
      i -= 1
    }
  }
  rev.reverse()
  return rev
}

export function diffText(previous: string, target: string): DiffPart[] {
  if (previous === target) return previous ? [{ kind: 'eq', text: previous }] : []
  if (!previous) return target ? [{ kind: 'ins', text: target }] : []
  if (!target) return [{ kind: 'del', text: previous }]
  const a = tokenize(previous)
  const b = tokenize(target)
  if (a.length * b.length > LCS_CELL_CAP) return merge(prefixSuffix(a, b))
  return merge(lcs(a, b))
}

export function formatCell(v: unknown): string {
  if (v == null) return ''
  if (typeof v === 'string') return v
  if (typeof v === 'number' || typeof v === 'boolean') return String(v)
  try {
    return JSON.stringify(v, null, 2)
  } catch {
    return String(v)
  }
}
