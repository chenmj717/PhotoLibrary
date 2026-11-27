import { useCallback, useEffect, useState } from 'react'
import { getLogicalPhotos } from '../api/logicalPhotos'
import { resolveApiUrl } from '../api/client'
import { PaginationFooter } from './PaginationFooter'
import { PhotoCard } from './PhotoCard'
import { PhotoDetailDialog } from './PhotoDetailDialog'
import { useFavoriteToggle } from '../hooks/useFavoriteToggle'
import type { LogicalPhotoListItem } from '../types/logicalPhoto'

const PAGE_SIZE = 60

interface DayPhotosDialogProps {
  dayKey: string
  onClose: () => void
}

function formatDay(key: string): string {
  const [year, month, day] = key.split('-')
  return `${year} 年 ${Number(month)} 月 ${Number(day)} 日`
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

export function DayPhotosDialog({ dayKey, onClose }: DayPhotosDialogProps) {
  const [items, setItems] = useState<LogicalPhotoListItem[]>([])
  const [page, setPage] = useState(0)
  const [pages, setPages] = useState(0)
  const [total, setTotal] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [loadingMore, setLoadingMore] = useState(false)
  const [loadMoreError, setLoadMoreError] = useState<string | null>(null)
  const [openLogicalPhotoId, setOpenLogicalPhotoId] = useState<number | null>(null)
  const favorites = useFavoriteToggle()
  const [coverMessage, setCoverMessage] = useState<string | null>(null)
  const chooseCover = (item: LogicalPhotoListItem) => {
    if (!item.representative.thumbnail_url) return
    const detail = { logical_photo_id: item.id, thumbnail_url: item.representative.thumbnail_url }
    window.localStorage.setItem('photolibrary.day-cover.' + dayKey, JSON.stringify(detail))
    window.dispatchEvent(new CustomEvent('photolibrary:day-cover', { detail: { dayKey, ...detail } }))
    setCoverMessage('已设为 ' + dayKey + ' 的代表照片')
  }

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const first = await getLogicalPhotos({ page: 1, pageSize: PAGE_SIZE, date: dayKey })
      setItems(first.items)
      setPage(first.page)
      setPages(first.pages)
      setTotal(first.total)
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setLoading(false)
    }
  }, [dayKey])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [onClose])

  const loadMore = async () => {
    if (loadingMore || page >= pages) return
    setLoadingMore(true)
    setLoadMoreError(null)
    try {
      const next = await getLogicalPhotos({ page: page + 1, pageSize: PAGE_SIZE, date: dayKey })
      setItems((existing) => {
        const seen = new Set(existing.map((item) => item.id))
        return [...existing, ...next.items.filter((item) => !seen.has(item.id))]
      })
      setPage(next.page)
      setPages(next.pages)
      setTotal(next.total)
    } catch (caught: unknown) {
      setLoadMoreError(errorMessage(caught))
    } finally {
      setLoadingMore(false)
    }
  }

  return (
    <div
      className="modal-backdrop"
      onClick={(event) => { if (event.target === event.currentTarget) onClose() }}
    >
      <section className="modal modal-wide day-photos-modal" role="dialog" aria-modal="true" aria-labelledby="day-photos-title">
        <header className="modal-header">
          <h2 id="day-photos-title">{formatDay(dayKey)} 的照片</h2>
          <button type="button" className="detail-close" onClick={onClose}>关闭</button>
        </header>

        <div className="modal-body">
          {loading && <p className="loading-state" role="status">正在加载当天照片…</p>}
          {!loading && error && (
            <div className="error-state" role="alert">
              <h2>无法加载当天照片</h2>
              <p>{error}</p>
              <button type="button" onClick={() => void load()}>重试</button>
            </div>
          )}
          {!loading && !error && items.length > 0 && (
            <div className="day-cover-picker">
              <div className="day-cover-picker-head">
                <strong>选择当天代表照片</strong>
                <span>{coverMessage || '点击后立即应用'}</span>
              </div>
              <div className="day-cover-picker-row">
                {items.slice(0, 16).map((item) => {
                  const path = item.representative.thumbnail_url
                  if (!path) return null
                  const url = resolveApiUrl(path)
                  return (
                    <button key={'cover-' + item.id} type="button" className="day-cover-choice" onClick={() => chooseCover(item)} title={item.representative.file_name}>
                      <img src={url} alt="" loading="lazy" />
                    </button>
                  )
                })}
              </div>
            </div>
          )}

          {!loading && !error && (
            items.length === 0 ? (
              <p className="empty-state">这一天没有照片。</p>
            ) : (
              <>
                <div className="photo-grid" aria-label={`${formatDay(dayKey)} 的照片`}>
                  {items.map((logicalPhoto) => (
                    <PhotoCard
                      key={logicalPhoto.id}
                      logicalPhotoId={logicalPhoto.id}
                      photo={logicalPhoto.representative}
                      memberCount={logicalPhoto.member_count}
                      favorite={favorites.favoriteFor(logicalPhoto.id, logicalPhoto.representative.favorite)}
                      onToggleFavorite={() => void favorites.toggle(
                        logicalPhoto.id,
                        favorites.favoriteFor(logicalPhoto.id, logicalPhoto.representative.favorite),
                      )}
                      onOpen={() => setOpenLogicalPhotoId(logicalPhoto.id)}
                    />
                  ))}
                </div>
                <PaginationFooter
                  shown={items.length}
                  total={total}
                  currentPage={page}
                  totalPages={pages}
                  loadingMore={loadingMore}
                  loadMoreError={loadMoreError}
                  onLoadMore={() => void loadMore()}
                  noun="照片"
                />
              </>
            )
          )}
        </div>

        {openLogicalPhotoId !== null && (
          <PhotoDetailDialog
            logicalPhotoId={openLogicalPhotoId}
            dayKey={dayKey}
            onClose={() => setOpenLogicalPhotoId(null)}
            onFavoriteChanged={(logicalPhotoId, favorite) => favorites.setFavoriteValue(logicalPhotoId, favorite)}
          />
        )}
      </section>
    </div>
  )
}