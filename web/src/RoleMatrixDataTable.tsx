/**
 * Role matrix (layout v2): two-row thead — dimension long labels + role groups (colspan),
 * then short dimension labels + per-field columns. Flag cells render "Yes" as a checkmark.
 */
import { useEffect, useRef } from 'react'
import type { Api, Config } from 'datatables.net'
import DataTable from 'datatables.net-dt'
import type { RoleMatrixColumn } from './roleMatrixCache'

import 'datatables.net-dt/css/dataTables.dataTables.css'

type Row = Record<string, string>

const EMPTY_DT_ROWS: Row[] = []

const DT2_LAYOUT: NonNullable<Config['layout']> = {
  topStart: 'pageLength',
  topEnd: 'search',
  bottomStart: 'info',
  bottomEnd: 'paging',
}

/** Row-1 labels for section / permission (matches Permission Setting–style matrix). */
const SECTION_FILTER_ROW1 = 'Process bundle section filter'
const PERMISSION_FILTER_ROW1 = 'Permission filter'

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function resetTableShell(table: HTMLTableElement): void {
  table.innerHTML = '<thead><tr></tr></thead><tbody></tbody>'
}

function destroyIfInitialised(table: HTMLTableElement): void {
  if (!DataTable.isDataTable(table)) return
  new DataTable.Api(table).destroy()
  resetTableShell(table)
}

function groupFieldColumns(
  fields: RoleMatrixColumn[],
): { groupTitle: string; cols: RoleMatrixColumn[] }[] {
  const groups: { groupTitle: string; cols: RoleMatrixColumn[] }[] = []
  for (const c of fields) {
    const g = (c.headerGroup && c.headerGroup.trim()) || 'Role'
    const last = groups[groups.length - 1]
    if (last && last.groupTitle === g) {
      last.cols.push(c)
    } else {
      groups.push({ groupTitle: g, cols: [c] })
    }
  }
  return groups
}

/** Inner HTML for `<thead>`: two `<tr>` rows, no `<thead>` wrapper. */
function buildTheadRowsHtml(columns: RoleMatrixColumn[]): string {
  const dim = columns.slice(0, 3)
  const fields = columns.slice(3)
  const groups = groupFieldColumns(fields)

  let tr1 = '<tr>'
  tr1 += `<th rowspan="2" class="rbp-dim-corner">${escapeHtml(dim[0].title)}</th>`
  tr1 += `<th class="rbp-dim-long">${escapeHtml(SECTION_FILTER_ROW1)}</th>`
  tr1 += `<th class="rbp-dim-long">${escapeHtml(PERMISSION_FILTER_ROW1)}</th>`
  for (const g of groups) {
    tr1 += `<th colspan="${g.cols.length}" class="rbp-role-banner">${escapeHtml(g.groupTitle)}</th>`
  }
  tr1 += '</tr>'

  let tr2 = '<tr>'
  tr2 += `<th>${escapeHtml(dim[1].title)}</th>`
  tr2 += `<th>${escapeHtml(dim[2].title)}</th>`
  for (const c of fields) {
    tr2 += `<th>${escapeHtml(c.title)}</th>`
  }
  tr2 += '</tr>'

  return tr1 + tr2
}

function yesCellHtml(): string {
  return '<span class="rbp-check" title="Yes" aria-label="Yes">\u2713</span>'
}

function buildConfig(
  tableEl: HTMLTableElement,
  columns: RoleMatrixColumn[],
  data: Row[],
  pageLength: number,
): Config {
  const n = columns.length
  const fieldTargets = n > 3 ? Array.from({ length: n - 3 }, (_, i) => i + 3) : []

  return {
    data,
    columns: columns.map((c) => ({ data: c.key, title: '', defaultContent: '' })),
    layout: DT2_LAYOUT,
    pageLength,
    lengthMenu: [
      [10, 25, 50, 100, 250, -1],
      [10, 25, 50, 100, 250, 'All'],
    ],
    order: [[0, 'asc']],
    scrollX: true,
    autoWidth: false,
    deferRender: true,
    columnDefs:
      fieldTargets.length > 0
        ? [
            {
              targets: fieldTargets,
              render(data: unknown, type: string) {
                const s = data == null ? '' : String(data)
                if (type === 'sort' || type === 'type') {
                  return s === 'Yes' ? '\u0001' : s
                }
                if (s === 'Yes') {
                  return yesCellHtml()
                }
                return escapeHtml(s)
              },
            },
          ]
        : [],
    initComplete: () => {
      const thead = tableEl.querySelector('thead')
      if (!thead || columns.length < 3) return
      if (columns.length === 3) {
        thead.innerHTML = `<tr>${columns.map((c) => `<th>${escapeHtml(c.title)}</th>`).join('')}</tr>`
        return
      }
      thead.innerHTML = buildTheadRowsHtml(columns)
    },
  }
}

export function RoleMatrixDataTable({
  id,
  columns,
  data,
  pageLength = 25,
}: {
  id: string
  columns: RoleMatrixColumn[]
  data: Row[]
  pageLength?: number
}) {
  const tableRef = useRef<HTMLTableElement>(null)
  const apiRef = useRef<Api<Row> | null>(null)
  const dataForTable = data.length === 0 ? EMPTY_DT_ROWS : data

  useEffect(() => {
    const el = tableRef.current
    if (!el) return

    destroyIfInitialised(el)
    apiRef.current = null

    const api = new DataTable(el, buildConfig(el, columns, dataForTable, pageLength)) as Api<Row>
    apiRef.current = api

    return () => {
      destroyIfInitialised(el)
      apiRef.current = null
    }
  }, [columns, dataForTable, pageLength])

  return (
    <div className="dt-zinc-wrap w-full overflow-x-auto text-sm">
      <table
        id={id}
        ref={tableRef}
        className="display nowrap hover w-full"
        width="100%"
      >
        <thead>
          <tr />
        </thead>
        <tbody />
      </table>
    </div>
  )
}
