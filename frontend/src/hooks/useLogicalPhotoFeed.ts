import { useCallback, useEffect, useRef, useState } from 'react'
import { getLogicalPhotos } from '../api/logicalPhotos'
import type { LogicalPhotoListItem } from '../types/logicalPhoto'

export const LOGICAL_PHOTO_PAGE_SIZE = 50

export interface LogicalPhotoFeedOptions {
  page?: number
  pageSize?: number
  favorite?: boolean
  min_rating?: number
  media_kind?: 'raw' | 'video' | 'live' | 'image'
  location?: 'missing' | 'located'
  q?: string
  year?: number
  month?: number
  tag_id?: number
}

export interface LogicalPhotoFeed {
  items: LogicalPhotoListItem[]
  total: number | null
  currentPage: number
  totalPages: number
  loading: boolean
  error: string | null
  loadingMore: boolean
  loadMoreError: string | null
  reload: () => Promise<void>
  loadMore: () => Promise<void>
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

/**
 * Read-only paginated feed of Logical Photos. It only ever calls
 * GET /api/logical-photos; pages are never mutated by this hook.
 *
 * Filter changes can arrive while an older request is still in flight
 * (for example clicking a year and then a month quickly). A monotonic
 * request version makes the latest filter win and discards stale
 * responses instead of showing outdated results.
 */
export function useLogicalPhotoFeed(options: LogicalPhotoFeedOptions = {}): LogicalPhotoFeed {
  const {
    page: requestedPage = 1,
    pageSize: requestedPageSize = LOGICAL_PHOTO_PAGE_SIZE,
    favorite,
    min_rating,
    media_kind,
    location,
    q,
    year,
    month,
    tag_id,
  } = options
  const [items, setItems] = useState<LogicalPhotoListItem[]>([])
  const [currentPage, setCurrentPage] = useState(0)
  const [totalPages, setTotalPages] = useState(0)
  const [total, setTotal] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loadMoreError, setLoadMoreError] = useState<string | null>(null)
  const requestInFlight = useRef(false)
  const requestVersion = useRef(0)
  const currentPageRef = useRef(0)
  const totalPagesRef = useRef(0)

  const reload = useCallback(async () => {
    const version = ++requestVersion.current
    requestInFlight.current = true
    setLoading(true)
    setError(null)
    try {
      const page = await getLogicalPhotos({
        page: requestedPage,
        pageSize: requestedPageSize,
        favorite,
        min_rating,
        media_kind,
        location,
        q,
        year,
        month,
        tag_id,
      })
      if (version !== requestVersion.current) return
      setItems(page.items)
      setCurrentPage(page.page)
      setTotalPages(page.pages)
      setTotal(page.total)
      currentPageRef.current = page.page
      totalPagesRef.current = page.pages
    } catch (caught: unknown) {
      if (version === requestVersion.current) setError(errorMessage(caught))
    } finally {
      if (version === requestVersion.current) {
        requestInFlight.current = false
        setLoading(false)
      }
    }
  }, [requestedPage, requestedPageSize, favorite, min_rating, media_kind, location, q, year, month, tag_id])

  useEffect(() => {
    void reload()
  }, [reload])

  const loadMore = useCallback(async () => {
    if (requestInFlight.current || currentPageRef.current >= totalPagesRef.current) return
    const version = requestVersion.current
    requestInFlight.current = true
    setLoadingMore(true)
    setLoadMoreError(null)
    const nextPage = currentPageRef.current + 1
    try {
      const page = await getLogicalPhotos({
        page: nextPage,
        pageSize: requestedPageSize,
        favorite,
        min_rating,
        media_kind,
        location,
        q,
        year,
        month,
        tag_id,
      })
      if (version !== requestVersion.current) return
      setItems((existing) => {
        const seen = new Set(existing.map((logicalPhoto) => logicalPhoto.id))
        return [...existing, ...page.items.filter((logicalPhoto) => !seen.has(logicalPhoto.id))]
      })
      setCurrentPage(page.page)
      setTotalPages(page.pages)
      setTotal(page.total)
      currentPageRef.current = page.page
      totalPagesRef.current = page.pages
    } catch (caught: unknown) {
      if (version === requestVersion.current) setLoadMoreError(errorMessage(caught))
    } finally {
      if (version === requestVersion.current) {
        requestInFlight.current = false
        setLoadingMore(false)
      }
    }
  }, [favorite, location, q, year, month, tag_id])

  return {
    items,
    total,
    currentPage,
    totalPages,
    loading,
    error,
    loadingMore,
    loadMoreError,
    reload,
    loadMore,
  }
}