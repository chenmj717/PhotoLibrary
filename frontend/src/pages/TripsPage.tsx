import { useCallback, useEffect, useState } from 'react'
import {
  createTrip,
  deleteTrip,
  getTrip,
  getTripPhotos,
  getTrips,
} from '../api/trips'
import { resolveApiUrl } from '../api/client'
import { getPlaces } from '../api/places'
import { PaginationFooter } from '../components/PaginationFooter'
import { PhotoCard } from '../components/PhotoCard'
import { PhotoDetailDialog } from '../components/PhotoDetailDialog'
import { useFavoriteToggle } from '../hooks/useFavoriteToggle'
import type { LogicalPhotoListItem } from '../types/logicalPhoto'
import type { TripItem } from '../types/trip'
import type { Place } from '../types/place'

const TRIP_PAGE_SIZE = 24
const TRIP_PHOTO_PAGE_SIZE = 50

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

function dateRange(trip: TripItem): string {
  if (trip.start_date && trip.end_date) return `${trip.start_date} → ${trip.end_date}`
  if (trip.start_date) return `自 ${trip.start_date} 起`
  if (trip.end_date) return `截至 ${trip.end_date}`
  return '暂无日期'
}

function coverUrl(trip: TripItem): string | null {
  const path = trip.cover?.representative.thumbnail_url
  if (!path) return null
  try {
    return resolveApiUrl(path)
  } catch {
    return null
  }
}

interface TripDialogProps {
  onClose: () => void
  onCreated: (trip: TripItem) => void
}

function CreateTripDialog({ onClose, onCreated }: TripDialogProps) {
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [places, setPlaces] = useState<Place[]>([])
  const [placeQuery, setPlaceQuery] = useState('')
  const [selectedPlaceIds, setSelectedPlaceIds] = useState<number[]>([])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    getPlaces({ pageSize: 200 }).then((page) => setPlaces(page.items)).catch(() => {})
  }, [])

  const filteredPlaces = places.filter((place) => {
    const query = placeQuery.trim().toLowerCase()
    if (!query) return true
    return [place.name, place.country, place.region, place.city, place.district]
      .filter(Boolean)
      .some((value) => String(value).toLowerCase().includes(query))
  })

  const togglePlace = (placeId: number) => {
    setSelectedPlaceIds((existing) =>
      existing.includes(placeId) ? existing.filter((id) => id !== placeId) : [...existing, placeId],
    )
  }

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!name.trim() || saving) return
    setSaving(true)
    setError(null)
    try {
      const trip = await createTrip({
        name: name.trim(),
        description: description.trim() || null,
        start_date: startDate || null,
        end_date: endDate || null,
        place_ids: selectedPlaceIds,
      })
      onCreated(trip)
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <section className="modal" role="dialog" aria-modal="true" aria-labelledby="create-trip-title">
        <header className="modal-header">
          <h2 id="create-trip-title">新建旅行</h2>
          <button type="button" className="detail-close" onClick={onClose}>关闭</button>
        </header>
        <form className="modal-form" onSubmit={submit}>
          <label>
            名称
            <input value={name} onChange={(event) => setName(event.target.value)} maxLength={200} autoFocus />
          </label>
          <div className="modal-row">
            <label>
              开始日期
              <input type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} />
            </label>
            <label>
              结束日期
              <input type="date" value={endDate} onChange={(event) => setEndDate(event.target.value)} />
            </label>
          </div>
          <div className="trip-place-picker">
            <label className="trip-place-search">
              地点范围<span className="field-hint">（可多选，不选则不会自动收照片）</span>
              <input
                value={placeQuery}
                onChange={(event) => setPlaceQuery(event.target.value)}
                placeholder="搜索地点，例如 南京 / 京都"
              />
            </label>
            {places.length === 0 ? (
              <p className="settings-note">还没有地点；可先在地图页给照片分配地点。</p>
            ) : (
              <div className="trip-place-list">
                {filteredPlaces.slice(0, 80).map((place) => (
                  <label key={place.id} className={"trip-place-option" + (selectedPlaceIds.includes(place.id) ? " trip-place-selected" : "")}>
                    <input
                      type="checkbox"
                      checked={selectedPlaceIds.includes(place.id)}
                      onChange={() => togglePlace(place.id)}
                    />
                    <span>{place.name}</span>
                    <small>{[place.region, place.city, place.country].filter(Boolean).filter((v, i, arr) => arr.indexOf(v) === i).join(" · ")}</small>
                  </label>
                ))}
              </div>
            )}
            <p className="settings-note">
              {selectedPlaceIds.length > 0 && startDate && endDate
                ? "创建时会自动把所选地点在日期范围内的照片加入旅行。"
                : "同时选择日期范围和地点后，创建时会自动收照片；也可以创建后再从照片库添加。"}
            </p>
          </div>
          <label>
            描述<span className="field-hint">（可选）</span>
            <textarea value={description} onChange={(event) => setDescription(event.target.value)} rows={3} />
          </label>
          {error && <p className="modal-error" role="alert">{error}</p>}
          <div className="modal-footer">
            <button type="button" className="button-secondary" onClick={onClose}>取消</button>
            <button type="submit" className="button-primary" disabled={saving || !name.trim()}>{saving ? '创建中…' : '创建旅行'}</button>
          </div>
        </form>
      </section>
    </div>
  )
}

export function TripsPage({ active, tripId }: { active: boolean; tripId: number | null }) {
  const [trips, setTrips] = useState<TripItem[]>([])
  const [listPage, setListPage] = useState(0)
  const [listPages, setListPages] = useState(0)
  const [listTotal, setListTotal] = useState<number | null>(null)
  const [listLoading, setListLoading] = useState(true)
  const [listError, setListError] = useState<string | null>(null)
  const [listLoadingMore, setListLoadingMore] = useState(false)
  const [listLoadMoreError, setListLoadMoreError] = useState<string | null>(null)
  const [showCreate, setShowCreate] = useState(false)

  const [trip, setTrip] = useState<TripItem | null>(null)
  const [photos, setPhotos] = useState<LogicalPhotoListItem[]>([])
  const [photosPage, setPhotosPage] = useState(0)
  const [photosPages, setPhotosPages] = useState(0)
  const [photosTotal, setPhotosTotal] = useState<number | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState<string | null>(null)
  const [photosLoadingMore, setPhotosLoadingMore] = useState(false)
  const [photosLoadMoreError, setPhotosLoadMoreError] = useState<string | null>(null)
  const [openLogicalPhotoId, setOpenLogicalPhotoId] = useState<number | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const favorites = useFavoriteToggle()

  useEffect(() => {
    if (!active) setOpenLogicalPhotoId(null)
  }, [active])

  const loadTrips = useCallback(async () => {
    setListLoading(true)
    setListError(null)
    try {
      const page = await getTrips({ page: 1, pageSize: TRIP_PAGE_SIZE })
      setTrips(page.items)
      setListPage(page.page)
      setListPages(page.pages)
      setListTotal(page.total)
    } catch (caught: unknown) {
      setListError(errorMessage(caught))
    } finally {
      setListLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadTrips()
  }, [loadTrips])

  const loadMoreTrips = async () => {
    if (listPage >= listPages) return
    setListLoadingMore(true)
    setListLoadMoreError(null)
    try {
      const page = await getTrips({ page: listPage + 1, pageSize: TRIP_PAGE_SIZE })
      setTrips((existing) => {
        const seen = new Set(existing.map((item) => item.id))
        return [...existing, ...page.items.filter((item) => !seen.has(item.id))]
      })
      setListPage(page.page)
      setListPages(page.pages)
      setListTotal(page.total)
    } catch (caught: unknown) {
      setListLoadMoreError(errorMessage(caught))
    } finally {
      setListLoadingMore(false)
    }
  }

  const loadDetail = useCallback(async (targetTripId: number) => {
    setDetailLoading(true)
    setDetailError(null)
    setTrip(null)
    setPhotos([])
    setPhotosTotal(null)
    setOpenLogicalPhotoId(null)
    try {
      const [loadedTrip, firstPage] = await Promise.all([
        getTrip(targetTripId),
        getTripPhotos(targetTripId, { page: 1, pageSize: TRIP_PHOTO_PAGE_SIZE }),
      ])
      setTrip(loadedTrip)
      setPhotos(firstPage.items)
      setPhotosPage(firstPage.page)
      setPhotosPages(firstPage.pages)
      setPhotosTotal(firstPage.total)
    } catch (caught: unknown) {
      setDetailError(errorMessage(caught))
    } finally {
      setDetailLoading(false)
    }
  }, [])

  useEffect(() => {
    if (tripId !== null) void loadDetail(tripId)
  }, [tripId, loadDetail])

  const loadMorePhotos = async () => {
    if (tripId === null || photosPage >= photosPages) return
    setPhotosLoadingMore(true)
    setPhotosLoadMoreError(null)
    try {
      const page = await getTripPhotos(tripId, { page: photosPage + 1, pageSize: TRIP_PHOTO_PAGE_SIZE })
      setPhotos((existing) => {
        const seen = new Set(existing.map((item) => item.id))
        return [...existing, ...page.items.filter((item) => !seen.has(item.id))]
      })
      setPhotosPage(page.page)
      setPhotosPages(page.pages)
      setPhotosTotal(page.total)
    } catch (caught: unknown) {
      setPhotosLoadMoreError(errorMessage(caught))
    } finally {
      setPhotosLoadingMore(false)
    }
  }

  const removeTrip = async () => {
    if (tripId === null) return
    if (!window.confirm('确定删除这次旅行吗？照片不会被删除。')) return
    setActionError(null)
    try {
      await deleteTrip(tripId)
      window.location.hash = '#/trips'
      await loadTrips()
    } catch (caught: unknown) {
      setActionError(errorMessage(caught))
    }
  }

  const favoriteFor = (item: LogicalPhotoListItem) =>
    favorites.favoriteFor(item.id, item.representative.favorite)

  const heading = tripId === null ? '旅行' : trip?.name ?? '旅行'

  return (
    <main className="main-content trips-page" data-view="trips">
      <div className="library-heading">
        <div>
          <p className="eyebrow">PhotoLibrary</p>
          <h1>{heading}</h1>
        </div>
        {tripId === null
          ? listTotal !== null && (
              <p className="library-total">{listTotal.toLocaleString()} 次旅行</p>
            )
          : photosTotal !== null && <p className="library-total">{photosTotal.toLocaleString()} 张照片</p>}
      </div>

      {tripId === null ? (
        <>
          <div className="page-toolbar">
            <button type="button" className="button-primary" onClick={() => setShowCreate(true)}>新建旅行</button>
          </div>

          {listLoading && <p className="loading-state" role="status">正在加载旅行…</p>}

          {!listLoading && listError && (
            <div className="error-state" role="alert">
              <h2>无法加载旅行</h2>
              <p>{listError}</p>
              <button type="button" onClick={() => void loadTrips()}>重试</button>
            </div>
          )}

          {!listLoading && !listError && (
            trips.length === 0 ? (
              <div className="places-empty">
                <h2>还没有旅行</h2>
                <p>新建旅行时选择日期范围和地点，会自动把范围内照片加入；也可以创建后从照片库添加。</p>
              </div>
            ) : (
              <>
                <div className="collection-grid">
                  {trips.map((item) => {
                    const url = coverUrl(item)
                    return (
                      <a key={item.id} className="collection-card" href={`#/trips/${item.id}`}>
                        {url ? (
                          <img className="collection-cover" src={url} alt={`${item.name} 封面`} loading="lazy" />
                        ) : (
                          <div className="collection-cover collection-cover-empty">暂无封面</div>
                        )}
                        <div className="collection-body">
                          <span className="collection-name">{item.name}</span>
                          <span className="collection-meta">{dateRange(item)} · {item.photo_count} 张照片</span>
                          {item.description && <p className="collection-description">{item.description}</p>}
                        </div>
                      </a>
                    )
                  })}
                </div>
                <PaginationFooter
                  shown={trips.length}
                  total={listTotal}
                  currentPage={listPage}
                  totalPages={listPages}
                  loadingMore={listLoadingMore}
                  loadMoreError={listLoadMoreError}
                  onLoadMore={() => void loadMoreTrips()}
                  noun="trips"
                />
              </>
            )
          )}
        </>
      ) : (
        <>
          <a className="back-link" href="#/trips">← 全部旅行</a>

          {detailLoading && <p className="loading-state" role="status">正在加载旅行…</p>}

          {!detailLoading && detailError && (
            <div className="error-state" role="alert">
              <h2>无法加载这次旅行</h2>
              <p>{detailError}</p>
              <button type="button" onClick={() => void loadDetail(tripId)}>重试</button>
            </div>
          )}

          {!detailLoading && !detailError && trip && (
            <>
              <div className="collection-detail-head">
                <div>
                  {trip.description && <p className="collection-description">{trip.description}</p>}
                  <p className="collection-meta">{dateRange(trip)} · {trip.photo_count} 张照片</p>
                </div>
                <div className="collection-actions">
                  <button type="button" className="button-secondary" onClick={() => void removeTrip()}>删除旅行</button>
                </div>
              </div>
              {actionError && <p className="inline-error" role="alert">{actionError}</p>}

              {photos.length === 0 ? (
                <div className="places-empty">
                  <h2>这次旅行还没有照片</h2>
                  <p>在照片库中选择照片，然后使用“添加到旅行”。</p>
                </div>
              ) : (
                <>
                  <div className="photo-grid" aria-label={`${trip.name} 中的照片`}>
                    {photos.map((item, index) => (
                      <PhotoCard
                        key={item.id}
                        logicalPhotoId={item.id}
                        photo={item.representative}
                        memberCount={item.member_count}
                        eager={index < 8}
                        favorite={favoriteFor(item)}
                        onToggleFavorite={() => void favorites.toggle(item.id, favoriteFor(item))}
                        onOpen={() => setOpenLogicalPhotoId(item.id)}
                      />
                    ))}
                  </div>
                  <PaginationFooter
                    shown={photos.length}
                    total={photosTotal}
                    currentPage={photosPage}
                    totalPages={photosPages}
                    loadingMore={photosLoadingMore}
                    loadMoreError={photosLoadMoreError}
                    onLoadMore={() => void loadMorePhotos()}
                  />
                </>
              )}
            </>
          )}
        </>
      )}

      {showCreate && (
        <CreateTripDialog
          onClose={() => setShowCreate(false)}
          onCreated={(created) => {
            setShowCreate(false)
            window.location.hash = `#/trips/${created.id}`
            void loadTrips()
          }}
        />
      )}

      {openLogicalPhotoId !== null && (() => {
        const openIdx = photos.findIndex((p) => p.id === openLogicalPhotoId)
        return (
          <PhotoDetailDialog
            logicalPhotoId={openLogicalPhotoId}
            onClose={() => setOpenLogicalPhotoId(null)}
            onFavoriteChanged={(logicalPhotoId, favorite) => favorites.setFavoriteValue(logicalPhotoId, favorite)}
            onPrev={openIdx > 0 ? () => setOpenLogicalPhotoId(photos[openIdx - 1].id) : undefined}
            onNext={openIdx >= 0 && openIdx + 1 < photos.length ? () => setOpenLogicalPhotoId(photos[openIdx + 1].id) : undefined}
            positionLabel={openIdx >= 0 ? `${openIdx + 1} / ${photos.length}` : undefined}
          />
        )
      })()}
    </main>
  )
}