import { GROUP_ROW_KEYS, type GroupRowKey } from './workbookSheetColumns'

/** Sortable key from `permission_groups_*_YYYYMMDD_HHMMSS.json` for picking the newest export. */
export function exportOrderingKeyFromFilename(name: string): string {
  const m = name.match(/_(\d{8})_(\d{6})\.json$/i)
  return m ? `${m[1]}${m[2]}` : ''
}

export type PermissionExportJson = {
  exportedAt?: string
  groups?: Array<{ excelRow?: Record<string, unknown> }>
}

export function rowsFromPermissionExportJson(data: unknown): {
  rows: Record<GroupRowKey, string>[]
  exportedAt: string | null
} {
  const d = data as PermissionExportJson
  const exportedAt = typeof d.exportedAt === 'string' ? d.exportedAt : null
  const groups = Array.isArray(d.groups) ? d.groups : []
  const rows: Record<GroupRowKey, string>[] = groups.map((g) => {
    const er = g.excelRow && typeof g.excelRow === 'object' ? g.excelRow : {}
    const row = {} as Record<GroupRowKey, string>
    for (const k of GROUP_ROW_KEYS) {
      const v = er[k]
      if (v == null || v === '') row[k] = ''
      else if (typeof v === 'string') row[k] = v
      else if (typeof v === 'number' || typeof v === 'boolean') row[k] = String(v)
      else row[k] = JSON.stringify(v)
    }
    return row
  })
  return { rows, exportedAt }
}
