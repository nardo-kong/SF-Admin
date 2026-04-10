import type { RoleMatrixColumn, RoleMatrixPerRole } from './roleMatrixCache'
import type { DtColumn } from './workbookSheetColumns'

function isRecord(x: unknown): x is Record<string, unknown> {
  return typeof x === 'object' && x !== null && !Array.isArray(x)
}

function parseColumnMeta(x: unknown): RoleMatrixColumn | null {
  if (!isRecord(x)) return null
  const key = typeof x.key === 'string' ? x.key : ''
  if (!key) return null
  const title = typeof x.title === 'string' && x.title ? x.title : key
  const headerGroup = typeof x.headerGroup === 'string' && x.headerGroup ? x.headerGroup : undefined
  return headerGroup ? { key, title, headerGroup } : { key, title }
}

function parseRoleMatrixBlock(
  x: unknown,
  columns: RoleMatrixColumn[],
): RoleMatrixPerRole | null {
  if (!isRecord(x)) return null
  const roleName = typeof x.roleName === 'string' ? x.roleName : ''
  if (!roleName) return null
  const rowArr = x.rows
  if (!Array.isArray(rowArr)) return null
  const err = typeof x.error === 'string' && x.error ? x.error : undefined
  const rows: Record<string, string>[] = rowArr
    .filter((row): row is Record<string, unknown> => isRecord(row))
    .map((row) => {
      const out: Record<string, string> = {}
      for (const c of columns) {
        const v = row[c.key]
        out[c.key] = v == null ? '' : String(v)
      }
      return out
    })
  return { roleName, rows, error: err }
}

function parseLayoutMatrixPayload(
  raw: Record<string, unknown>,
  layoutVersion: 2 | 3,
): {
  columns: RoleMatrixColumn[]
  dtColumns: DtColumn[]
  rows: Record<string, string>[]
  roleMatrices: RoleMatrixPerRole[] | null
  exportedAt: string | null
  roleFilter: string | null
  roleNames: string[] | null
  diagnostics: Record<string, unknown> | null
  roleExportCap: number | null
} {
  const colArr = raw.columns
  if (!Array.isArray(colArr)) {
    throw new Error(`Invalid RBP matrix export (v${layoutVersion}): missing columns array`)
  }
  const columns: RoleMatrixColumn[] = colArr
    .map(parseColumnMeta)
    .filter((c): c is RoleMatrixColumn => c != null)
  if (columns.length === 0) {
    throw new Error(`Invalid RBP matrix export (v${layoutVersion}): no columns`)
  }
  const dtColumns: DtColumn[] = columns.map((c) => ({ data: c.key, title: c.title }))
  const rowArr = raw.rows
  if (!Array.isArray(rowArr)) {
    throw new Error(`Invalid RBP matrix export (v${layoutVersion}): missing rows array`)
  }
  const rows: Record<string, string>[] = rowArr
    .filter((row): row is Record<string, unknown> => isRecord(row))
    .map((row) => {
      const out: Record<string, string> = {}
      for (const c of columns) {
        const v = row[c.key]
        out[c.key] = v == null ? '' : String(v)
      }
      return out
    })
  let roleMatrices: RoleMatrixPerRole[] | null = null
  if (layoutVersion === 3) {
    const rm = raw.roleMatrices
    if (!Array.isArray(rm)) {
      throw new Error('Invalid RBP matrix export (v3): missing roleMatrices array')
    }
    roleMatrices = rm
      .map((b) => parseRoleMatrixBlock(b, columns))
      .filter((b): b is RoleMatrixPerRole => b != null)
  }
  const exportedAt = typeof raw.exportedAt === 'string' ? raw.exportedAt : null
  const roleFilter = typeof raw.roleFilter === 'string' ? raw.roleFilter : null
  const rn = raw.roleNames
  const roleNames =
    Array.isArray(rn) && rn.every((x) => typeof x === 'string') ? (rn as string[]) : null
  const diag = raw.diagnostics
  const diagnostics = isRecord(diag) ? (diag as Record<string, unknown>) : null
  const capRaw = raw.roleExportCap
  const roleExportCap = typeof capRaw === 'number' && Number.isFinite(capRaw) ? capRaw : null
  return {
    columns,
    dtColumns,
    rows,
    roleMatrices,
    exportedAt,
    roleFilter,
    roleNames,
    diagnostics,
    roleExportCap,
  }
}

/** Parse workplace JSON from `run_rbp_matrix_export` for the Role Settings matrix table. */
export function rowsFromRbpMatrixJson(raw: unknown): {
  columns: RoleMatrixColumn[]
  dtColumns: DtColumn[]
  rows: Record<string, string>[]
  exportedAt: string | null
  layoutVersion: number | null
  roleFilter: string | null
  roleNames: string[] | null
  diagnostics: Record<string, unknown> | null
  roleExportCap: number | null
  roleMatrices: RoleMatrixPerRole[] | null
} {
  if (!isRecord(raw)) {
    throw new Error('Invalid RBP matrix export: expected object')
  }
  const exportedAtTop = typeof raw.exportedAt === 'string' ? raw.exportedAt : null
  const layoutVersion = typeof raw.layoutVersion === 'number' ? raw.layoutVersion : null

  if (layoutVersion === 3) {
    const p = parseLayoutMatrixPayload(raw, 3)
    return {
      columns: p.columns,
      dtColumns: p.dtColumns,
      rows: p.rows,
      exportedAt: p.exportedAt ?? exportedAtTop,
      layoutVersion: 3,
      roleFilter: p.roleFilter,
      roleNames: p.roleNames,
      diagnostics: p.diagnostics,
      roleExportCap: p.roleExportCap,
      roleMatrices: p.roleMatrices,
    }
  }

  if (layoutVersion === 2) {
    const p = parseLayoutMatrixPayload(raw, 2)
    return {
      columns: p.columns,
      dtColumns: p.dtColumns,
      rows: p.rows,
      exportedAt: p.exportedAt ?? exportedAtTop,
      layoutVersion: 2,
      roleFilter: p.roleFilter,
      roleNames: p.roleNames,
      diagnostics: p.diagnostics,
      roleExportCap: p.roleExportCap,
      roleMatrices: null,
    }
  }

  const roles = raw.roles
  if (!Array.isArray(roles)) {
    throw new Error('Invalid RBP matrix export: missing roles array (expected v1 or layoutVersion 2–3)')
  }
  const columns: RoleMatrixColumn[] = [
    { key: 'permission', title: 'Permission setting' },
    ...roles
      .filter((r): r is Record<string, unknown> => isRecord(r))
      .map((r) => ({
        key: String(r.key ?? ''),
        title: String(r.title ?? r.key ?? ''),
      }))
      .filter((c) => c.key.length > 0),
  ]
  const dtColumns: DtColumn[] = columns.map((c) => ({ data: c.key, title: c.title }))

  const rowArr = raw.rows
  if (!Array.isArray(rowArr)) {
    throw new Error('Invalid RBP matrix export: missing rows array')
  }
  const rows: Record<string, string>[] = rowArr
    .filter((row): row is Record<string, unknown> => isRecord(row))
    .map((row) => {
      const out: Record<string, string> = {}
      for (const c of columns) {
        const v = row[c.key]
        out[c.key] = v == null ? '' : String(v)
      }
      return out
    })

  const roleNames =
    columns.length > 1
      ? columns.slice(1).map((c) => c.title)
      : null

  return {
    columns,
    dtColumns,
    rows,
    exportedAt: exportedAtTop,
    layoutVersion: layoutVersion ?? 1,
    roleFilter: null,
    roleNames,
    diagnostics: null,
    roleExportCap: null,
    roleMatrices: null,
  }
}
