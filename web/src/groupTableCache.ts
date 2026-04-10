import type { GroupRowKey } from './workbookSheetColumns'

const DB_NAME = 'sf-admin-local'
const DB_VERSION = 1
const STORE = 'kv'
const KEY_GROUP = 'group_permission_table_v1'

export type GroupTableCache = {
  jsonFile: string
  retrievedAt: string
  rows: Record<GroupRowKey, string>[]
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

export async function loadGroupTableCache(): Promise<GroupTableCache | null> {
  try {
    const db = await openDb()
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, 'readonly')
      const req = tx.objectStore(STORE).get(KEY_GROUP)
      req.onerror = () => reject(req.error)
      req.onsuccess = () => {
        const v = req.result as GroupTableCache | undefined
        resolve(v ?? null)
      }
      tx.oncomplete = () => db.close()
    })
  } catch {
    return null
  }
}

export async function saveGroupTableCache(record: GroupTableCache): Promise<void> {
  const db = await openDb()
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(STORE, 'readwrite')
    tx.onerror = () => reject(tx.error)
    tx.oncomplete = () => {
      db.close()
      resolve()
    }
    tx.objectStore(STORE).put(record, KEY_GROUP)
  })
}
