import { useEffect, useState } from 'react'
import { PaginationFooter } from '../components/PaginationFooter'
import { PhotoCard } from '../components/PhotoCard'
import { PhotoDetailDialog } from '../components/PhotoDetailDialog'
import { useFavoriteToggle } from '../hooks/useFavoriteToggle'
import { useLogicalPhotoFeed } from '../hooks/useLogicalPhotoFeed'

export function FavoritesPage({ active }: { active: boolean }) {
  const feed = useLogicalPhotoFeed({ favorite: true })
  const favorites = useFavoriteToggle()
  const [openLogicalPhotoId, setOpenLogicalPhotoId] = useState<number | null>(null)
  const [removedIds, setRemovedIds] = useState<number[]>([])

  useEffect(() => {
    if (!active) setOpenLogicalPhotoId(null)
  }, [active])

  const removeLocally = (logicalPhotoId: number) => {
    setRemovedIds((existing) =>
      existing.includes(logicalPhotoId) ? existing : [...existing, logicalPhotoId],
    )
  }

  const toggleFavorite = async (logicalPhotoId: number, current: boolean) => {
    const next = await favorites.toggle(logicalPhotoId, current)
    if (!next) removeLocally(logicalPhotoId)
  }

  const visibleItems = feed.items.filter((item) => !removedIds.includes(item.id))

  return (
    <main className="main-content favorites-page" data-view="favorites">
      <div className="library-heading">
        <div>
          <p className="eyebrow">PhotoLibrary</p>
          <h1>收藏</h1>
        </div>
        {feed.total !== null && (
          <p className="library-total">{feed.total.toLocaleString()} 张照片</p>
        )}
      </div>

      {favorites.error && (
        <p className="inline-error" role="alert">{favorites.error}</p>
      )}

      {feed.loading && <p className="loading-state" role="status">正在加载收藏…</p>}

      {!feed.loading && feed.error && (
        <div className="error-state" role="alert">
          <h2>无法加载收藏</h2>
          <p>{feed.error}</p>
          <button type="button" onClick={() => void feed.reload()}>重试</button>
        </div>
      )}

      {!feed.loading && !feed.error && (
        visibleItems.length === 0 ? (
          <div className="places-empty">
            <h2>还没有收藏</h2>
            <p>点击任意照片上的爱心，或在照片详情中使用爱心，即可收藏到这里。</p>
          </div>
        ) : (
          <>
            <div className="photo-grid" aria-label="收藏的照片">
              {visibleItems.map((logicalPhoto, index) => (
                <PhotoCard
                  key={logicalPhoto.id}
                  logicalPhotoId={logicalPhoto.id}
                  photo={logicalPhoto.representative}
                  memberCount={logicalPhoto.member_count}
                  eager={index < 8}
                  favorite={favorites.favoriteFor(logicalPhoto.id, logicalPhoto.representative.favorite)}
                  onToggleFavorite={() => void toggleFavorite(
                    logicalPhoto.id,
                    favorites.favoriteFor(logicalPhoto.id, logicalPhoto.representative.favorite),
                  )}
                  onOpen={() => setOpenLogicalPhotoId(logicalPhoto.id)}
                />
              ))}
            </div>

            <PaginationFooter
              shown={visibleItems.length}
              total={feed.total}
              currentPage={feed.currentPage}
              totalPages={feed.totalPages}
              loadingMore={feed.loadingMore}
              loadMoreError={feed.loadMoreError}
              onLoadMore={() => void feed.loadMore()}
              noun="favorites"
            />
          </>
        )
      )}

      {openLogicalPhotoId !== null && (
        <PhotoDetailDialog
          logicalPhotoId={openLogicalPhotoId}
          onClose={() => setOpenLogicalPhotoId(null)}
          onFavoriteChanged={(logicalPhotoId, favorite) => {
            favorites.setFavoriteValue(logicalPhotoId, favorite)
            if (!favorite) removeLocally(logicalPhotoId)
          }}
        />
      )}
    </main>
  )
}