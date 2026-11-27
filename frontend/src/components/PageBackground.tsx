import { useEffect, useRef, useState } from 'react'
import type { ChangeEvent } from 'react'

const DB_NAME = 'photolibrary-ui'
const STORE = 'settings'
const KEY = 'page-background'
const MAX_BYTES = 40 * 1024 * 1024
const BG_EVENT = 'photolibrary:bg-change'

interface BgState {
  url: string | null
  busy: boolean
  message: string | null
}

let sharedState: BgState = { url: null, busy: false, message: null }
let initialized = false
let dbHandle: IDBDatabase | null = null
let activeObjectUrl: string | null = null
let toastTimer: number | null = null

function emit(patch: Partial<BgState>) {
  sharedState = { ...sharedState, ...patch }
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.hasBg = sharedState.url ? 'true' : 'false'
  }
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(BG_EVENT, { detail: sharedState }))
  }
}

function flashMessage(text: string) {
  if (toastTimer !== null && typeof window !== 'undefined') {
    window.clearTimeout(toastTimer)
  }
  emit({ message: text })
  if (typeof window !== 'undefined') {
    toastTimer = window.setTimeout(() => {
      emit({ message: null })
      toastTimer = null
    }, 3200)
  }
}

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

function ensureLoaded() {
  if (initialized || typeof indexedDB === 'undefined') return
  initialized = true
  openDb()
    .then(async (db) => {
      dbHandle = db
      const blob = await readBlob(db)
      if (blob) {
        if (activeObjectUrl) URL.revokeObjectURL(activeObjectUrl)
        activeObjectUrl = URL.createObjectURL(blob)
        emit({ url: activeObjectUrl })
      } else {
        emit({ url: null })
      }
    })
    .catch(() => {
      emit({ url: null })
    })
}

function useBgState(): BgState {
  const [state, setState] = useState<BgState>(() => sharedState)
  useEffect(() => {
    ensureLoaded()
    setState(sharedState)
    const onUpdate = () => setState(sharedState)
    window.addEventListener(BG_EVENT, onUpdate)
    return () => window.removeEventListener(BG_EVENT, onUpdate)
  }, [])
  return state
}

export function PageBackground() {
  const { url } = useBgState()
  if (!url) return null
  return (
    <>
      <div className="page-background" style={{ backgroundImage: `url(${url})` }} aria-hidden="true" />
      <div className="page-background-shade" aria-hidden="true" />
    </>
  )
}

export function PageBackgroundControl() {
  const { url, busy, message } = useBgState()
  const inputRef = useRef<HTMLInputElement | null>(null)

  const choose = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    if (!file.type.startsWith('image/')) {
      flashMessage('请选择图片文件')
      return
    }
    if (file.size > MAX_BYTES) {
      flashMessage('图片超过 40MB，请选择更小的文件')
      return
    }
    emit({ busy: true })
    try {
      const db = dbHandle ?? (await openDb())
      dbHandle = db
      await writeBlob(db, file)
      if (activeObjectUrl) URL.revokeObjectURL(activeObjectUrl)
      activeObjectUrl = URL.createObjectURL(file)
      emit({ url: activeObjectUrl, busy: false })
      flashMessage('全屏背景已更新')
    } catch {
      emit({ busy: false })
      flashMessage('背景保存失败')
    }
  }

  const remove = async () => {
    emit({ busy: true })
    try {
      const db = dbHandle ?? (await openDb())
      dbHandle = db
      await deleteBlob(db)
      if (activeObjectUrl) URL.revokeObjectURL(activeObjectUrl)
      activeObjectUrl = null
      emit({ url: null, busy: false })
      flashMessage('已恢复默认背景')
    } catch {
      emit({ busy: false })
      flashMessage('移除背景失败')
    }
  }

  return (
    <div className="header-tools bg-tools" role="group" aria-label="全屏背景设置">
      <input
        ref={inputRef}
        type="file"
        accept="image/*"
        hidden
        aria-label="选择全屏背景图片"
        onChange={(event) => void choose(event)}
      />
      <button
        type="button"
        className={`layout-toggle-button bg-toggle-button${url ? ' layout-toggle-active' : ''}`}
        onClick={() => inputRef.current?.click()}
        disabled={busy}
        title={url ? '更换全屏背景图片（原图仅存本机浏览器）' : '设置全屏背景图片（原图仅存本机浏览器）'}
        aria-label={url ? '更换全屏背景' : '设置全屏背景'}
      >
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
          <rect x="3" y="4" width="18" height="16" rx="2.5" />
          <circle cx="8.5" cy="9.5" r="1.6" />
          <path d="m21 16-5.2-5.2L9 17.6l-2.2-2.2L3 19" />
        </svg>
        <span className="layout-toggle-label">{url ? '更换背景' : '设置背景'}</span>
      </button>
      {url && (
        <button
          type="button"
          className="layout-toggle-button bg-remove-button"
          onClick={() => void remove()}
          disabled={busy}
          title="移除全屏背景"
          aria-label="移除全屏背景"
        >
          ×
        </button>
      )}
      {message && (
        <span className="bg-toast-pill" role="status">
          {message}
        </span>
      )}
    </div>
  )
}
