import { useEffect, useMemo, useState } from 'react'
import { createPlace, getPlaces } from '../api/places'
import { assignLocationsBatch } from '../api/location'
import { getLogicalPhotos } from '../api/logicalPhotos'
import { placeIndexLabel } from '../data/placeIndex'
import {
  HOT_CITIES,
  INDEX_COUNTRIES,
  browsePlaceIndex,
  placeIndexCoordinates,
  searchPlaceIndexIn,
} from '../data/placeIndexSearch'
import { addRecentPlaceCity, getRecentPlaceCities } from '../utils/placeHistory'
import type { PlaceIndexEntry } from '../data/placeIndex'
import type { Place } from '../types/place'

type Tab = 'places' | 'index' | 'manual'
type IndexTab = 'places' | 'index' | 'manual'

interface AssignPlaceDialogProps {
  logicalPhotoIds: number[]
  selectedPhotos?: { id: number; capture_time: string | null }[]
  onClose: () => void
  onApplied: (message: string) => void
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

function formatCoordinate(value: number): string {
  return value.toFixed(2)
}

export function AssignPlaceDialog({ logicalPhotoIds, selectedPhotos = [], onClose, onApplied }: AssignPlaceDialogProps) {
  const [tab, setTab] = useState<Tab>('index')
  const [query, setQuery] = useState('')
  const [places, setPlaces] = useState<Place[]>([])
  const [selectedPlaceId, setSelectedPlaceId] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const [indexQuery, setIndexQuery] = useState('')
  const [indexSelection, setIndexSelection] = useState<PlaceIndexEntry | null>(null)
  const [selectedCountry, setSelectedCountry] = useState<string | null>(null)
  const [recentCities, setRecentCities] = useState<PlaceIndexEntry[]>(() => getRecentPlaceCities())

  const [newName, setNewName] = useState('')
  const [newCountry, setNewCountry] = useState('')
  const [newRegion, setNewRegion] = useState('')
  const [newCity, setNewCity] = useState('')
  const [newLatitude, setNewLatitude] = useState('')
  const [newLongitude, setNewLongitude] = useState('')
  const [busy, setBusy] = useState(false)
  const [directBusyCity, setDirectBusyCity] = useState<string | null>(null)
  const [sameDay, setSameDay] = useState(false)
  const [expandedIds, setExpandedIds] = useState<number[] | null>(null)
  const [expandBusy, setExpandBusy] = useState(false)
  const [expandError, setExpandError] = useState<string | null>(null)

  const selectedDates = useMemo(() => {
    const values = new Set<string>()
    for (const photo of selectedPhotos) {
      const date = photo.capture_time?.slice(0, 10)
      if (date) values.add(date)
    }
    return Array.from(values).sort()
  }, [selectedPhotos])

  const effectiveIds = expandedIds ?? logicalPhotoIds

  const toggleSameDay = async () => {
    if (expandBusy) return
    if (sameDay) {
      setSameDay(false)
      setExpandedIds(null)
      setExpandError(null)
      return
    }
    if (selectedDates.length === 0) return
    setExpandBusy(true)
    setExpandError(null)
    try {
      const ids = new Set(logicalPhotoIds)
      for (const date of selectedDates) {
        let page = 1
        let pages = 1
        while (page <= pages) {
          const result = await getLogicalPhotos({ date, page, pageSize: 200 })
          for (const item of result.items) ids.add(item.id)
          pages = result.pages
          page += 1
        }
      }
      setExpandedIds(Array.from(ids))
      setSameDay(true)
    } catch (caught: unknown) {
      setExpandError(errorMessage(caught))
    } finally {
      setExpandBusy(false)
    }
  }

  const indexResults = useMemo(() => {
    if (!indexQuery.trim()) {
      return selectedCountry ? browsePlaceIndex(selectedCountry, 30) : []
    }
    return searchPlaceIndexIn(indexQuery, { country: selectedCountry, limit: 30 })
  }, [indexQuery, selectedCountry])

  useEffect(() => {
    if (tab !== 'places') return
    let cancelled = false
    setLoading(true)
    setError(null)
    getPlaces({ q: query.trim() || undefined, page: 1, pageSize: 20 })
      .then((page) => {
        if (!cancelled) setPlaces(page.items)
      })
      .catch((caught: unknown) => {
        if (!cancelled) setError(errorMessage(caught))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => { cancelled = true }
  }, [query, tab])

  const startManual = () => {
    setSelectedPlaceId(null)
    setTab('manual')
  }

  const useIndexEntry = (entry: PlaceIndexEntry) => {
    setRecentCities(addRecentPlaceCity(entry))
    setIndexSelection(entry)
    setSelectedPlaceId(null)
    setNewName(entry.city)
    setNewCountry(entry.country)
    setNewRegion(entry.region ?? '')
    setNewCity(entry.city)
    setNewLatitude(String(entry.latitude))
    setNewLongitude(String(entry.longitude))
    setError(null)
    setTab('manual')
  }

  const apply = async () => {
    if (busy || effectiveIds.length === 0) return
    setBusy(true)
    setError(null)
    try {
      let placeId = selectedPlaceId
      if (placeId === null) {
        const name = newName.trim()
        if (!name) {
          setError('请选择已有地点、地点索引，或输入地点名称。')
          return
        }
        const latitude = newLatitude.trim() ? Number(newLatitude.trim()) : null
        const longitude = newLongitude.trim() ? Number(newLongitude.trim()) : null
        if (latitude !== null && (!Number.isFinite(latitude) || latitude < -90 || latitude > 90)) {
          setError('纬度需在 -90 到 90 之间。')
          return
        }
        if (longitude !== null && (!Number.isFinite(longitude) || longitude < -180 || longitude > 180)) {
          setError('经度需在 -180 到 180 之间。')
          return
        }
        const created = await createPlace({
          name,
          country: newCountry.trim() || null,
          region: newRegion.trim() || null,
          city: newCity.trim() || null,
          latitude,
          longitude,
        })
        placeId = created.place.id
      }
      const result = await assignLocationsBatch(effectiveIds, placeId)
      onApplied(`已为 ${effectiveIds.length} 张照片分配地点：${result.place?.name ?? '所选地点'}`)
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  const assignFromIndex = async (entry: PlaceIndexEntry) => {
    if (busy || directBusyCity !== null || effectiveIds.length === 0) return
    setDirectBusyCity(entry.city)
    setError(null)
    try {
      const created = await createPlace({
        name: entry.city,
        country: entry.country,
        region: entry.region,
        city: entry.city,
        latitude: entry.latitude,
        longitude: entry.longitude,
      })
      await assignLocationsBatch(effectiveIds, created.place.id)
      setRecentCities(addRecentPlaceCity(entry))
      onApplied(`已为 ${effectiveIds.length} 张照片直接分配到 ${entry.city}`)
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setDirectBusyCity(null)
    }
  }

  const selectedIndexLabel = indexSelection ? placeIndexLabel(indexSelection) : null

  return (
    <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <section className="modal modal-wide" role="dialog" aria-modal="true" aria-labelledby="assign-place-title">
        <header className="modal-header">
          <div>
            <p className="modal-kicker">整理 {effectiveIds.length} 张照片</p>
          {effectiveIds.length > 200 && (
            <p className="settings-note">已选照片超过 200 张，提交时会自动分成 {Math.ceil(effectiveIds.length / 200)} 批处理。</p>
          )}
            <h2 id="assign-place-title">分配地点</h2>
          </div>
          <button type="button" className="detail-close" onClick={onClose}>关闭</button>
        </header>

        <div className="assign-tabs" role="tablist" aria-label="地点选择方式">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'places'}
            className={tab === 'places' ? 'assign-tab assign-tab-active' : 'assign-tab'}
            onClick={() => setTab('places')}
          >
            已有地点
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'index'}
            className={tab === 'index' ? 'assign-tab assign-tab-active' : 'assign-tab'}
            onClick={() => setTab('index')}
          >
            地点索引
            <span className="assign-tab-hint">中国省市 · 日本 · 旅游国家</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'manual'}
            className={tab === 'manual' ? 'assign-tab assign-tab-active' : 'assign-tab'}
            onClick={startManual}
          >
            手动新建
          </button>
        </div>

        {selectedDates.length > 0 && (
          <label className="assign-day-option">
            <input
              type="checkbox"
              checked={sameDay}
              onChange={() => void toggleSameDay()}
              disabled={expandBusy}
            />
            <span>
              同时选中这些日期拍摄的全部照片
              <small>{selectedDates.join('、')}（含已定位照片，会覆盖原地点）</small>
            </span>
            {expandBusy && <span className="import-spinner" aria-hidden="true" />}
            {sameDay && <strong>共 {effectiveIds.length} 张</strong>}
          </label>
        )}
        {expandError && <p className="modal-error" role="alert">{expandError}</p>}

        <div className="modal-body assign-body">
          {tab === 'places' && (
            <>
              <label className="modal-search-label">
                搜索已有地点
                <input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="按名称、城市或国家搜索"
                />
              </label>
              {loading ? (
                <p className="modal-hint" role="status">正在加载地点…</p>
              ) : places.length === 0 ? (
                <div className="assign-empty">
                  <p>还没有匹配的地点。</p>
                  <button type="button" className="button-secondary" onClick={() => setTab('index')}>
                    用内置地点索引找找
                  </button>
                </div>
              ) : (
                <ul className="place-option-list">
                  {places.map((place) => (
                    <li key={place.id}>
                      <button
                        type="button"
                        className={`place-option${selectedPlaceId === place.id ? ' place-option-selected' : ''}`}
                        onClick={() => {
                          setSelectedPlaceId(selectedPlaceId === place.id ? null : place.id)
                          setIndexSelection(null)
                        }}
                      >
                        <span>{place.name}</span>
                        <span className="place-option-meta">
                          {[place.country, place.region, place.city].filter(Boolean).join(' · ') || '暂无地区信息'}
                          {place.latitude !== null && place.longitude !== null
                            ? ` · ${formatCoordinate(place.latitude)}, ${formatCoordinate(place.longitude)}`
                            : ''}
                          {` · ${place.photo_count} 张照片`}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}

          {tab === 'index' && (
            <>
              <label className="modal-search-label">
                搜索城市 / 省份 / 国家
                <input
                  value={indexQuery}
                  onChange={(event) => setIndexQuery(event.target.value)}
                  placeholder="例如：京都、杭州、巴黎、新西兰"
                  autoFocus
                />
              </label>

              <div className="index-country-chips" role="group" aria-label="按国家筛选">
                <button
                  type="button"
                  className={`index-country-chip${selectedCountry === null ? ' index-country-chip-active' : ''}`}
                  onClick={() => setSelectedCountry(null)}
                >
                  全部
                </button>
                {INDEX_COUNTRIES.map((facet) => (
                  <button
                    key={facet.country}
                    type="button"
                    className={`index-country-chip${selectedCountry === facet.country ? ' index-country-chip-active' : ''}`}
                    onClick={() => setSelectedCountry(selectedCountry === facet.country ? null : facet.country)}
                  >
                    {facet.country}
                    <span className="index-country-count">{facet.count}</span>
                  </button>
                ))}
              </div>

              <p className="modal-hint">
                内置 648 个中国省市、日本都道府县/城市和常见旅游国家城市；选中后自动填入城市中心坐标，可直接用于地图定位。
              </p>

              {indexQuery.trim() === '' && selectedCountry === null ? (
                <div className="index-sections">
                  {recentCities.length > 0 && (
                    <section className="index-section">
                      <h4>最近使用</h4>
                      <div className="index-hints">
                        {recentCities.map((entry) => (
                          <button key={placeIndexLabel(entry)} type="button" className="index-hint-chip index-recent-chip" onClick={() => useIndexEntry(entry)}>
                            {entry.city}
                            <span className="index-hint-sub">{[entry.country, entry.region].filter(Boolean).join(' · ')}</span>
                          </button>
                        ))}
                      </div>
                    </section>
                  )}
                  <section className="index-section">
                    <h4>常用旅行城市</h4>
                    <div className="index-hints">
                      {HOT_CITIES.map((entry) => (
                        <button key={placeIndexLabel(entry)} type="button" className="index-hint-chip" onClick={() => useIndexEntry(entry)}>
                          {entry.city}
                          <span className="index-hint-sub">{entry.country}</span>
                        </button>
                      ))}
                    </div>
                  </section>
                </div>
              ) : indexResults.length === 0 ? (
                <p className="modal-hint">没有匹配的城市；可以换关键词、切换国家，或在「手动新建」里填任意地点。</p>
              ) : (
                <>
                  <p className="index-result-title">
                    {selectedCountry ? `${selectedCountry} · ` : ''}
                    {indexQuery.trim() ? '搜索结果' : '城市列表'}
                    <span>{indexResults.length}</span>
                  </p>
                  <ul className="place-option-list">
                    {indexResults.map((entry) => (
                      <li key={placeIndexLabel(entry) + entry.latitude + ',' + entry.longitude} className="index-option-wrap">
                        <button type="button" className="place-option index-option" onClick={() => useIndexEntry(entry)}>
                          <span>
                            {entry.city}
                            <span className="index-option-region">{[entry.country, entry.region].filter(Boolean).join(' · ')}</span>
                          </span>
                          <span className="place-option-meta">{placeIndexCoordinates(entry)}</span>
                        </button>
                        <button
                          type="button"
                          className="index-direct-button"
                          disabled={busy || directBusyCity !== null}
                          onClick={() => void assignFromIndex(entry)}
                        >
                          {directBusyCity === entry.city ? '分配中…' : '直接分配'}
                        </button>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </>
          )}

          {tab === 'manual' && (
            <>
              {selectedIndexLabel && (
                <p className="index-selected">
                  已从索引选择：<strong>{selectedIndexLabel}</strong>，坐标已自动填入，可按需改名后分配。
                </p>
              )}
              <div className="modal-row">
                <label>
                  名称
                  <input value={newName} onChange={(event) => setNewName(event.target.value)} maxLength={200} placeholder="例如：清水寺" />
                </label>
                <label>
                  国家
                  <input value={newCountry} onChange={(event) => setNewCountry(event.target.value)} />
                </label>
                <label>
                  省份 / 地区
                  <input value={newRegion} onChange={(event) => setNewRegion(event.target.value)} />
                </label>
                <label>
                  城市
                  <input value={newCity} onChange={(event) => setNewCity(event.target.value)} />
                </label>
                <label>
                  纬度
                  <input value={newLatitude} onChange={(event) => setNewLatitude(event.target.value)} inputMode="decimal" />
                </label>
                <label>
                  经度
                  <input value={newLongitude} onChange={(event) => setNewLongitude(event.target.value)} inputMode="decimal" />
                </label>
              </div>
            </>
          )}

          {error && <p className="modal-error" role="alert">{error}</p>}
        </div>

        <footer className="modal-footer">
          <button type="button" className="button-secondary" onClick={onClose}>取消</button>
          <button
            type="button"
            className="button-primary"
            disabled={busy || (tab === 'places' ? selectedPlaceId === null : !newName.trim())}
            onClick={() => void apply()}
          >
            {busy ? '正在分配…' : selectedPlaceId !== null ? '分配所选地点' : '创建并分配'}
          </button>
        </footer>
      </section>
    </div>
  )
}