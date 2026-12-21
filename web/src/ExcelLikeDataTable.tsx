/**
 * DataTables 2 (datatables.net 2.x + datatables.net-dt styling).
 * Uses the `layout` option for controls; legacy `dom` is not used.
 * @see https://datatables.net/manual/install
 */
import { useEffect, useRef } from 'react'
import type { Api, Config } from 'datatables.net'
import DataTable from 'datatables.net-dt'
import type { DtColumn } from './workbookSheetColumns'

import 'datatables.net-dt/css/dataTables.dataTables.css'

type Row = Record<string, string>

/** Stable reference so `data={[]}` from `rows ?? []` does not retrigger effects every render. */
const EMPTY_DT_ROWS: Row[] = []

/** DataTables 2 control grid (default feature positions). */
const DT2_LAYOUT: NonNullable<Config['layout']> = {
  topStart: 'pageLength',
  topEnd: 'search',
  bottomStart: 'info',
  bottomEnd: 'paging',
}

function resetTableShell(table: HTMLTableElement): void {
  table.innerHTML = '<thead><tr></tr></thead><tbody></tbody>'
}

function destroyIfInitialised(table: HTMLTableElement): void {
  if (!DataTable.isDataTable(table)) return
  new DataTable.Api(table).destroy()
  resetTableShell(table)
}

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function yesCellHtml(): string {
  return '<span class="rbp-check" title="Yes" aria-label="Yes">\u2713</span>'
}

function escapeRegex(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function enumOptions(data: Row[], key: string, cap = 40): string[] | null {
  const seen = new Set<string>()
  for (const row of data) {
    seen.add(row[key] ?? '')
    if (seen.size > cap) return null
  }
  if (seen.size < 2) return null
  return [...seen].sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' }))
}

function attachColumnFilters(api: Api<Row>, columns: DtColumn[], data: Row[]): void {
  const header = api.table().header() as HTMLElement | null
  if (!header) return
  if (header.querySelector('tr.dt-filter-row')) return
  const filterRow = document.createElement('tr')
  filterRow.className = 'dt-filter-row'
  columns.forEach((col, idx) => {
    const th = document.createElement('th')
    th.addEventListener('click', (e) => e.stopPropagation())
    const opts = enumOptions(data, col.data)
    if (opts) {
      const select = document.createElement('select')
      select.setAttribute('aria-label', `Filter ${col.title}`)
      const all = document.createElement('option')
      all.value = ''
      all.textContent = 'All'
      select.appendChild(all)
      for (const v of opts) {
        const o = document.createElement('option')
        o.value = v
        o.textContent = v === '' ? '(blank)' : v
        select.appendChild(o)
      }
      select.addEventListener('change', () => {
        const val = select.value
        if (!val) {
          api.column(idx).search('').draw()
          return
        }
        api.column(idx).search(`^${escapeRegex(val)}$`, true, false).draw()
      })
      th.appendChild(select)
    } else {
      const input = document.createElement('input')
      input.type = 'search'
      input.placeholder = 'Filter'
      input.setAttribute('aria-label', `Filter ${col.title}`)
      input.addEventListener('click', (e) => e.stopPropagation())
      input.addEventListener('input', () => {
        api.column(idx).search(input.value).draw()
      })
      th.appendChild(input)
    }
    filterRow.appendChild(th)
  })
  header.appendChild(filterRow)
}

function buildConfig(
  columns: DtColumn[],
  data: Row[],
  pageLength: number,
  yesCheckmarkMinColumnIndex?: number,
): Config {
  const n = columns.length
  const fieldTargets =
    yesCheckmarkMinColumnIndex != null && n > yesCheckmarkMinColumnIndex
      ? Array.from({ length: n - yesCheckmarkMinColumnIndex }, (_, i) => i + yesCheckmarkMinColumnIndex)
      : []

  return {
    data,
    columns: columns.map((c) => ({ data: c.data, title: c.title })),
    layout: DT2_LAYOUT,
    pageLength,
    lengthMenu: [
      [10, 25, 50, 100, 250, -1],
      [10, 25, 50, 100, 250, 'All'],
    ],
    order: [[0, 'asc']],
    orderCellsTop: true,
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
  }
}

export function ExcelLikeDataTable({
  id,
  columns,
  data,
  pageLength = 25,
  /** If set (e.g. 3), columns at this index and to the right render `Yes` as a checkmark. */
  yesCheckmarkMinColumnIndex,
  columnFilters = false,
}: {
  id: string
  columns: DtColumn[]
  data: Row[]
  pageLength?: number
  yesCheckmarkMinColumnIndex?: number
  columnFilters?: boolean
}) {
  const tableRef = useRef<HTMLTableElement>(null)
  const apiRef = useRef<Api<Row> | null>(null)
  const dataForTable = data.length === 0 ? EMPTY_DT_ROWS : data

  useEffect(() => {
    const el = tableRef.current
    if (!el) return

    destroyIfInitialised(el)
    apiRef.current = null

    const api = new DataTable(
      el,
      buildConfig(columns, dataForTable, pageLength, yesCheckmarkMinColumnIndex),
    ) as Api<Row>
    if (columnFilters) attachColumnFilters(api, columns, dataForTable)
    apiRef.current = api

    return () => {
      destroyIfInitialised(el)
      apiRef.current = null
    }
  }, [columns, dataForTable, pageLength, yesCheckmarkMinColumnIndex, columnFilters])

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
