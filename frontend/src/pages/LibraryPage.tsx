import { useEffect, useMemo, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { resolveApiUrl } from '../api/client'
import { getLocationCoverage } from '../api/location'
import { getLibrarySettings } from '../api/libraryAdmin'
import { getLogicalPhotoCalendar } from '../api/logicalPhotos'
import { getTags } from '../api/tags'
import type { TagItem } from '../api/tags'
import { FirstRunDialog } from '../components/FirstRunDialog'
import type { CalendarYear } from '../api/logicalPhotos'
import { AddToCollectionDialog } from '../components/AddToCollectionDialog'
import { CompactMemoriesStrip } from '../components/CalendarMemoriesView'
import { DayPhotosDialog } from '../components/DayPhotosDialog'
import { ImportPhotosDialog } from '../components/ImportPhotosDialog'
import { OrganizePhotosDialog } from '../components/OrganizePhotosDialog'
import { TagAssignDialog } from '../components/TagAssignDialog'
import { AssignPlaceDialog } from '../components/AssignPlaceDialog'
import { PhotoCard } from '../components/PhotoCard'
import { PhotoDetailDialog } from '../components/PhotoDetailDialog'
import { clearLocationsBatch, confirmLocationsBatch } from '../api/location'
import { useFavoriteToggle } from '../hooks/useFavoriteToggle'
import { useLogicalPhotoFeed } from '../hooks/useLogicalPhotoFeed'
import type { LocationCoverage } from '../types/location'
import type { LogicalPhotoListItem } from '../types/logicalPhoto'

type PhotoLayout = 'masonry' | 'grid' | 'large' | 'theater'
type LibraryFilter = 'all' | 'favorites' | 'missing' | 'located'
type MediaKindFilter = 'raw' | 'live' | 'video' | undefined
type BatchDialog = 'assign' | 'album' | 'trip' | 'tag' | null

const PAGE_SIZE_OPTIONS = [12, 24, 48] as const

function defaultPageSize(): number {
  try {
    const saved = Number(window.localStorage.getItem('photolibrary.pageSize'))
    if (saved === 12 || saved === 24 || saved === 48) return saved
  } catch {
    // ignore
  }
  return typeof window !== 'undefined' && window.innerWidth >= 1800 ? 24 : 12
}

const FILTERS: { key: LibraryFilter; label: string }[] = [
  { key: 'all', label: '全部' },
  { key: 'favorites', label: '收藏' },
  { key: 'located', label: '已定位' },
  { key: 'missing', label: '未识别' },
]

function readLibraryUrlState(): { filter: LibraryFilter; q: string; year?: number; month?: number; tag?: number } {
  const fallback = { filter: 'all' as LibraryFilter, q: '' as string, year: undefined as number | undefined, month: undefined as number | undefined, tag: undefined as number | undefined }
  try {
    const query = window.location.hash.split('?')[1] ?? ''
    const params = new URLSearchParams(query)
    const rawFilter = params.get('filter')
    const filter: LibraryFilter = rawFilter === 'favorites' || rawFilter === 'located' || rawFilter === 'missing' ? rawFilter : 'all'
    const q = (params.get('q') ?? '').slice(0, 100)
    const yearValue = Number(params.get('year'))
    const monthValue = Number(params.get('month'))
    const year = Number.isInteger(yearValue) && yearValue >= 1900 && yearValue <= 2200 ? yearValue : undefined
    const month = year !== undefined && Number.isInteger(monthValue) && monthValue >= 1 && monthValue <= 12 ? monthValue : undefined
    const tagValue = Number(params.get('tag'))
    const tag = Number.isInteger(tagValue) && tagValue > 0 ? tagValue : undefined
    return { filter, q, year, month, tag }
  } catch {
    return fallback
  }
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

function monthKey(item: LogicalPhotoListItem): string {
  const capture = item.representative.capture_time
  return capture ? capture.slice(0, 7) : 'unknown'
}

function monthLabel(key: string): string {
  if (key === 'unknown') return '日期未知'
  const [year, month] = key.split('-')
  return year + ' 年 ' + Number(month) + ' 月'
}

interface MonthGroup {
  key: string
  label: string
  items: LogicalPhotoListItem[]
}

export function LibraryPage({ active, photoLayout }: { active: boolean; photoLayout: PhotoLayout }) {
  const initialUrlState = useRef(readLibraryUrlState()).current
  const [filter, setFilter] = useState<LibraryFilter>(initialUrlState.filter)
  const [searchInput, setSearchInput] = useState(initialUrlState.q)
  const [searchQuery, setSearchQuery] = useState(initialUrlState.q)
  const [timeYear, setTimeYear] = useState<number | undefined>(initialUrlState.year)
  const [timeMonth, setTimeMonth] = useState<number | undefined>(initialUrlState.month)
  const [tagId, setTagId] = useState<number | undefined>(initialUrlState.tag)
  const [tags, setTags] = useState<TagItem[]>([])
  const [searchFocused, setSearchFocused] = useState(false)
  const [showFirstRun, setShowFirstRun] = useState(false)
  const [calendar, setCalendar] = useState<CalendarYear[]>([])
  const [libraryTotal, setLibraryTotal] = useState<number | null>(null)
  const [pageSize, setPageSize] = useState<number>(() => defaultPageSize())
  const [minRating, setMinRating] = useState<number | undefined>(undefined)
  const [mediaKind, setMediaKind] = useState<MediaKindFilter>(undefined)
  const [heroCollapsed, setHeroCollapsed] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem('photolibrary.heroCollapsed') === '1'
    } catch {
      return false
    }
  })
  const [openMemoryDay, setOpenMemoryDay] = useState<string | null>(null)
  const [page, setPage] = useState(1)
  const feed = useLogicalPhotoFeed({
    page,
    pageSize,
    favorite: filter === 'favorites' ? true : undefined,
    min_rating: minRating,
    media_kind: mediaKind,
    location: filter === 'missing' ? 'missing' : filter === 'located' ? 'located' : undefined,
    q: searchQuery || undefined,
    year: timeYear,
    month: timeMonth,
    tag_id: tagId,
  })
  const favorites = useFavoriteToggle()
  const [openLogicalPhotoId, setOpenLogicalPhotoId] = useState<number | null>(null)
  const [selectionMode, setSelectionMode] = useState(false)
  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [batchDialog, setBatchDialog] = useState<BatchDialog>(null)
  const [batchBusy, setBatchBusy] = useState(false)
  const [batchMessage, setBatchMessage] = useState<string | null>(null)
  const [batchError, setBatchError] = useState<string | null>(null)
  const [showImport, setShowImport] = useState(false)
  const [showOrganize, setShowOrganize] = useState(false)
  const [coverage, setCoverage] = useState<LocationCoverage | null>(null)
  const [expandedMonths, setExpandedMonths] = useState<Set<string>>(new Set())
  const [showBackToTop, setShowBackToTop] = useState(false)
  const initializedFilter = useRef<string | null>(null)
  const knownGroupKeys = useRef<Set<string>>(new Set())

  useEffect(() => {
    getLocationCoverage().then(setCoverage).catch(() => {})
  }, [])

  useEffect(() => {
    getLogicalPhotoCalendar()
      .then((value) => setCalendar(value.years))
      .catch(() => {})
  }, [])

  useEffect(() => {
    getTags({ sort: 'count' })
      .then((result) => setTags(result.items))
      .catch(() => {})
  }, [batchMessage])

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setSearchQuery(searchInput.trim())
    }, 320)
    return () => window.clearTimeout(timer)
  }, [searchInput])

  useEffect(() => {
    if (timeYear === undefined) setTimeMonth(undefined)
  }, [timeYear])

  useEffect(() => {
    getLibrarySettings()
      .then((settings) => {
        if (!settings.library_root) setShowFirstRun(true)
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    const params = new URLSearchParams()
    if (filter !== 'all') params.set('filter', filter)
    if (searchQuery) params.set('q', searchQuery)
    if (timeYear !== undefined) params.set('year', String(timeYear))
    if (timeMonth !== undefined) params.set('month', String(timeMonth))
    if (tagId !== undefined) params.set('tag', String(tagId))
    const query = params.toString()
    const target = '#/library' + (query ? '?' + query : '')
    const currentHash = window.location.hash
    const onLibraryRoute = currentHash === '' || currentHash === '#' || currentHash === '#/' || currentHash.indexOf('#/library') === 0
    if (currentHash !== target && onLibraryRoute && (query || currentHash.indexOf('#/library?') === 0)) {
      window.history.pushState(null, '', target)
    }
  }, [filter, searchQuery, timeYear, timeMonth, tagId])

  useEffect(() => {
    const syncFromUrl = () => {
      const currentHash = window.location.hash
      if (currentHash !== '' && currentHash !== '#' && currentHash !== '#/' && currentHash.indexOf('#/library') !== 0) return
      const next = readLibraryUrlState()
      setFilter(next.filter)
      setSearchInput(next.q)
      setSearchQuery(next.q)
      setTimeYear(next.year)
      setTimeMonth(next.month)
      setTagId(next.tag)
    }
    window.addEventListener('hashchange', syncFromUrl)
    window.addEventListener('popstate', syncFromUrl)
    return () => {
      window.removeEventListener('hashchange', syncFromUrl)
      window.removeEventListener('popstate', syncFromUrl)
    }
  }, [])

  useEffect(() => {
    if (
      filter === 'all' &&
      !searchQuery &&
      timeYear === undefined &&
      tagId === undefined &&
      minRating === undefined &&
      mediaKind === undefined &&
      feed.total !== null
    ) {
      setLibraryTotal(feed.total)
    }
  }, [filter, searchQuery, timeYear, tagId, minRating, mediaKind, feed.total])

  useEffect(() => {
    if (!active) {
      setOpenLogicalPhotoId(null)
      setSelectionMode(false)
      setSelectedIds([])
      setBatchDialog(null)
    }
  }, [active])

  useEffect(() => {
    const handleScroll = () => setShowBackToTop(window.scrollY > 700)
    window.addEventListener('scroll', handleScroll, { passive: true })
    handleScroll()
    return () => window.removeEventListener('scroll', handleScroll)
  }, [])

  const groups = useMemo<MonthGroup[]>(() => {
    const map = new Map<string, MonthGroup>()
    for (const item of feed.items) {
      const key = monthKey(item)
      const existing = map.get(key)
      if (existing) {
        existing.items.push(item)
      } else {
        map.set(key, { key, label: monthLabel(key), items: [item] })
      }
    }
    return Array.from(map.values())
  }, [feed.items])

  const filterSignature = `${filter}|${searchQuery}|${timeYear ?? ''}|${timeMonth ?? ''}|${tagId ?? ''}|${minRating ?? ''}|${mediaKind ?? ''}`

  useEffect(() => {
    if (groups.length === 0) return
    setExpandedMonths((previous) => {
      const keys = groups.map((group) => group.key)
      const isNewFilter = initializedFilter.current !== filterSignature
      const newKeys = keys.filter((key) => !knownGroupKeys.current.has(key))
      knownGroupKeys.current = new Set(keys)
      if (isNewFilter) {
        initializedFilter.current = filterSignature
        return new Set(keys.slice(0, 2))
      }
      if (newKeys.length > 0 && !keys.some((key) => previous.has(key))) {
        return new Set([...previous, ...newKeys])
      }
      return previous
    })
  }, [filterSignature, groups])

  useEffect(() => { setPage(1) }, [filter, searchQuery, timeYear, timeMonth, tagId, minRating, mediaKind, pageSize])

  const updatePageSize = (next: number) => {
    setPageSize(next)
    try {
      window.localStorage.setItem('photolibrary.pageSize', String(next))
    } catch {
      // ignore
    }
  }

  const toggleHero = () => {
    setHeroCollapsed((prev) => {
      const next = !prev
      try {
        window.localStorage.setItem('photolibrary.heroCollapsed', next ? '1' : '0')
      } catch {
        // ignore
      }
      return next
    })
  }

  const hasActiveFilters =
    filter !== 'all' ||
    Boolean(searchQuery) ||
    timeYear !== undefined ||
    timeMonth !== undefined ||
    tagId !== undefined ||
    minRating !== undefined ||
    mediaKind !== undefined

  const resetAllFilters = () => {
    setFilter('all')
    setSearchInput('')
    setSearchQuery('')
    setTimeYear(undefined)
    setTimeMonth(undefined)
    setTagId(undefined)
    setMinRating(undefined)
    setMediaKind(undefined)
  }

  const favoriteFor = (item: LogicalPhotoListItem) =>
    favorites.favoriteFor(item.id, item.representative.favorite)

  const toggleFavorite = async (item: LogicalPhotoListItem) => {
    await favorites.toggle(item.id, favoriteFor(item))
  }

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
    setBatchDialog(null)
  }

  const finishBatch = async (message: string) => {
    setBatchMessage(message)
    setBatchError(null)
    exitSelection()
    await feed.reload()
  }

  const clearSelected = async () => {
    if (selectedIds.length === 0 || batchBusy) return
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

  const confirmSelected = async () => {
    if (selectedIds.length === 0 || batchBusy) return
    setBatchBusy(true)
    setBatchError(null)
    try {
      const result = await confirmLocationsBatch(selectedIds)
      await finishBatch(
        '已确认 ' + result.confirmed + ' 条地点建议' +
          (result.skipped_manual ? '，保留 ' + result.skipped_manual + ' 个手工地点' : '') +
          (result.skipped_no_assignment ? '，' + result.skipped_no_assignment + ' 张没有建议' : ''),
      )
    } catch (caught: unknown) {
      setBatchError(errorMessage(caught))
    } finally {
      setBatchBusy(false)
    }
  }

  const toggleMonth = (key: string) => {
    setExpandedMonths((existing) => {
      const next = new Set(existing)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  const jumpToMonth = (key: string) => {
    setExpandedMonths((existing) => new Set(existing).add(key))
    window.setTimeout(() => {
      document.getElementById('month-' + key.replace('-', ''))?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }, 30)
  }

  const renderCard = (item: LogicalPhotoListItem, index: number) => (
    <PhotoCard
      key={item.id}
      logicalPhotoId={item.id}
      photo={item.representative}
      memberCount={item.member_count}
      eager={index < 8}
      favorite={favoriteFor(item)}
      onToggleFavorite={() => void toggleFavorite(item)}
      selectable={selectionMode}
      selected={selectedIds.includes(item.id)}
      onToggleSelect={() => toggleSelect(item.id)}
      onOpen={() => setOpenLogicalPhotoId(item.id)}
      searchQuery={searchQuery || undefined}
    />
  )

  const filterLabel = FILTERS.find((entry) => entry.key === filter)?.label ?? '全部'
  const heroTotal = libraryTotal ?? feed.total
  const grouped = photoLayout !== 'theater'
  const openIndex = openLogicalPhotoId !== null ? feed.items.findIndex((item) => item.id === openLogicalPhotoId) : -1

  return (
    <main className="main-content" data-view="library">
      {heroCollapsed ? (
        <section className="library-hero-compact" aria-label="照片库概览栏">
          <div className="hero-compact-info">
            <h1>照片库</h1>
            {heroTotal !== null && <span className="hero-compact-stat">{heroTotal.toLocaleString()} 张照片</span>}
            {coverage && <span className="hero-compact-stat">{coverage.located_logical_photos.toLocaleString()} 已定位</span>}
          </div>
          <div className="hero-compact-actions">
            {!selectionMode ? (
              <button
                type="button"
                className="button-primary"
                onClick={() => {
                  setSelectionMode(true)
                  setBatchMessage(null)
                  setBatchError(null)
                }}
              >
                选择照片
              </button>
            ) : (
              <button type="button" className="button-primary" onClick={exitSelection}>
                完成选择
              </button>
            )}
            <button type="button" className="button-secondary" onClick={() => setShowImport(true)}>导入照片</button>
            <button type="button" className="button-secondary" onClick={() => setShowOrganize(true)}>按日期整理</button>
            <button type="button" className="hero-collapse-toggle hero-collapse-toggle-light" onClick={toggleHero}>展开横幅 ▾</button>
          </div>
        </section>
      ) : (
        <section className="library-hero">
          <button
            type="button"
            className="hero-collapse-toggle"
            onClick={toggleHero}
            title="收起顶部横幅以展示更多照片"
          >
            收起横幅 ▴
          </button>
          <div className="hero-collage" aria-hidden="true">
            {feed.items.slice(0, 6).map((item, index) => {
              const thumb = item.representative.thumbnail_url
              if (!thumb) return null
              let url = ''
              try {
                url = resolveApiUrl(thumb)
              } catch {
                return null
              }
              return <img key={item.id} src={url} alt="" loading="eager" style={{ '--hero-index': index } as CSSProperties} />
            })}
          </div>
          <div className="hero-content">
            <p className="hero-kicker">PhotoLibrary · 本地优先</p>
            <h1>照片库</h1>
            <p className="hero-subtitle">按月浏览、折叠收起、快速筛选；照片再多也不费劲。</p>
            <div className="hero-stats">
              {heroTotal !== null && <span className="hero-chip">{heroTotal.toLocaleString()} 张照片</span>}
              {coverage && (
                <span className="hero-chip">{coverage.located_logical_photos.toLocaleString()} 张已定位</span>
              )}
              {coverage && coverage.without_location > 0 && (
                <span className="hero-chip hero-chip-warm">{coverage.without_location.toLocaleString()} 张待整理</span>
              )}
            </div>
            <div className="hero-actions">
              {!selectionMode ? (
                <button
                  type="button"
                  className="hero-button"
                  onClick={() => {
                    setSelectionMode(true)
                    setBatchMessage(null)
                    setBatchError(null)
                  }}
                >
                  选择照片
                </button>
              ) : (
                <button type="button" className="hero-button" onClick={exitSelection}>
                  完成选择
                </button>
              )}
              <button type="button" className="hero-button hero-button-ghost" onClick={() => setShowImport(true)}>
                导入照片
              </button>
              <button type="button" className="hero-button hero-button-ghost" onClick={() => setShowOrganize(true)}>
                按日期整理
              </button>
              <a className="hero-link" href="#/map">在地图上查看 →</a>
            </div>
          </div>
        </section>
      )}

      <CompactMemoriesStrip onOpenDay={setOpenMemoryDay} />

      {batchMessage && <p className="batch-message" role="status">{batchMessage}</p>}
      {batchError && <p className="inline-error" role="alert">{batchError}</p>}
      {favorites.error && <p className="inline-error" role="alert">{favorites.error}</p>}

      {selectionMode && (
        <div className="selection-bar" role="region" aria-label="Selection actions">
          <span className="selection-count">已选 {selectedIds.length} 张</span>
          <div className="selection-actions">
            <button type="button" disabled={selectedIds.length === 0 || batchBusy} onClick={() => setBatchDialog('assign')}>分配地点</button>
            <button type="button" disabled={selectedIds.length === 0 || batchBusy} onClick={() => setBatchDialog('album')}>加入相册</button>
            <button type="button" disabled={selectedIds.length === 0 || batchBusy} onClick={() => setBatchDialog('trip')}>加入旅行</button>
            <button type="button" disabled={selectedIds.length === 0 || batchBusy} onClick={() => setBatchDialog('tag')}>加标签</button>
            <button type="button" disabled={selectedIds.length === 0 || batchBusy} onClick={() => void confirmSelected()}>确认建议</button>
            <button type="button" disabled={selectedIds.length === 0 || batchBusy} onClick={() => void clearSelected()}>清除地点</button>
          </div>
        </div>
      )}

      <div className="library-filter-bar">
        <div className="library-filters" role="group" aria-label="照片筛选">
          {FILTERS.map((entry) => (
            <button
              key={entry.key}
              type="button"
              className={'library-filter' + (filter === entry.key ? ' library-filter-active' : '')}
              aria-pressed={filter === entry.key}
              onClick={() => setFilter(entry.key)}
            >
              {entry.label}
            </button>
          ))}
        </div>
        <div className="library-quick-pills" role="group" aria-label="快捷规格筛选">
          <button
            type="button"
            className={`time-chip${minRating === 4 ? ' time-chip-active' : ''}`}
            aria-pressed={minRating === 4}
            onClick={() => setMinRating(minRating === 4 ? undefined : 4)}
          >
            ★ 4+
          </button>
          <button
            type="button"
            className={`time-chip${mediaKind === 'raw' ? ' time-chip-active' : ''}`}
            aria-pressed={mediaKind === 'raw'}
            onClick={() => setMediaKind(mediaKind === 'raw' ? undefined : 'raw')}
          >
            RAW
          </button>
          <button
            type="button"
            className={`time-chip${mediaKind === 'live' ? ' time-chip-active' : ''}`}
            aria-pressed={mediaKind === 'live'}
            onClick={() => setMediaKind(mediaKind === 'live' ? undefined : 'live')}
          >
            Live
          </button>
          <button
            type="button"
            className={`time-chip${mediaKind === 'video' ? ' time-chip-active' : ''}`}
            aria-pressed={mediaKind === 'video'}
            onClick={() => setMediaKind(mediaKind === 'video' ? undefined : 'video')}
          >
            视频
          </button>
          <button type="button" className="semantic-link" onClick={() => { window.location.hash = '#/search' }}>
            语义搜索
          </button>
          {hasActiveFilters && (
            <button type="button" className="filter-reset-btn" onClick={resetAllFilters}>
              清空筛选 ×
            </button>
          )}
        </div>
        <div className="library-search">
          <svg className="library-search-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
          <input
            value={searchInput}
            onChange={(event) => setSearchInput(event.target.value)}
            placeholder="搜索文件名 / 地点 / 相机 / 相册 / 旅行 / 标签…"
            aria-label="搜索照片"
            autoComplete="off"
            onFocus={() => setSearchFocused(true)}
            onBlur={() => setSearchFocused(false)}
          />
          {(searchFocused || searchInput) && (
            <div className="library-search-hint" role="note">
              搜索范围：文件名 · 地点 · 相机 · 相册 · 旅行 · 标签
            </div>
          )}
          {searchInput && (
            <button type="button" className="library-search-clear" aria-label="清除搜索" onClick={() => { setSearchInput(''); setSearchQuery('') }}>
              ×
            </button>
          )}
        </div>
        {feed.total !== null && (
          <span className="library-filter-count">
            {searchQuery || timeYear !== undefined || filter !== 'all'
              ? '匹配 ' + feed.total.toLocaleString() + ' 张'
              : '共 ' + feed.total.toLocaleString() + ' 张'}
          </span>
        )}
      </div>

      {calendar.length > 0 && (
        <div className="time-filter" role="group" aria-label="时间筛选">
          <span className="time-filter-label">时间</span>
          <button
            type="button"
            className={'time-chip' + (timeYear === undefined ? ' time-chip-active' : '')}
            aria-pressed={timeYear === undefined}
            onClick={() => { setTimeYear(undefined); setTimeMonth(undefined) }}
          >
            全部时间
          </button>
          {calendar.map((entry) => (
            <button
              key={entry.year}
              type="button"
              className={'time-chip' + (timeYear === entry.year ? ' time-chip-active' : '')}
              aria-pressed={timeYear === entry.year}
              onClick={() => { setTimeYear(entry.year); setTimeMonth(undefined) }}
            >
              {entry.year} 年 <span className="time-chip-count">{entry.count}</span>
            </button>
          ))}
          {timeYear !== undefined && (
            <div className="time-month-row">
              <button
                type="button"
                className={'time-chip time-chip-small' + (timeMonth === undefined ? ' time-chip-active' : '')}
                onClick={() => setTimeMonth(undefined)}
              >
                全部月份
              </button>
              {(calendar.find((entry) => entry.year === timeYear)?.months ?? []).map((entry) => (
                <button
                  key={entry.month}
                  type="button"
                  className={'time-chip time-chip-small' + (timeMonth === entry.month ? ' time-chip-active' : '')}
                  onClick={() => setTimeMonth(entry.month)}
                >
                  {entry.month} 月 <span className="time-chip-count">{entry.count}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {tags.length > 0 && (
        <div className="time-filter tag-filter" role="group" aria-label="标签筛选">
          <span className="time-filter-label">标签</span>
          <button
            type="button"
            className={'time-chip' + (tagId === undefined ? ' time-chip-active' : '')}
            aria-pressed={tagId === undefined}
            onClick={() => setTagId(undefined)}
          >
            全部标签
          </button>
          {tags.map((tag) => (
            <button
              key={tag.id}
              type="button"
              className={'time-chip' + (tagId === tag.id ? ' time-chip-active' : '')}
              aria-pressed={tagId === tag.id}
              onClick={() => setTagId(tag.id)}
            >
              # {tag.name} <span className="time-chip-count">{tag.photo_count}</span>
            </button>
          ))}
        </div>
      )}

      {groups.length > 1 && grouped && (
        <nav className="month-nav" aria-label="月份快捷导航">
          {groups.map((group) => (
            <button key={group.key} type="button" className="month-nav-chip" onClick={() => jumpToMonth(group.key)}>
              {group.label.replace(' 年 ', '年').replace(' 月', '月')} · {group.items.length}
            </button>
          ))}
        </nav>
      )}

      {feed.loading && (
        <div className="skeleton-grid" aria-hidden="true">
          {Array.from({ length: 8 }).map((_, index) => (
            <div key={index} className="skeleton-card" />
          ))}
        </div>
      )}

      {!feed.loading && feed.error && (
        <div className="error-state" role="alert">
          <h2>无法加载照片库</h2>
          <p>{feed.error}</p>
          <button type="button" onClick={() => void feed.reload()}>重试</button>
        </div>
      )}

      {!feed.loading && !feed.error && (
        feed.items.length === 0 ? (
          <p className="empty-state">
            {searchQuery
              ? '没有找到与「' + searchQuery + '」匹配的照片。'
              : timeYear !== undefined
                ? (timeMonth !== undefined ? timeYear + ' 年 ' + timeMonth + ' 月没有照片。' : timeYear + ' 年没有照片。')
                : filter === 'all'
                  ? tagId !== undefined
                    ? '该标签下还没有照片。'
                    : '还没有照片。'
                  : '没有符合「' + filterLabel + '」筛选的照片。'}
          </p>
        ) : grouped ? (
          <>
            {groups.map((group) => {
              const expanded = expandedMonths.has(group.key)
              return (
                <section className="month-group" key={group.key} id={'month-' + group.key.replace('-', '')}>
                  <header className="month-group-header">
                    <button
                      type="button"
                      className="month-toggle"
                      aria-expanded={expanded}
                      aria-label={expanded ? '收起 ' + group.label : '展开 ' + group.label}
                      onClick={() => toggleMonth(group.key)}
                    >
                      {expanded ? '▾' : '▸'}
                    </button>
                    <h2>{group.label}</h2>
                    <span className="month-count">{group.items.length} 张</span>
                  </header>
                  {expanded && (
                    <div className="photo-grid" aria-label={group.label}>
                      {group.items.map((logicalPhoto, index) => renderCard(logicalPhoto, index))}
                    </div>
                  )}
                </section>
              )
            })}
          </>
        ) : (
          <div className="photo-grid" aria-label="照片列表">
            {feed.items.map((logicalPhoto, index) => renderCard(logicalPhoto, index))}
          </div>
        )
      )}

      {!feed.loading && !feed.error && feed.items.length > 0 && (
        <div className="library-pager" aria-label="照片翻页">
          <div className="pager-nav">
            <button type="button" className="button-secondary" disabled={page <= 1 || feed.loading} onClick={() => setPage(1)}>首页</button>
            <button type="button" className="button-secondary" disabled={page <= 1 || feed.loading} onClick={() => setPage((value) => Math.max(1, value - 1))}>上一页</button>
            <span className="pager-status">第 <strong>{page}</strong> / {Math.max(1, feed.totalPages)} 页</span>
            <button type="button" className="button-secondary" disabled={page >= feed.totalPages || feed.loading} onClick={() => setPage((value) => value + 1)}>下一页</button>
            <button type="button" className="button-secondary" disabled={page >= feed.totalPages || feed.loading} onClick={() => setPage(Math.max(1, feed.totalPages))}>末页</button>
          </div>
          <div className="pager-sizes" role="group" aria-label="每页显示张数">
            <span>每页</span>
            {PAGE_SIZE_OPTIONS.map((opt) => (
              <button
                key={opt}
                type="button"
                className={`pager-size-btn${pageSize === opt ? ' pager-size-btn-active' : ''}`}
                aria-pressed={pageSize === opt}
                onClick={() => updatePageSize(opt)}
              >
                {opt} 张
              </button>
            ))}
          </div>
        </div>
      )}

      {showBackToTop && (
        <button type="button" className="back-to-top" aria-label="回到顶部" onClick={() => window.scrollTo({ top: 0, behavior: 'smooth' })}>
          ↑
        </button>
      )}

      {batchDialog === 'assign' && (
        <AssignPlaceDialog
          logicalPhotoIds={selectedIds}
          selectedPhotos={feed.items.filter((item) => selectedIds.includes(item.id)).map((item) => ({ id: item.id, capture_time: item.representative.capture_time }))}
          onClose={() => setBatchDialog(null)}
          onApplied={(message) => void finishBatch(message)}
        />
      )}
      {batchDialog === 'album' && (
        <AddToCollectionDialog
          kind="album"
          logicalPhotoIds={selectedIds}
          onClose={() => setBatchDialog(null)}
          onApplied={(message) => void finishBatch(message)}
        />
      )}
      {batchDialog === 'tag' && (
        <TagAssignDialog
          logicalPhotoIds={selectedIds}
          onClose={() => setBatchDialog(null)}
          onApplied={(message) => void finishBatch(message)}
        />
      )}
      {batchDialog === 'trip' && (
        <AddToCollectionDialog
          kind="trip"
          logicalPhotoIds={selectedIds}
          onClose={() => setBatchDialog(null)}
          onApplied={(message) => void finishBatch(message)}
        />
      )}

      {showFirstRun && (
        <FirstRunDialog onClose={() => setShowFirstRun(false)} onDone={() => window.location.reload()} />
      )}

      {showOrganize && (
        <OrganizePhotosDialog
          onClose={() => setShowOrganize(false)}
          onDone={() => window.location.reload()}
        />
      )}

      {showImport && (
        <ImportPhotosDialog
          onClose={() => setShowImport(false)}
          onDone={() => window.location.reload()}
        />
      )}

      {openLogicalPhotoId !== null && (
        <PhotoDetailDialog
          logicalPhotoId={openLogicalPhotoId}
          onClose={() => setOpenLogicalPhotoId(null)}
          onFavoriteChanged={(logicalPhotoId, favorite) => favorites.setFavoriteValue(logicalPhotoId, favorite)}
          onPrev={openIndex > 0 ? () => setOpenLogicalPhotoId(feed.items[openIndex - 1].id) : undefined}
          onNext={openIndex >= 0 && openIndex + 1 < feed.items.length ? () => setOpenLogicalPhotoId(feed.items[openIndex + 1].id) : undefined}
          positionLabel={openIndex >= 0 ? `${openIndex + 1} / ${feed.items.length}` : undefined}
        />
      )}

      {openMemoryDay !== null && (
        <DayPhotosDialog dayKey={openMemoryDay} onClose={() => setOpenMemoryDay(null)} />
      )}
    </main>
  )
}