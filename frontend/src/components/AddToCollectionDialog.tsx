import { useEffect, useState } from 'react'
import { addAlbumPhotos, createAlbum, getAlbums } from '../api/albums'
import { addTripPhotos, createTrip, getTrips } from '../api/trips'
import type { AlbumItem } from '../types/album'
import type { TripItem } from '../types/trip'

interface AddToCollectionDialogProps {
  kind: 'album' | 'trip'
  logicalPhotoIds: number[]
  onClose: () => void
  onApplied: (message: string) => void
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

export function AddToCollectionDialog({ kind, logicalPhotoIds, onClose, onApplied }: AddToCollectionDialogProps) {
  const [items, setItems] = useState<(AlbumItem | TripItem)[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [newName, setNewName] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    const request = kind === 'album'
      ? getAlbums({ page: 1, pageSize: 50 }).then((page) => page.items as (AlbumItem | TripItem)[])
      : getTrips({ page: 1, pageSize: 50 }).then((page) => page.items as (AlbumItem | TripItem)[])
    request
      .then((loaded) => {
        if (!cancelled) setItems(loaded)
      })
      .catch((caught: unknown) => {
        if (!cancelled) setError(errorMessage(caught))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => { cancelled = true }
  }, [kind])

  const noun = kind === 'album' ? '相册' : '旅行'

  const apply = async () => {
    if (busy || logicalPhotoIds.length === 0) return
    setBusy(true)
    setError(null)
    try {
      let targetId = selectedId
      if (targetId === null && newName.trim()) {
        if (kind === 'album') {
          const created = await createAlbum({ name: newName.trim() })
          targetId = created.id
        } else {
          const created = await createTrip({ name: newName.trim() })
          targetId = created.id
        }
      }
      if (targetId === null) {
        setError(`请选择已有${noun}，或输入新的名称。`)
        return
      }
      const result = kind === 'album'
        ? await addAlbumPhotos(targetId, logicalPhotoIds)
        : await addTripPhotos(targetId, logicalPhotoIds)
      onApplied(`已添加 ${result.added} 张照片到${noun}`)
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <section className="modal" role="dialog" aria-modal="true" aria-labelledby="add-collection-title">
        <header className="modal-header">
          <h2 id="add-collection-title">将 {logicalPhotoIds.length} 张照片加入{kind === 'album' ? '相册' : '旅行'}</h2>
          <button type="button" className="detail-close" onClick={onClose}>关闭</button>
        </header>

        <div className="modal-body">
          {loading ? (
            <p className="modal-hint" role="status">正在加载{kind === 'album' ? '相册' : '旅行'}…</p>
          ) : items.length === 0 ? (
            <p className="modal-hint">还没有{kind === 'album' ? '相册' : '旅行'}，可在下方新建。</p>
          ) : (
            <ul className="place-option-list">
              {items.map((item) => (
                <li key={item.id}>
                  <button
                    type="button"
                    className={`place-option${selectedId === item.id ? ' place-option-selected' : ''}`}
                    onClick={() => {
                      setSelectedId(selectedId === item.id ? null : item.id)
                      setNewName('')
                    }}
                  >
                    <span>{item.name}</span>
                    <span className="place-option-meta">{item.photo_count} 张照片</span>
                  </button>
                </li>
              ))}
            </ul>
          )}

          <div className="modal-divider">或新建{kind === 'album' ? '相册' : '旅行'}</div>
          <label>
            名称
            <input
              value={newName}
              onChange={(event) => {
                setNewName(event.target.value)
                if (event.target.value) setSelectedId(null)
              }}
              placeholder={kind === 'album' ? '新相册名称' : '新旅行名称'}
              maxLength={200}
            />
          </label>

          {error && <p className="modal-error" role="alert">{error}</p>}
        </div>

        <footer className="modal-footer">
          <button type="button" className="button-secondary" onClick={onClose}>取消</button>
          <button
            type="button"
            className="button-primary"
            disabled={busy || (selectedId === null && !newName.trim())}
            onClick={() => void apply()}
          >
            {busy ? '正在添加…' : `加入${noun}`}
          </button>
        </footer>
      </section>
    </div>
  )
}
