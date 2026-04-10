/**
 * Column definitions aligned with `template_workbook.xlsx` (see scripts/create_template_workbook.py).
 * Group / Permission Group data keys match `excelRow` objects from the OData export JSON.
 */

export type DtColumn = { data: string; title: string }

export const HOME_DT_COLUMNS: DtColumn[] = [
  { data: 'section', title: 'Section' },
  { data: 'description', title: 'Description' },
]

/** Keys present on each `excelRow` from permission group export JSON. */
export const GROUP_ROW_KEYS = [
  'groupName',
  'grantedTarget',
  'userType',
  'staticOrDynamic',
  'locked',
  'includePeoplePool',
  'includeValues',
  'excludePeoplePool',
  'excludeValues',
  'comments',
] as const

export type GroupRowKey = (typeof GROUP_ROW_KEYS)[number]

export const GROUP_DT_COLUMNS: DtColumn[] = [
  { data: 'groupName', title: 'Group Name' },
  { data: 'grantedTarget', title: 'Granted / Target' },
  { data: 'userType', title: 'User Type' },
  { data: 'staticOrDynamic', title: 'Static Or Dynamic' },
  { data: 'locked', title: 'Locked' },
  { data: 'includePeoplePool', title: 'Include — People Pool' },
  { data: 'includeValues', title: 'Include — Values' },
  { data: 'excludePeoplePool', title: 'Exclude — People Pool' },
  { data: 'excludeValues', title: 'Exclude — Values' },
  { data: 'comments', title: 'Comments' },
]

export const SETTINGS_DT_COLUMNS: DtColumn[] = [
  { data: 'category', title: 'Category' },
  { data: 'settingKey', title: 'Setting Key' },
  { data: 'value', title: 'Value' },
  { data: 'lastChanged', title: 'Last Changed' },
  { data: 'notes', title: 'Notes' },
]
