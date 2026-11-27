import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { getPlace, getPlaceLogicalPhotos, getPlaces, updatePlace } from '../api/places'
import { clearLocationsBatch } from '../api/location'
import { PaginationFooter } from '../components/PaginationFooter'
import { AssignPlaceDialog } from '../components/AssignPlaceDialog'
import { PhotoCard } from '../components/PhotoCard'
import { PlaceStoryPanel } from '../components/PlaceStoryPanel'
import { PhotoDetailDialog } from '../components/PhotoDetailDialog'
import { PhotoStack } from '../components/PhotoStack'
import { searchPlaceIndexIn, placeIndexCoordinates } from '../data/placeIndexSearch'
import type { PlaceIndexEntry } from '../data/placeIndex'
import { useFavoriteToggle } from '../hooks/useFavoriteToggle'
import type { LogicalPhotoListItem } from '../types/logicalPhoto'
import type { Place } from '../types/place'

const PLACE_PAGE_SIZE = 24
const PLACE_PHOTO_PAGE_SIZE = 10

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

function placeHierarchy(place: Place): string {
  const levels = [place.country, place.region, place.city, place.district]
    .filter((value): value is string => Boolean(value) && value !== place.name)
    .filter((value, index, values) => values.indexOf(value) === index)
  return levels.join(' · ')
}

function placeCoordinates(place: Place): string | null {
  if (place.latitude === null || place.longitude === null) return null
  return `${place.latitude.toFixed(5)}, ${place.longitude.toFixed(5)}`
}

interface PlacesPageProps {
  active: boolean
  placeId: number | null
}

export function PlacesPage({ active, placeId }: PlacesPageProps) {
  const [places, setPlaces] = useState<Place[]>([])
  const [listPage, setListPage] = useState(0)
  const [listPages, setListPages] = useState(0)
  const [listTotal, setListTotal] = useState<number | null>(null)
  const [listLoading, setListLoading] = useState(true)
  const [listError, setListError] = useState<string | null>(null)
  const [listLoadingMore, setListLoadingMore] = useState(false)
  const [listLoadMoreError, setListLoadMoreError] = useState<string | null>(null)
  const [queryInput, setQueryInput] = useState('')
  const [appliedQuery, setAppliedQuery] = useState('')
  const listRequestInFlight = useRef(false)
  const listPageRef = useRef(0)
  const listPagesRef = useRef(0)

  const [place, setPlace] = useState<Place | null>(null)
  const [photos, setPhotos] = useState<LogicalPhotoListItem[]>([])
  const [photosPage, setPhotosPage] = useState(0)
  const [photosPages, setPhotosPages] = useState(0)
  const [photosTotal, setPhotosTotal] = useState<number | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState<string | null>(null)
  const [photosLoadingMore, setPhotosLoadingMore] = useState(false)
  const [photosLoadMoreError, setPhotosLoadMoreError] = useState<string | null>(null)
  const photosPageRef = useRef(0)
  const photosPagesRef = useRef(0)
  const photosRequestInFlight = useRef(false)
  const detailSequence = useRef(0)
  const [openLogicalPhotoId, setOpenLogicalPhotoId] = useState<number | null>(null)
  const [selectionMode, setSelectionMode] = useState(false)
  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [showAssignPlace, setShowAssignPlace] = useState(false)
  const [batchBusy, setBatchBusy] = useState(false)
  const [batchMessage, setBatchMessage] = useState<string | null>(null)
  const [batchError, setBatchError] = useState<string | null>(null)
  const [editing, setEditing] = useState(false)
  const [editName, setEditName] = useState('')
  const [editCountry, setEditCountry] = useState('')
  const [editRegion, setEditRegion] = useState('')
  const [editCity, setEditCity] = useState('')
  const [editLatitude, setEditLatitude] = useState('')
  const [editLongitude, setEditLongitude] = useState('')
  const [savingEdit, setSavingEdit] = useState(false)
  const [editError, setEditError] = useState<string | null>(null)
  const [editIndexQuery, setEditIndexQuery] = useState('')
  const favorites = useFavoriteToggle()
  const editIndexResults: PlaceIndexEntry[] = useMemo(
    () => (editIndexQuery.trim() ? searchPlaceIndexIn(editIndexQuery, { limit: 6 }) : []),
    [editIndexQuery],
  )
  const applyIndexToEdit = (entry: PlaceIndexEntry) => {
    setEditName(entry.city)
    setEditCountry(entry.country)
    setEditRegion(entry.region ?? '')
    setEditCity(entry.city)
    setEditLatitude(String(entry.latitude))
    setEditLongitude(String(entry.longitude))
    setEditIndexQuery('')
    setEditError(null)
  }

  const favoriteFor = (item: LogicalPhotoListItem) =>
    favorites.favoriteFor(item.id, item.representative.favorite)

  useEffect(() => {
    if (!active) {
      setOpenLogicalPhotoId(null)
      setSelectionMode(false)
      setSelectedIds([])
      setShowAssignPlace(false)
    }
  }, [active])

  useEffect(() => {
    setSelectionMode(false)
    setSelectedIds([])
    setBatchMessage(null)
    setBatchError(null)
  }, [placeId])

  const toggleSelect = (logicalPhotoId: number) => {
    setSelectedIds((existing) =>
      existing.includes(logicalPhotoId)
        ? existing.filter((id) => id !== logicalPhotoId)
        : [...existing, logicalPhotoId],
    )
  }

  const exitSelection = () => {
    setSelectionMode(false)
    setSelectedIds([])
  }

  const finishBatch = async (message: string) => {
    setBatchMessage(message)
    setBatchError(null)
    setShowAssignPlace(false)
    exitSelection()
    if (placeId !== null) await loadPlaceDetail(placeId)
  }

  const clearSelected = async () => {
    if (selectedIds.length === 0 || batchBusy) return
    if (!window.confirm('确定清除所选照片的地点吗？')) return
    setBatchBusy(true)
    setBatchError(null)
    try {
      const result = await clearLocationsBatch(selectedIds)
      await finishBatch('已清除 ' + result.cleared + ' 张照片的地点')
    } catch (caught: unknown) {
      setBatchError(errorMessage(caught))
    } finally {
      setBatchBusy(false)
    }
  }

  const loadPlaces = useCallback(async (query: string) => {
    if (listRequestInFlight.current) return
    listRequestInFlight.current = true
    setListLoading(true)
    setListError(null)
    setListLoadMoreError(null)
    try {
      const page = await getPlaces({ q: query || undefined, page: 1, pageSize: PLACE_PAGE_SIZE })
      setPlaces(page.items)
      setListPage(page.page)
      setListPages(page.pages)
      setListTotal(page.total)
      listPageRef.current = page.page
      listPagesRef.current = page.pages
    } catch (caught: unknown) {
      setListError(errorMessage(caught))
    } finally {
      listRequestInFlight.current = false
      setListLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadPlaces(appliedQuery)
  }, [loadPlaces, appliedQuery])

  const loadMorePlaces = async () => {
    if (listRequestInFlight.current || listPageRef.current >= listPagesRef.current) return
    listRequestInFlight.current = true
    setListLoadingMore(true)
    setListLoadMoreError(null)
    const nextPage = listPageRef.current + 1
    try {
      const page = await getPlaces({ q: appliedQuery || undefined, page: nextPage, pageSize: PLACE_PAGE_SIZE })
      setPlaces((existing) => {
        const seen = new Set(existing.map((item) => item.id))
        return [...existing, ...page.items.filter((item) => !seen.has(item.id))]
      })
      setListPage(page.page)
      setListPages(page.pages)
      setListTotal(page.total)
      listPageRef.current = page.page
      listPagesRef.current = page.pages
    } catch (caught: unknown) {
      setListLoadMoreError(errorMessage(caught))
    } finally {
      listRequestInFlight.current = false
      setListLoadingMore(false)
    }
  }

  const submitSearch = (event: React.FormEvent) => {
    event.preventDefault()
    setAppliedQuery(queryInput.trim())
  }

  const clearSearch = () => {
    setQueryInput('')
    setAppliedQuery('')
  }

  const loadPlaceDetail = useCallback(async (targetPlaceId: number) => {
    const sequence = ++detailSequence.current
    photosRequestInFlight.current = false
    setDetailLoading(true)
    setDetailError(null)
    setPlace(null)
    setPhotos([])
    setPhotosTotal(null)
    setPhotosLoadMoreError(null)
    setOpenLogicalPhotoId(null)
    try {
      const [loadedPlace, firstPage] = await Promise.all([
        getPlace(targetPlaceId),
        getPlaceLogicalPhotos(targetPlaceId, { page: 1, pageSize: PLACE_PHOTO_PAGE_SIZE }),
      ])
      if (sequence !== detailSequence.current) return
      setPlace(loadedPlace)
      setPhotos(firstPage.items)
      setPhotosPage(firstPage.page)
      setPhotosPages(firstPage.pages)
      setPhotosTotal(firstPage.total)
      photosPageRef.current = firstPage.page
      photosPagesRef.current = firstPage.pages
    } catch (caught: unknown) {
      if (sequence === detailSequence.current) setDetailError(errorMessage(caught))
    } finally {
      if (sequence === detailSequence.current) setDetailLoading(false)
    }
  }, [])

  useEffect(() => {
    if (placeId === null) return
    void loadPlaceDetail(placeId)
  }, [placeId, loadPlaceDetail])

  const loadMorePhotos = async () => {
    if (placeId === null || photosRequestInFlight.current) return
    if (photosPageRef.current >= photosPagesRef.current) return
    photosRequestInFlight.current = true
    setPhotosLoadingMore(true)
    setPhotosLoadMoreError(null)
    const nextPage = photosPageRef.current + 1
    try {
      const page = await getPlaceLogicalPhotos(placeId, { page: nextPage, pageSize: PLACE_PHOTO_PAGE_SIZE })
      setPhotos((existing) => {
        const seen = new Set(existing.map((item) => item.id))
        return [...existing, ...page.items.filter((item) => !seen.has(item.id))]
      })
      setPhotosPage(page.page)
      setPhotosPages(page.pages)
      setPhotosTotal(page.total)
      photosPageRef.current = page.page
      photosPagesRef.current = page.pages
    } catch (caught: unknown) {
      setPhotosLoadMoreError(errorMessage(caught))
    } finally {
      photosRequestInFlight.current = false
      setPhotosLoadingMore(false)
    }
  }

  const goToPhotosPage = async (targetPage: number) => {
    if (placeId === null || photosRequestInFlight.current) return
    if (targetPage < 1 || (photosPagesRef.current > 0 && targetPage > photosPagesRef.current)) return
    photosRequestInFlight.current = true
    setPhotosLoadingMore(true)
    setPhotosLoadMoreError(null)
    try {
      const page = await getPlaceLogicalPhotos(placeId, { page: targetPage, pageSize: PLACE_PHOTO_PAGE_SIZE })
      setPhotos(page.items)
      setPhotosPage(page.page)
      setPhotosPages(page.pages)
      setPhotosTotal(page.total)
      photosPageRef.current = page.page
      photosPagesRef.current = page.pages
      window.scrollTo({ top: 0, behavior: 'smooth' })
    } catch (caught: unknown) {
      setPhotosLoadMoreError(errorMessage(caught))
    } finally {
      photosRequestInFlight.current = false
      setPhotosLoadingMore(false)
    }
  }

  const hierarchy = place ? placeHierarchy(place) : ''
  const coordinates = place ? placeCoordinates(place) : null

  const startEditing = () => {
    if (!place) return
    setEditName(place.name)
    setEditCountry(place.country ?? '')
    setEditRegion(place.region ?? '')
    setEditCity(place.city ?? '')
    setEditLatitude(place.latitude === null ? '' : String(place.latitude))
    setEditLongitude(place.longitude === null ? '' : String(place.longitude))
    setEditError(null)
    setEditIndexQuery('')
    setEditing(true)
  }

  const saveEdit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!place || savingEdit) return
    const name = editName.trim()
    if (!name) {
      setEditError('地点名称不能为空。')
      return
    }
    const latitude = editLatitude.trim() ? Number(editLatitude.trim()) : null
    const longitude = editLongitude.trim() ? Number(editLongitude.trim()) : null
    if (latitude !== null && (!Number.isFinite(latitude) || latitude < -90 || latitude > 90)) {
      setEditError('纬度需在 -90 到 90 之间。')
      return
    }
    if (longitude !== null && (!Number.isFinite(longitude) || longitude < -180 || longitude > 180)) {
      setEditError('经度需在 -180 到 180 之间。')
      return
    }
    setSavingEdit(true)
    setEditError(null)
    try {
      const updated = await updatePlace(place.id, {
        name,
        country: editCountry.trim() || null,
        region: editRegion.trim() || null,
        city: editCity.trim() || null,
        latitude,
        longitude,
      })
      setPlace(updated)
      setEditing(false)
    } catch (caught: unknown) {
      setEditError(errorMessage(caught))
    } finally {
      setSavingEdit(false)
    }
  }

  return (
    <main className="main-content places-page" data-view="places">
      <div className="library-heading">
        <div>
          <p className="eyebrow">PhotoLibrary</p>
          <h1>{placeId === null ? '地点' : place?.name ?? '地点'}</h1>
        </div>
        {placeId === null
          ? listTotal !== null && <p className="library-total">共 {listTotal.toLocaleString()} 个地点</p>
          : photosTotal !== null && <p className="library-total">{photosTotal.toLocaleString()} 张照片</p>}
      </div>

      {placeId === null ? (
        <>
          <form className="place-search" onSubmit={submitSearch} role="search">
            <input
              type="search"
              value={queryInput}
              onChange={(event) => setQueryInput(event.target.value)}
              placeholder="搜索地点（名称 / 城市 / 国家）"
              aria-label="搜索地点"
            />
            <button type="submit">搜索</button>
            {(appliedQuery || queryInput) && (
              <button type="button" className="place-search-clear" onClick={clearSearch}>清除</button>
            )}
          </form>

          {listLoading && <p className="loading-state" role="status">正在加载地点…</p>}

          {!listLoading && listError && (
            <div className="error-state" role="alert">
              <h2>无法加载地点</h2>
              <p>{listError}</p>
              <button type="button" onClick={() => void loadPlaces(appliedQuery)}>重试</button>
            </div>
          )}

          {!listLoading && !listError && (
            places.length === 0 ? (
              <div className="places-empty">
                <h2>{appliedQuery ? '没有匹配的地点' : '还没有地点'}</h2>
                <p>
                  {appliedQuery
                    ? '换一个地点、城市或国家名称试试。'
                    : '在「照片库」多选照片并「分配地点」，或启用逆地理编码后，地点会出现在这里。'}
                </p>
              </div>
            ) : (
              <>
                <div className="place-grid">
                  {places.map((item) => {
                    const itemHierarchy = placeHierarchy(item)
                    const itemCoordinates = placeCoordinates(item)
                    return (
                      <a
                        key={item.id}
                        className="place-card"
                        href={`#/places/${item.id}`}
                        aria-label={`打开 ${item.name}`}
                      >
                        <PhotoStack covers={item.covers ?? []} label={`${item.name} 的照片堆叠`} />
                        <div className="place-card-head">
                          <span className="place-name" title={item.name}>{item.name}</span>
                          <span className="place-count">{item.photo_count} 张照片</span>
                        </div>
                        <p className="place-hierarchy">{itemHierarchy || '暂无地区信息'}</p>
                        {itemCoordinates && <small className="place-coordinates">{itemCoordinates}</small>}
                      </a>
                    )
                  })}
                </div>

                <PaginationFooter
                  shown={places.length}
                  total={listTotal}
                  currentPage={listPage}
                  totalPages={listPages}
                  loadingMore={listLoadingMore}
                  loadMoreError={listLoadMoreError}
                  onLoadMore={() => void loadMorePlaces()}
                  noun="地点"
                />
              </>
            )
          )}
        </>
      ) : (
        <>
          <a className="back-link" href="#/map">← 返回地图</a>

          {detailLoading && <p className="loading-state" role="status">正在加载地点…</p>}

          {!detailLoading && detailError && (
            <div className="error-state" role="alert">
              <h2>无法加载这个地点</h2>
              <p>{detailError}</p>
              <button type="button" onClick={() => void loadPlaceDetail(placeId)}>重试</button>
            </div>
          )}

          {!detailLoading && !detailError && place && (
            <>
              <div className="place-detail-meta">
                <div>
                  <p className="place-hierarchy">{hierarchy || '暂无地区信息'}</p>
                  {coordinates && <span className="place-coordinates">{coordinates}</span>}
                </div>
                <button type="button" className="button-secondary" onClick={startEditing}>
                  编辑地点
                </button>
              </div>

              <PlaceStoryPanel placeId={place.id} onClose={() => { window.location.hash = '#/map' }} onOpenPhoto={setOpenLogicalPhotoId} onMemoryChanged={() => void loadPlaceDetail(placeId)} />

              {editing && (
                <form className="place-edit-form" onSubmit={saveEdit}>
                  <div className="place-edit-index">
                    <label>
                      从地点索引填充坐标
                      <input
                        value={editIndexQuery}
                        onChange={(event) => setEditIndexQuery(event.target.value)}
                        placeholder="搜索城市，如 京都 / 杭州 / 巴黎"
                      />
                    </label>
                    {editIndexResults.length > 0 && (
                      <ul className="edit-index-results">
                        {editIndexResults.map((entry) => (
                          <li key={entry.country + (entry.region ?? '') + entry.city}>
                            <button type="button" onClick={() => applyIndexToEdit(entry)}>
                              <strong>{entry.city}</strong>
                              <span>{[entry.country, entry.region].filter(Boolean).join(' · ')}</span>
                              <span className="edit-index-coords">{placeIndexCoordinates(entry)}</span>
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                  <div className="modal-row">
                    <label>
                      名称
                      <input value={editName} onChange={(event) => setEditName(event.target.value)} maxLength={200} />
                    </label>
                    <label>
                      国家
                      <input value={editCountry} onChange={(event) => setEditCountry(event.target.value)} />
                    </label>
                    <label>
                      省份 / 地区
                      <input value={editRegion} onChange={(event) => setEditRegion(event.target.value)} />
                    </label>
                    <label>
                      城市
                      <input value={editCity} onChange={(event) => setEditCity(event.target.value)} />
                    </label>
                    <label>
                      纬度
                      <input value={editLatitude} onChange={(event) => setEditLatitude(event.target.value)} inputMode="decimal" />
                    </label>
                    <label>
                      经度
                      <input value={editLongitude} onChange={(event) => setEditLongitude(event.target.value)} inputMode="decimal" />
                    </label>
                  </div>
                  {editError && <p className="modal-error" role="alert">{editError}</p>}
                  <div className="modal-actions">
                    <button type="button" className="button-secondary" onClick={() => setEditing(false)}>
                      取消
                    </button>
                    <button type="submit" className="button-primary" disabled={savingEdit}>
                      {savingEdit ? '保存中…' : '保存'}
                    </button>
                  </div>
                </form>
              )}

              {photos.length > 0 && (
                <div className="place-photo-toolbar">
                  <button
                    type="button"
                    className={selectionMode ? "button-primary" : "button-secondary"}
                    onClick={() => { setSelectionMode(!selectionMode); setSelectedIds([]); setBatchMessage(null); setBatchError(null) }}
                  >
                    {selectionMode ? "完成选择" : "批量选择"}
                  </button>
                  {selectionMode && (
                    <>
                      <span className="selection-count">已选 {selectedIds.length} 张</span>
                      <button type="button" className="button-secondary" onClick={() => setSelectedIds(photos.map((item) => item.id))}>全选本页</button>
                      <button type="button" className="button-primary" disabled={selectedIds.length === 0 || batchBusy} onClick={() => setShowAssignPlace(true)}>修改地点</button>
                      <button type="button" className="button-secondary" disabled={selectedIds.length === 0 || batchBusy} onClick={() => void clearSelected()}>清除地点</button>
                    </>
                  )}
                </div>
              )}
              {batchMessage && <p className="batch-message" role="status">{batchMessage}</p>}
              {batchError && <p className="inline-error" role="alert">{batchError}</p>}

              {photos.length === 0 ? (
                <div className="places-empty">
                  <h2>还没有照片</h2>
                  <p>给这个地点分配照片后，照片会显示在这里。</p>
                </div>
              ) : (
                <>
                  <div className="photo-grid" aria-label={`${place.name} 的照片`}>
                    {photos.map((logicalPhoto, index) => (
                      <PhotoCard
                        key={logicalPhoto.id}
                        logicalPhotoId={logicalPhoto.id}
                        photo={logicalPhoto.representative}
                        memberCount={logicalPhoto.member_count}
                        eager={index < 8}
                        favorite={favoriteFor(logicalPhoto)}
                        onToggleFavorite={() => void favorites.toggle(logicalPhoto.id, favoriteFor(logicalPhoto))}
                        onOpen={() => setOpenLogicalPhotoId(logicalPhoto.id)}
                        selectable={selectionMode}
                        selected={selectedIds.includes(logicalPhoto.id)}
                        onToggleSelect={() => toggleSelect(logicalPhoto.id)}
                      />
                    ))}
                  </div>

                  <div className="library-pager" aria-label="地点照片翻页">
                    <button type="button" className="button-secondary" disabled={photosPage <= 1 || photosLoadingMore} onClick={() => void goToPhotosPage(photosPage - 1)}>上一页</button>
                    <span>第 {photosPage} / {Math.max(1, photosPages)} 页 · 共 {photosTotal ?? 0} 张</span>
                    <button type="button" className="button-secondary" disabled={photosPage >= photosPages || photosLoadingMore} onClick={() => void goToPhotosPage(photosPage + 1)}>下一页</button>
                  </div>
                </>
              )}
            </>
          )}
        </>
      )}

      {showAssignPlace && (
        <AssignPlaceDialog
          logicalPhotoIds={selectedIds}
          selectedPhotos={photos.filter((item) => selectedIds.includes(item.id)).map((item) => ({ id: item.id, capture_time: item.representative.capture_time }))}
          onClose={() => setShowAssignPlace(false)}
          onApplied={(message) => void finishBatch(message)}
        />
      )}

      {openLogicalPhotoId !== null && (
        <PhotoDetailDialog
          logicalPhotoId={openLogicalPhotoId}
          onClose={() => setOpenLogicalPhotoId(null)}
          onFavoriteChanged={(logicalPhotoId, favorite) => favorites.setFavoriteValue(logicalPhotoId, favorite)}
        />
      )}
    </main>
  )
}