import { useEffect, useState } from 'react'
import { addTagsToPhotos, getTags, removeTagFromPhotos } from '../api/tags'
import type { TagItem } from '../api/tags'

interface TagAssignDialogProps {
  logicalPhotoIds: number[]
  onClose: () => void
  onApplied: (message: string) => void
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

export function TagAssignDialog({ logicalPhotoIds, onClose, onApplied }: TagAssignDialogProps) {
  const [tags, setTags] = useState<TagItem[]>([])
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    getTags({ sort: 'count' }).then((result) => setTags(result.items)).catch(() => {})
  }, [])

  const matched = tags.find((tag) => tag.name.toLowerCase() === name.trim().toLowerCase())

  const add = async () => {
    const value = name.trim()
    if (!value || busy || logicalPhotoIds.length === 0) return
    setBusy(true)
    setError(null)
    try {
      const result = await addTagsToPhotos({
        logical_photo_ids: logicalPhotoIds,
        tag_id: matched?.id,
        name: matched ? undefined : value,
      })
      onApplied(`已为 ${result.added} 张照片添加标签「${result.tag.name}」` + (result.already ? `，${result.already} 张已有该标签` : ''))
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  const remove = async () => {
    if (!matched || busy) {
      setError('请选择已有标签后再移除')
      return
    }
    setBusy(true)
    setError(null)
    try {
      const result = await removeTagFromPhotos({ logical_photo_ids: logicalPhotoIds, tag_id: matched.id })
      onApplied(`已从 ${result.removed} 张照片移除标签「${matched.name}」`)
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget && !busy) onClose() }}>
      <section className="modal tag-assign-modal" role="dialog" aria-modal="true" aria-labelledby="tag-assign-title">
        <header className="modal-header">
          <div>
            <p className="modal-kicker">已选 {logicalPhotoIds.length} 张照片</p>
            <h2 id="tag-assign-title">加标签</h2>
          </div>
          <button type="button" className="detail-close" onClick={onClose} disabled={busy}>关闭</button>
        </header>
        <div className="modal-body">
          <label className="modal-form">
            标签名称
            <input
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="输入新标签名，或选择已有标签"
              list="tag-assign-suggestions"
              maxLength={40}
              autoComplete="off"
            />
          </label>
          <datalist id="tag-assign-suggestions">
            {tags.map((tag) => (
              <option key={tag.id} value={tag.name}>{tag.photo_count} 张照片</option>
            ))}
          </datalist>
          {tags.length > 0 && (
            <div className="tag-assign-chips">
              {tags.slice(0, 12).map((tag) => (
                <button
                  key={tag.id}
                  type="button"
                  className={'time-chip time-chip-small' + (matched?.id === tag.id ? ' time-chip-active' : '')}
                  onClick={() => setName(tag.name)}
                >
                  # {tag.name} <span className="time-chip-count">{tag.photo_count}</span>
                </button>
              ))}
            </div>
          )}
          {error && <p className="modal-error" role="alert">{error}</p>}
        </div>
        <footer className="modal-footer">
          <button type="button" className="button-secondary" onClick={onClose} disabled={busy}>取消</button>
          <button type="button" className="button-secondary" onClick={() => void remove()} disabled={busy || !matched}>移除标签</button>
          <button type="button" className="button-primary" onClick={() => void add()} disabled={busy || !name.trim()}>
            {busy ? '处理中…' : matched ? '添加已有标签' : '创建并添加'}
          </button>
        </footer>
      </section>
    </div>
  )
}
