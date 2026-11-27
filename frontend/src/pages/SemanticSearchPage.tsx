import { useEffect, useRef, useState } from 'react'
import { semanticSearch } from '../api/search'
import type { SemanticResult } from '../api/search'
import { PhotoCard } from '../components/PhotoCard'
import { PhotoDetailDialog } from '../components/PhotoDetailDialog'

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

export function SemanticSearchPage({ active }: { active: boolean }) {
  const [query, setQuery] = useState('')
  const [debounced, setDebounced] = useState('')
  const [results, setResults] = useState<SemanticResult[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [openId, setOpenId] = useState<number | null>(null)
  const sequence = useRef(0)

  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(query.trim()), 450)
    return () => window.clearTimeout(timer)
  }, [query])

  useEffect(() => {
    if (!active) return
    if (!debounced) {
      setResults([])
      setTotal(0)
      setError(null)
      return
    }
    const current = ++sequence.current
    setLoading(true)
    setError(null)
    semanticSearch(debounced)
      .then((response) => {
        if (current !== sequence.current) return
        setResults(response.items)
        setTotal(response.total)
      })
      .catch((caught: unknown) => {
        if (current === sequence.current) setError(errorMessage(caught))
      })
      .finally(() => {
        if (current === sequence.current) setLoading(false)
      })
  }, [active, debounced])

  return (
    <main className="main-content semantic-page" data-view="search">
      <div className="library-heading">
        <div>
          <p className="eyebrow">PhotoLibrary · 本地 AI</p>
          <h1>语义搜索</h1>
          <p className="page-subtitle">用一句话描述画面，而不只是文件名；全部在本机 CLIP 模型上运行</p>
        </div>
        <button type="button" className="button-secondary" onClick={() => { window.location.hash = '#/library' }}>
          返回照片库
        </button>
      </div>

      <div className="semantic-search-box">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="例如：雪山下的湖、夜晚的城市、海边日落、红色建筑…"
          aria-label="语义搜索"
          autoComplete="off"
        />
        {loading && <span className="import-spinner" aria-hidden="true" />}
      </div>

      <p className="settings-note semantic-hint">
        语义搜索基于照片的视觉内容（不读取文件名）；首次使用前需要在设置里运行一次「建立视觉索引」。
      </p>

      {error && <p className="inline-error" role="alert">{error}</p>}

      {!loading && !error && debounced && results.length === 0 && (
        <p className="empty-state">没有找到匹配的画面。</p>
      )}

      {results.length > 0 && (
        <>
          <p className="library-filter-count">找到 {total.toLocaleString()} 张 · 显示前 {results.length} 张</p>
          <div className="photo-grid semantic-grid">
            {results.map((item) => (
              <div className="semantic-card" key={item.logical_photo_id}>
                <PhotoCard
                  logicalPhotoId={item.logical_photo_id}
                  photo={{ ...item.representative, favorite: item.representative.favorite ?? false }}
                  memberCount={1}
                  eager={false}
                  onOpen={() => setOpenId(item.logical_photo_id)}
                />
                <span className="semantic-score">{Math.round(item.score * 1000) / 10}%</span>
              </div>
            ))}
          </div>
        </>
      )}

      {!debounced && !loading && (
        <div className="semantic-examples">
          {['雪山下的湖', '夜晚的城市', '海边日落', '花', '建筑', '食物'].map((example) => (
            <button key={example} type="button" className="time-chip" onClick={() => setQuery(example)}>
              {example}
            </button>
          ))}
        </div>
      )}

      {openId !== null && (
        <PhotoDetailDialog
          logicalPhotoId={openId}
          onClose={() => setOpenId(null)}
        />
      )}
    </main>
  )
}
