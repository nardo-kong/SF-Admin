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
}: {
  id: string
  columns: DtColumn[]
  data: Row[]
  pageLength?: number
  yesCheckmarkMinColumnIndex?: number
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
    apiRef.current = api

    return () => {
      destroyIfInitialised(el)
      apiRef.current = null
    }
  }, [columns, dataForTable, pageLength, yesCheckmarkMinColumnIndex])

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
