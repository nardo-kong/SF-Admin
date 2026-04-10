const DB_NAME = 'sf-admin-local'
const DB_VERSION = 1
const STORE = 'kv'
const KEY_ROLE_MATRIX = 'role_matrix_table_v1'

export type RoleMatrixColumn = { key: string; title: string; headerGroup?: string }

/** One role’s permission matrix (layout v3); use the picker to choose which block to show. */
export type RoleMatrixPerRole = {
  roleName: string
  rows: Record<string, string>[]
  error?: string
}

export type RoleMatrixCache = {
  jsonFile: string
  retrievedAt: string
  columns: RoleMatrixColumn[]
  /** Merged rows across roles (same as server JSON `rows`); v3 UI uses roleMatrices + picker. */
  rows: Record<string, string>[]
  /** layout 2 = legacy grouped header; 3 = per-role matrices + flat columns in UI */
  layoutVersion?: number
  /** Present on v3 exports from the server */
  roleMatrices?: RoleMatrixPerRole[]
  roleFilter?: string | null
  roleNames?: string[] | null
  /** Server export diagnostics (OData probes, hints) when rows are empty or for debugging */
  diagnostics?: Record<string, unknown> | null
  /** Server SF_RBP_MAX_ROLES cap (null in JSON = unlimited) */
  roleExportCap?: number | null
}

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION)
    req.onerror = () => reject(req.error ?? new Error('indexedDB open failed'))
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains(STORE)) {
        db.createObjectStore(STORE)
      }
    }
    req.onsuccess = () => resolve(req.result)
  })
}

export async function loadRoleMatrixCache(): Promise<RoleMatrixCache | null> {
  try {
    const db = await openDb()
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, 'readonly')
      const req = tx.objectStore(STORE).get(KEY_ROLE_MATRIX)
      req.onerror = () => reject(req.error)
      req.onsuccess = () => {
        const v = req.result as RoleMatrixCache | undefined
        resolve(v ?? null)
      }
      tx.oncomplete = () => db.close()
    })
  } catch {
    return null
  }
}

export async function saveRoleMatrixCache(record: RoleMatrixCache): Promise<void> {
  const db = await openDb()
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(STORE, 'readwrite')
    tx.onerror = () => reject(tx.error)
    tx.oncomplete = () => {
      db.close()
      resolve()
    }
    tx.objectStore(STORE).put(record, KEY_ROLE_MATRIX)
  })
}
