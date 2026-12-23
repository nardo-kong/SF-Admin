import { diffText, formatCell } from './textDiff'

function isRecord(v: unknown): v is Record<string, unknown> {
  return !!v && typeof v === 'object' && !Array.isArray(v)
}

function coerceRecord(v: unknown): Record<string, unknown> | null {
  if (isRecord(v)) return v
  if (typeof v === 'string') {
    const s = v.trim()
    if (s.startsWith('{')) {
      try {
        const parsed: unknown = JSON.parse(s)
        if (isRecord(parsed)) return parsed
      } catch {
        return null
      }
    }
  }
  return null
}

function equal(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (a == null || b == null) return a === b
  if (isRecord(a) && isRecord(b)) {
    const keys = new Set([...Object.keys(a), ...Object.keys(b)])
    for (const k of keys) {
      if (!equal(a[k], b[k])) return false
    }
    return true
  }
  return String(a) === String(b)
}

function scalar(v: unknown): string {
  if (v == null) return ''
  if (typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean') return String(v)
  try {
    return JSON.stringify(v)
  } catch {
    return String(v)
  }
}

function ObjectDiff({
  previous,
  target,
  side,
  depth = 0,
}: {
  previous: Record<string, unknown>
  target: Record<string, unknown>
  side: 'previous' | 'target'
  depth?: number
}) {
  const nested = depth < 1 && Object.values({ ...previous, ...target }).some(isRecord)
  const keys = Array.from(new Set([...Object.keys(previous), ...Object.keys(target)])).sort()
  const changed = keys.filter((k) => !equal(previous[k], target[k]))
  const hideEq = keys.length > 8 && changed.length > 0
  const shown = hideEq ? changed : keys
  const omitted = keys.length - shown.length
  const mine = side === 'previous' ? previous : target
  const visible = shown.filter((k) => k in mine && mine[k] != null && mine[k] !== '')

  if (visible.length === 0) {
    return (
      <span className="sf-diff-map">
        <span className="sf-diff-empty">—</span>
        {omitted > 0 ? <span className="sf-diff-omit">{omitted} unchanged</span> : null}
      </span>
    )
  }

  return (
    <span className="sf-diff-map">
      {visible.map((k) => {
        const av = previous[k]
        const bv = target[k]
        const same = equal(av, bv)
        if (nested && (isRecord(av) || isRecord(bv))) {
          const gone = side === 'previous' && !(k in target)
          const added = side === 'target' && !(k in previous)
          const tone = gone ? 'sf-diff-del' : added ? 'sf-diff-ins' : ''
          return (
            <span key={k} className={`sf-diff-entry ${tone}`.trim()}>
              <span className="sf-diff-entry-name">{k}</span>
              <ObjectDiff
                previous={isRecord(av) ? av : {}}
                target={isRecord(bv) ? bv : {}}
                side={side}
                depth={depth + 1}
              />
            </span>
          )
        }
        const tone = same ? '' : side === 'previous' ? 'sf-diff-del' : 'sf-diff-ins'
        return (
          <span key={k} className={`sf-diff-flag ${tone}`.trim()}>
            <span className="sf-diff-flag-k">{k}</span>
            <span className="sf-diff-flag-v">{scalar(mine[k])}</span>
          </span>
        )
      })}
      {omitted > 0 ? <span className="sf-diff-omit">{omitted} unchanged</span> : null}
    </span>
  )
}

export function DiffValue({
  previous,
  target,
  side,
}: {
  previous: unknown
  target: unknown
  side: 'previous' | 'target'
}) {
  const aObj = coerceRecord(previous)
  const bObj = coerceRecord(target)
  if (aObj || bObj) {
    return <ObjectDiff previous={aObj || {}} target={bObj || {}} side={side} />
  }
  const a = formatCell(previous)
  const b = formatCell(target)
  const mine = side === 'previous' ? a : b
  if (!mine) return <span className="sf-diff-empty">—</span>
  if (a === b) return <span className="sf-diff-text">{mine}</span>
  const parts = diffText(a, b).filter((p) => (side === 'previous' ? p.kind !== 'ins' : p.kind !== 'del'))
  return (
    <span className="sf-diff-text">
      {parts.map((p, i) =>
        p.kind === 'eq' ? (
          <span key={i}>{p.text}</span>
        ) : (
          <span key={i} className={p.kind === 'del' ? 'sf-diff-del' : 'sf-diff-ins'}>
            {p.text}
          </span>
        ),
      )}
    </span>
  )
}
