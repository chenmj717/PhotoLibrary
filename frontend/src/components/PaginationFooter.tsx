interface PaginationFooterProps {
  shown: number
  total: number | null
  currentPage: number
  totalPages: number
  loadingMore: boolean
  loadMoreError: string | null
  onLoadMore: () => void
  noun?: string
}

const NOUN_LABELS: Record<string, string> = {
  photos: '张照片',
  photo: '张照片',
  albums: '个相册',
  album: '个相册',
  trips: '次旅行',
  trip: '次旅行',
  favorites: '张照片',
  favorite: '张照片',
  places: '个地点',
  place: '个地点',
}

export function PaginationFooter({
  shown,
  total,
  currentPage,
  totalPages,
  loadingMore,
  loadMoreError,
  onLoadMore,
  noun = 'photos',
}: PaginationFooterProps) {
  const nounLabel = NOUN_LABELS[noun] ?? noun
  return (
    <div className="pagination-area">
      <p className="pagination-count">显示 {shown} / {total ?? '?'} {nounLabel}</p>
      {loadMoreError ? (
        <div className="load-more-error" role="alert">
          <p>加载更多失败</p>
          <small>{loadMoreError}</small>
          <button type="button" onClick={onLoadMore}>重试</button>
        </div>
      ) : currentPage < totalPages ? (
        <button type="button" onClick={onLoadMore} disabled={loadingMore}>
          {loadingMore ? '正在加载…' : '加载更多'}
        </button>
      ) : (
        <p className="all-loaded">已全部加载</p>
      )}
    </div>
  )
}