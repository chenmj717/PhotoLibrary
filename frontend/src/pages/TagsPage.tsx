import { useCallback, useEffect, useState } from 'react'
import { createTag, deleteTag, getTags, renameTag } from '../api/tags'
import { acceptAutoTagSuggestions, getAutoTagSuggestions, rejectAutoTagSuggestions } from '../api/autoTagging'
import type { SuggestionSummary } from '../api/autoTagging'
import type { TagItem } from '../api/tags'

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

export function TagsPage({ active }: { active: boolean }) {
  const [tags, setTags] = useState<TagItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [newName, setNewName] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [suggestions, setSuggestions] = useState<SuggestionSummary[]>([])
  const [pendingPhotos, setPendingPhotos] = useState(0)
  const [suggestionBusy, setSuggestionBusy] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const result = await getTags({ q: query.trim() || undefined, sort: 'count' })
      setTags(result.items)
      const suggested = await getAutoTagSuggestions().catch(() => ({ items: [], total: 0, pending_photos: 0 }))
      setSuggestions(suggested.items)
      setPendingPhotos(suggested.pending_photos)
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setLoading(false)
    }
  }, [query])

  useEffect(() => {
    if (active) void load()
  }, [active, load])

  const create = async () => {
    const name = newName.trim()
    if (!name || busy) return
    setBusy(true)
    setMessage(null)
    try {
      const result = await createTag(name)
      setNewName('')
      setMessage(result.created ? `已创建标签「${result.tag.name}」` : `标签「${result.tag.name}」已存在`)
      await load()
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  const rename = async (tag: TagItem) => {
    const next = window.prompt('重命名标签', tag.name)
    if (next === null) return
    const name = next.trim()
    if (!name || name === tag.name) return
    try {
      await renameTag(tag.id, name)
      setMessage(`标签已重命名为「${name}」`)
      await load()
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    }
  }

  const remove = async (tag: TagItem) => {
    if (!window.confirm(`确定删除标签「${tag.name}」吗？照片本身不会被删除。`)) return
    try {
      const result = await deleteTag(tag.id)
      setMessage(`已删除标签「${tag.name}」，解除 ${result.unlinked} 张照片的关联`)
      await load()
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    }
  }

  const acceptSuggestions = async (names?: string[]) => {
    if (suggestionBusy) return
    setSuggestionBusy(true)
    try {
      const result = await acceptAutoTagSuggestions(names && names.length > 0 ? { names } : { names: suggestions.map((item) => item.name) })
      setMessage('已接受 ' + result.accepted + ' 条自动标签建议，新增 ' + result.tags_created + ' 个标签，关联 ' + result.photos_linked + ' 张照片')
      await load()
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setSuggestionBusy(false)
    }
  }

  const rejectSuggestions = async (names?: string[]) => {
    if (suggestionBusy) return
    setSuggestionBusy(true)
    try {
      const result = await rejectAutoTagSuggestions(names && names.length > 0 ? { names } : { names: suggestions.map((item) => item.name) })
      setMessage('已忽略 ' + result.rejected + ' 条自动标签建议')
      await load()
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setSuggestionBusy(false)
    }
  }

  const openTag = (tag: TagItem) => {
    window.location.hash = `#/library?tag=${tag.id}`
  }

  return (
    <main className="main-content tags-page" data-view="tags">
      <div className="library-heading">
        <div>
          <p className="eyebrow">PhotoLibrary</p>
          <h1>标签</h1>
          <p className="page-subtitle">用标签跨时间、跨地点整理照片；点击标签查看照片</p>
        </div>
        <p className="library-total">{tags.length.toLocaleString()} 个标签</p>
      </div>

      {suggestions.length > 0 && (
        <section className="tag-suggestions" aria-label="待确认的自动标签">
          <header className="tag-suggestions-head">
            <div>
              <h2>待确认的自动标签</h2>
              <p className="settings-note">本地模型针对 {pendingPhotos.toLocaleString()} 张照片给出了 {suggestions.length} 个建议；接受后才会写入标签。</p>
            </div>
            <div className="tag-suggestions-actions">
              <button type="button" className="button-primary" onClick={() => void acceptSuggestions()} disabled={suggestionBusy}>全部接受</button>
              <button type="button" className="button-secondary" onClick={() => void rejectSuggestions()} disabled={suggestionBusy}>全部忽略</button>
            </div>
          </header>
          <div className="suggestion-grid">
            {suggestions.map((item) => (
              <article className="suggestion-card" key={item.name}>
                <span className="suggestion-name"># {item.name}</span>
                <span className="suggestion-meta">{item.count} 张 · 平均 {Math.round(item.avg_confidence * 100)}%</span>
                <div className="suggestion-actions">
                  <button type="button" className="button-secondary" onClick={() => void acceptSuggestions([item.name])} disabled={suggestionBusy}>接受</button>
                  <button type="button" className="button-secondary" onClick={() => void rejectSuggestions([item.name])} disabled={suggestionBusy}>忽略</button>
                </div>
              </article>
            ))}
          </div>
        </section>
      )}

      <div className="tag-toolbar">
        <div className="place-search tag-search">
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="搜索标签名"
            aria-label="搜索标签"
          />
        </div>
        <div className="tag-create">
          <input
            value={newName}
            onChange={(event) => setNewName(event.target.value)}
            onKeyDown={(event) => { if (event.key === 'Enter') void create() }}
            placeholder="新建标签，例如：旅行精选"
            aria-label="新建标签"
            maxLength={40}
          />
          <button type="button" className="button-primary" onClick={() => void create()} disabled={busy || !newName.trim()}>
            {busy ? '创建中…' : '创建标签'}
          </button>
        </div>
      </div>

      {message && <p className="batch-message" role="status">{message}</p>}
      {error && <p className="inline-error" role="alert">{error}</p>}
      {loading && <p className="loading-state" role="status">正在加载标签…</p>}

      {!loading && !error && tags.length === 0 && (
        <p className="empty-state">{query.trim() ? '没有匹配的标签。' : '还没有标签：在照片库选中照片后点「加标签」，或在这里新建。'}</p>
      )}

      {!loading && tags.length > 0 && (
        <div className="tag-grid">
          {tags.map((tag) => (
            <article className="tag-card" key={tag.id}>
              <button type="button" className="tag-card-main" onClick={() => openTag(tag)}>
                <span className="tag-name"># {tag.name}</span>
                <span className="tag-count">{tag.photo_count.toLocaleString()} 张照片</span>
              </button>
              <div className="tag-card-actions">
                <button type="button" className="button-secondary" onClick={() => void rename(tag)}>重命名</button>
                <button type="button" className="button-secondary" onClick={() => void remove(tag)}>删除</button>
              </div>
            </article>
          ))}
        </div>
      )}
    </main>
  )
}