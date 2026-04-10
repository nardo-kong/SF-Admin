import type { DtColumn } from './workbookSheetColumns'

/** Replace permission-flag `Yes` with a checkmark (table export; matches on-screen matrix). */
export function mapRowYesToCheckmark(row: Record<string, string>): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [k, v] of Object.entries(row)) {
    out[k] = v === 'Yes' ? '\u2713' : v
  }
  return out
}

function escapeCsvCell(value: string): string {
  if (/[",\n\r]/.test(value)) return `"${value.replace(/"/g, '""')}"`
  return value
}

function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.rel = 'noopener'
  a.click()
  URL.revokeObjectURL(url)
}

export function downloadTableCsv(
  columns: DtColumn[],
  rows: Record<string, string>[],
  filenameBase: string,
): void {
  const header = columns.map((c) => escapeCsvCell(c.title)).join(',')
  const body = rows.map((row) =>
    columns.map((c) => escapeCsvCell(row[c.data] ?? '')).join(','),
  )
  const text = '\uFEFF' + [header, ...body].join('\n')
  triggerBlobDownload(new Blob([text], { type: 'text/csv;charset=utf-8' }), `${filenameBase}.csv`)
}

export async function downloadTableXlsx(
  columns: DtColumn[],
  rows: Record<string, string>[],
  filenameBase: string,
  sheetName = 'Export',
): Promise<void> {
  const XLSX = await import('xlsx')
  const aoa: string[][] = [
    columns.map((c) => c.title),
    ...rows.map((row) => columns.map((c) => row[c.data] ?? '')),
  ]
  const ws = XLSX.utils.aoa_to_sheet(aoa)
  const wb = XLSX.utils.book_new()
  const safeName = sheetName.replace(/[[\]:*?/\\]/g, '_').slice(0, 31) || 'Sheet1'
  XLSX.utils.book_append_sheet(wb, ws, safeName)
  XLSX.writeFile(wb, `${filenameBase}.xlsx`)
}
