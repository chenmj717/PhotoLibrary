import { useEffect, useRef, useState } from 'react'
import type { ChangeEvent } from 'react'

const DB_NAME = 'photolibrary-ui'
const STORE = 'settings'
const KEY = 'page-background'
const MAX_BYTES = 40 * 1024 * 1024

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 1)
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains(STORE)) request.result.createObjectStore(STORE)
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

function readBlob(db: IDBDatabase): Promise<Blob | null> {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, 'readonly')
    const request = tx.objectStore(STORE).get(KEY)
    request.onsuccess = () => resolve(request.result instanceof Blob ? request.result : null)
    request.onerror = () => reject(request.error)
  })
}

function writeBlob(db: IDBDatabase, blob: Blob): Promise<void> {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, 'readwrite')
    tx.objectStore(STORE).put(blob, KEY)
    tx.oncomplete = () => resolve()
    tx.onerror = () => reject(tx.error)
  })
}

function deleteBlob(db: IDBDatabase): Promise<void> {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, 'readwrite')
    tx.objectStore(STORE).delete(KEY)
    tx.oncomplete = () => resolve()
    tx.onerror = () => reject(tx.error)
  })
}

export function PageBackground() {
  const [url, setUrl] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement | null>(null)
  const dbRef = useRef<IDBDatabase | null>(null)
  const urlRef = useRef<string | null>(null)

  useEffect(() => {
    let cancelled = false
    openDb()
      .then(async (db) => {
        dbRef.current = db
        const blob = await readBlob(db)
        if (!cancelled && blob) {
          const next = URL.createObjectURL(blob)
          urlRef.current = next
          setUrl(next)
        }
      })
      .catch(() => {})
    return () => {
      cancelled = true
      if (urlRef.current) URL.revokeObjectURL(urlRef.current)
      dbRef.current?.close()
    }
  }, [])

  const choose = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    if (!file.type.startsWith('image/')) { setMessage('请选择图片文件'); return }
    if (file.size > MAX_BYTES) { setMessage('图片超过 40MB，请选择更小的文件'); return }
    setBusy(true)
    try {
      const db = dbRef.current ?? await openDb()
      dbRef.current = db
      await writeBlob(db, file)
      if (urlRef.current) URL.revokeObjectURL(urlRef.current)
      const next = URL.createObjectURL(file)
      urlRef.current = next
      setUrl(next)
      setMessage('背景已更新（保存原图）')
    } catch {
      setMessage('背景保存失败')
    } finally { setBusy(false) }
  }

  const remove = async () => {
    const db = dbRef.current
    if (!db) return
    setBusy(true)
    try {
      await deleteBlob(db)
      if (urlRef.current) URL.revokeObjectURL(urlRef.current)
      urlRef.current = null
      setUrl(null)
      setMessage('背景已移除')
    } catch { setMessage('移除失败') } finally { setBusy(false) }
  }

  return (
    <>
      {url && <div className="page-background" style={{ backgroundImage: 'url(' + url + ')' }} aria-hidden="true" />}
      {url && <div className="page-background-shade" aria-hidden="true" />}
      <div className="page-background-tools">
        <input ref={inputRef} type="file" accept="image/*" hidden onChange={(event) => void choose(event)} />
        <button type="button" className="button-secondary" onClick={() => inputRef.current?.click()} disabled={busy}>
          {url ? '更换全屏背景' : '设置全屏背景'}
        </button>
        {url && <button type="button" className="button-secondary" onClick={() => void remove()} disabled={busy}>移除</button>}
        {message && <span className="settings-note">{message}</span>}
      </div>
    </>
  )
}
