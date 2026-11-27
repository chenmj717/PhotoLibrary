import { useCallback, useEffect, useMemo, useState } from 'react'
import { getTimelineSummary } from '../api/timeline'
import { CalendarMonthView, MemoriesRetrospectView } from '../components/CalendarMemoriesView'
import { DayPhotosDialog } from '../components/DayPhotosDialog'
import { PhotoStack } from '../components/PhotoStack'
import { MAX_PULSE_ZOOM, pulseZoomLabel } from '../components/TimelinePulse'
import { TimelineRiver } from '../components/TimelineRiver'
import type { PulseDay } from '../components/TimelinePulse'
import type { TimelineSummary } from '../types/timeline'
import '../timeline-v2.css'

type TimelineTab = 'river' | 'calendar' | 'memories'

interface PlaceTotal {
  place_id: number
  name: string
  photoCount: number
}

const PLACE_COLORS = ['#2f6f4f', '#b07d3f', '#4a7f8c', '#8a5a86', '#7a8a3f', '#b1543f', '#5b6bb0', '#3f8a73']
const nameCollator = new Intl.Collator('zh-Hans', { numeric: true })

function readTimelineTabFromHash(): TimelineTab {
  const query = window.location.hash.split('?')[1] ?? ''
  const tab = new URLSearchParams(query).get('tab')
  if (tab === 'calendar' || tab === 'memories') return tab
  return 'river'
}

function placeColor(placeId: number): string {
  return PLACE_COLORS[Math.abs(Math.round(placeId)) % PLACE_COLORS.length]
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

function spanLabel(days: PulseDay[]): string {
  if (days.length === 0) return '—'
  const first = days[0].key
  const last = days[days.length - 1].key
  const firstLabel = first.slice(0, 4) + '.' + first.slice(5, 7)
  const lastLabel = last.slice(0, 4) + '.' + last.slice(5, 7)
  return firstLabel === lastLabel ? firstLabel : firstLabel + ' — ' + lastLabel
}

function flattenDays(summary: TimelineSummary): PulseDay[] {
  const days: PulseDay[] = []
  for (const year of summary.years) {
    for (const month of year.months) {
      for (const day of month.days) {
        days.push({
          key: day.key,
          photoCount: day.photo_count,
          covers: day.covers,
          locations: day.locations ?? [],
        })
      }
    }
  }
  days.sort((left, right) => left.key.localeCompare(right.key))
  return days
}

function aggregatePlaces(days: PulseDay[]): PlaceTotal[] {
  const totals = new Map<number, PlaceTotal>()
  for (const day of days) {
    for (const place of day.locations) {
      const existing = totals.get(place.place_id)
      if (existing) {
        existing.photoCount += place.photo_count
      } else {
        totals.set(place.place_id, {
          place_id: place.place_id,
          name: place.name,
          photoCount: place.photo_count,
        })
      }
    }
  }
  return Array.from(totals.values()).sort(
    (left, right) => right.photoCount - left.photoCount || nameCollator.compare(left.name, right.name),
  )
}

export function TimelinePage({ active }: { active: boolean }) {
  const [summary, setSummary] = useState<TimelineSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [openDay, setOpenDay] = useState<string | null>(null)
  const [zoom, setZoom] = useState(0)
  const [tab, setTab] = useState<TimelineTab>(() => readTimelineTabFromHash())

  useEffect(() => {
    if (!active) setOpenDay(null)
    else setTab(readTimelineTabFromHash())
  }, [active])

  useEffect(() => {
    const onHash = () => {
      if (window.location.hash.startsWith('#/timeline')) {
        setTab(readTimelineTabFromHash())
      }
    }
    window.addEventListener('hashchange', onHash)
    window.addEventListener('popstate', onHash)
    return () => {
      window.removeEventListener('hashchange', onHash)
      window.removeEventListener('popstate', onHash)
    }
  }, [])

  const selectTab = (next: TimelineTab) => {
    setTab(next)
    const target = next === 'river' ? '#/timeline' : `#/timeline?tab=${next}`
    if (window.location.hash !== target && window.location.hash.startsWith('#/timeline')) {
      window.history.replaceState(null, '', target)
    }
  }

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setSummary(await getTimelineSummary())
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const days = useMemo(() => (summary ? flattenDays(summary) : []), [summary])
  const places = useMemo(() => aggregatePlaces(days), [days])
  const topPlaces = places.slice(0, 6)
  const isEmpty = summary !== null && summary.years.length === 0 && summary.unknown.photo_count === 0

  const zoomIn = () => setZoom((value) => Math.min(MAX_PULSE_ZOOM, value + 1))
  const zoomOut = () => setZoom((value) => Math.max(0, value - 1))

  return (
    <main className="main-content timeline-page tl2-page" data-view="timeline">
      <div className="library-heading">
        <div>
          <p className="eyebrow">PhotoLibrary</p>
          <h1>时间线</h1>
          <p className="page-subtitle">
            {tab === 'river'
              ? '河面按真实日期流动，起伏是当天的拍摄量；引线旁是代表照片、地点和旅行章节。'
              : tab === 'calendar'
                ? '按月历网格浏览每一个拍摄日，封面缩略图与当日张数一目了然。'
                : '回看历史同月同日或相近时节的快门瞬间。'}
          </p>
        </div>
        <div className="heading-actions">
          <div className="segmented-switch" role="tablist" aria-label="时间线视图切换">
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'river'}
              className={tab === 'river' ? 'segmented-active' : ''}
              onClick={() => selectTab('river')}
            >
              时间长河
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'calendar'}
              className={tab === 'calendar' ? 'segmented-active' : ''}
              onClick={() => selectTab('calendar')}
            >
              月历视图
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'memories'}
              className={tab === 'memories' ? 'segmented-active' : ''}
              onClick={() => selectTab('memories')}
            >
              往年今日
            </button>
          </div>
          {summary && <p className="library-total">共 {summary.total.toLocaleString()} 张照片</p>}
        </div>
      </div>

      {loading && (
        <div className="tl2-loading" role="status" aria-live="polite">
          <span className="tl2-loading-pulse" aria-hidden="true" />
          正在加载时间线…
        </div>
      )}

      {!loading && error && (
        <div className="error-state" role="alert">
          <h2>无法加载时间线</h2>
          <p>{error}</p>
          <button type="button" onClick={() => void load()}>重试</button>
        </div>
      )}

      {!loading && !error && isEmpty && <p className="empty-state">还没有照片。</p>}

      {!loading && !error && summary && !isEmpty && (
        <>
          {tab === 'river' && (
            <section className="tl2-river-shell" aria-label="时间长河">
              <div className="tl2-river-meta">
                <div className="tl2-river-stats">
                  <span><strong>{summary.total.toLocaleString()}</strong>张照片</span>
                  <span><strong>{days.length.toLocaleString()}</strong>个拍摄日</span>
                  <span><strong>{places.length.toLocaleString()}</strong>个地点</span>
                  <span><strong>{spanLabel(days)}</strong>时间跨度</span>
                </div>
                <div className="tl2-river-places">
                  <span>地点足迹</span>
                  {topPlaces.map((place) => (
                    <span key={place.place_id} className="tl2-river-place" title={place.name + ' · ' + place.photoCount.toLocaleString() + ' 张'}>
                      <i style={{ backgroundColor: placeColor(place.place_id) }} aria-hidden="true" />
                      {place.name}
                      <b>{place.photoCount}</b>
                    </span>
                  ))}
                  {topPlaces.length === 0 && <span>给照片指定地点后会显示在这里</span>}
                </div>
                <div className="tl2-river-controls" aria-label="时间线缩放">
                  <button type="button" onClick={zoomOut} disabled={zoom === 0} aria-label="缩小时间线">−</button>
                  <span className="tl2-river-zoom-label">{pulseZoomLabel(zoom)}</span>
                  <button type="button" onClick={zoomIn} disabled={zoom >= MAX_PULSE_ZOOM} aria-label="放大时间线">＋</button>
                  <button type="button" onClick={() => setZoom(0)} disabled={zoom === 0}>全部</button>
                  <label className="tl2-river-ratio">横向比例
                    <input type="range" min={0} max={MAX_PULSE_ZOOM} step={1} value={zoom} onChange={(event) => setZoom(Number(event.target.value))} aria-label="横向比例" />
                  </label>
                </div>
              </div>

              <TimelineRiver
                days={days}
                zoom={zoom}
                onOpenDay={setOpenDay}
                onZoomDelta={(delta) => setZoom((value) => Math.max(0, Math.min(MAX_PULSE_ZOOM, value + delta)))}
              />
            </section>
          )}

          {tab === 'calendar' && (
            <CalendarMonthView summary={summary} onOpenDay={setOpenDay} />
          )}

          {tab === 'memories' && (
            <MemoriesRetrospectView onOpenDay={setOpenDay} />
          )}

          {summary.unknown.photo_count > 0 && tab !== 'memories' && (
            <section className="tl2-unknown" data-timeline-unknown="true" aria-labelledby="tl2-unknown-title">
              <div className="tl2-unknown-copy">
                <h2 id="tl2-unknown-title">日期未知</h2>
                <p>这些照片没有 EXIF 拍摄时间；不会根据文件名或文件夹猜测日期。</p>
                <span className="tl2-unknown-count">{summary.unknown.photo_count.toLocaleString()} 张照片</span>
              </div>
              <PhotoStack covers={summary.unknown.covers} size="md" label="日期未知照片预览" />
            </section>
          )}
        </>
      )}

      {openDay !== null && <DayPhotosDialog dayKey={openDay} onClose={() => setOpenDay(null)} />}
    </main>
  )
}
