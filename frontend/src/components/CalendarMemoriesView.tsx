import { useEffect, useMemo, useState } from 'react'
import { resolveApiUrl } from '../api/client'
import { getTimelineMemories } from '../api/timeline'
import { PhotoStack } from './PhotoStack'
import type {
  TimelineCover,
  TimelineDay,
  TimelineMemoriesResponse,
  TimelineSummary,
} from '../types/timeline'

const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const MONTH_DAYS = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]

function safeThumb(cover: TimelineCover | undefined): string | null {
  if (!cover?.thumbnail_url) return null
  try {
    return resolveApiUrl(cover.thumbnail_url)
  } catch {
    return null
  }
}

function daysInMonth(year: number, month: number): number {
  return new Date(year, month, 0).getDate()
}

function mondayFirstWeekday(year: number, month: number, day: number): number {
  const jsDay = new Date(year, month - 1, day).getDay()
  return jsDay === 0 ? 6 : jsDay - 1
}

export function CalendarMonthView({
  summary,
  onOpenDay,
}: {
  summary: TimelineSummary
  onOpenDay: (dayKey: string) => void
}) {
  const activeMonths = useMemo(() => {
    const list: { key: string; year: number; month: number; count: number; days: Map<number, TimelineDay> }[] = []
    for (const yearEntry of summary.years) {
      const yearNum = Number(yearEntry.key)
      for (const monthEntry of yearEntry.months) {
        const monthNum = Number(monthEntry.key.slice(5, 7))
        const dayMap = new Map<number, TimelineDay>()
        for (const dayEntry of monthEntry.days) {
          dayMap.set(Number(dayEntry.key.slice(8, 10)), dayEntry)
        }
        list.push({
          key: monthEntry.key,
          year: yearNum,
          month: monthNum,
          count: monthEntry.photo_count,
          days: dayMap,
        })
      }
    }
    list.sort((left, right) => right.key.localeCompare(left.key))
    return list
  }, [summary])

  const years = useMemo(() => {
    return summary.years.map((item) => ({ year: Number(item.key), count: item.photo_count }))
  }, [summary])

  const latest = activeMonths[0]
  const [selectedYear, setSelectedYear] = useState<number>(() => latest?.year ?? new Date().getFullYear())
  const [selectedMonth, setSelectedMonth] = useState<number>(() => latest?.month ?? new Date().getMonth() + 1)

  useEffect(() => {
    if (!latest) return
    const existsInSummary = summary.years.some((item) => Number(item.key) === selectedYear)
    if (!existsInSummary) {
      setSelectedYear(latest.year)
      setSelectedMonth(latest.month)
    }
  }, [latest, selectedYear, summary.years])

  const selectedKey = `${selectedYear}-${String(selectedMonth).padStart(2, '0')}`
  const activeMonthMap = useMemo(() => {
    const map = new Map<string, (typeof activeMonths)[number]>()
    for (const item of activeMonths) map.set(item.key, item)
    return map
  }, [activeMonths])

  const currentMonthData = activeMonthMap.get(selectedKey)
  const totalCellsCount = daysInMonth(selectedYear, selectedMonth)
  const leadingBlanks = mondayFirstWeekday(selectedYear, selectedMonth, 1)

  const monthPlaces = useMemo(() => {
    if (!currentMonthData) return []
    const counts = new Map<string, number>()
    for (const day of currentMonthData.days.values()) {
      for (const loc of day.locations ?? []) {
        counts.set(loc.name, (counts.get(loc.name) ?? 0) + loc.photo_count)
      }
    }
    return Array.from(counts.entries())
      .sort((left, right) => right[1] - left[1])
      .slice(0, 6)
  }, [currentMonthData])

  const currentActiveIndex = activeMonths.findIndex((item) => item.key === selectedKey)
  const goPrevActiveMonth = () => {
    if (activeMonths.length === 0) return
    if (currentActiveIndex >= 0 && currentActiveIndex + 1 < activeMonths.length) {
      const target = activeMonths[currentActiveIndex + 1]
      setSelectedYear(target.year)
      setSelectedMonth(target.month)
      return
    }
    const older = activeMonths.find((item) => item.key < selectedKey)
    if (older) {
      setSelectedYear(older.year)
      setSelectedMonth(older.month)
    }
  }
  const goNextActiveMonth = () => {
    if (activeMonths.length === 0) return
    if (currentActiveIndex > 0) {
      const target = activeMonths[currentActiveIndex - 1]
      setSelectedYear(target.year)
      setSelectedMonth(target.month)
      return
    }
    const newer = [...activeMonths].reverse().find((item) => item.key > selectedKey)
    if (newer) {
      setSelectedYear(newer.year)
      setSelectedMonth(newer.month)
    }
  }

  return (
    <section className="cal-view-card" aria-label="拍摄月历">
      <div className="cal-toolbar">
        <div className="cal-years" role="group" aria-label="选择年份">
          {years.map((entry) => (
            <button
              key={entry.year}
              type="button"
              className={`time-chip${selectedYear === entry.year ? ' time-chip-active' : ''}`}
              onClick={() => {
                setSelectedYear(entry.year)
                const firstInYear = activeMonths.find((m) => m.year === entry.year)
                if (firstInYear) setSelectedMonth(firstInYear.month)
              }}
            >
              {entry.year} 年 <span className="time-chip-count">{entry.count}</span>
            </button>
          ))}
        </div>
        <div className="cal-jump-actions">
          <button
            type="button"
            className="button-secondary cal-jump-btn"
            onClick={goPrevActiveMonth}
            disabled={activeMonths.every((item) => item.key >= selectedKey)}
          >
            ← 上一拍摄月
          </button>
          <button
            type="button"
            className="button-secondary cal-jump-btn"
            onClick={goNextActiveMonth}
            disabled={activeMonths.every((item) => item.key <= selectedKey)}
          >
            下一拍摄月 →
          </button>
        </div>
      </div>

      <div className="cal-months" role="group" aria-label="选择月份">
        {Array.from({ length: 12 }, (_, idx) => idx + 1).map((m) => {
          const key = `${selectedYear}-${String(m).padStart(2, '0')}`
          const info = activeMonthMap.get(key)
          return (
            <button
              key={m}
              type="button"
              className={`cal-month-pill${selectedMonth === m ? ' cal-month-pill-active' : ''}${info ? ' cal-month-pill-has' : ''}`}
              onClick={() => setSelectedMonth(m)}
            >
              <span>{m} 月</span>
              <small>{info ? `${info.count} 张` : '—'}</small>
            </button>
          )
        })}
      </div>

      <div className="cal-summary-bar">
        <div>
          <strong>{selectedYear} 年 {selectedMonth} 月</strong>
          <span>
            {currentMonthData
              ? `共 ${currentMonthData.count.toLocaleString()} 张照片 · ${currentMonthData.days.size} 个拍摄日`
              : '本月暂无拍摄记录，可点击上方高亮月份或「上一拍摄月」跳转'}
          </span>
        </div>
        {monthPlaces.length > 0 && (
          <div className="cal-summary-places">
            {monthPlaces.map(([placeName, count]) => (
              <span key={placeName} className="tl2-place-chip">
                <span className="tl2-place-name">{placeName}</span>
                <span className="tl2-place-count">{count}</span>
              </span>
            ))}
          </div>
        )}
      </div>

      <div className="cal-grid" role="grid" aria-label={`${selectedYear}年${selectedMonth}月日历`}>
        {WEEKDAYS.map((weekday) => (
          <div key={weekday} className="cal-weekday" role="columnheader">
            {weekday}
          </div>
        ))}
        {Array.from({ length: leadingBlanks }).map((_, index) => (
          <div key={`blank-${index}`} className="cal-cell cal-cell-blank" aria-hidden="true" />
        ))}
        {Array.from({ length: totalCellsCount }, (_, index) => index + 1).map((dayNum) => {
          const dayInfo = currentMonthData?.days.get(dayNum)
          const dayKey = `${selectedKey}-${String(dayNum).padStart(2, '0')}`
          const coverUrl = safeThumb(dayInfo?.covers[0])
          const topPlace = dayInfo?.locations?.[0]?.name
          if (!dayInfo) {
            return (
              <div key={dayKey} className="cal-cell cal-cell-empty" role="gridcell">
                <span className="cal-day-number">{dayNum}</span>
              </div>
            )
          }
          return (
            <button
              key={dayKey}
              type="button"
              role="gridcell"
              className="cal-cell cal-cell-active"
              onClick={() => onOpenDay(dayKey)}
              title={`${dayKey} · ${dayInfo.photo_count} 张照片${topPlace ? ` · ${topPlace}` : ''}`}
            >
              {coverUrl && <img className="cal-cell-bg" src={coverUrl} alt="" loading="lazy" />}
              <span className="cal-cell-scrim" aria-hidden="true" />
              <span className="cal-day-number">{dayNum}</span>
              <span className="cal-cell-meta">
                <strong>{dayInfo.photo_count} 张</strong>
                {topPlace && <small>{topPlace}</small>}
              </span>
            </button>
          )
        })}
      </div>
    </section>
  )
}

export function MemoriesRetrospectView({
  onOpenDay,
}: {
  onOpenDay: (dayKey: string) => void
}) {
  const today = useMemo(() => new Date(), [])
  const [month, setMonth] = useState<number>(today.getMonth() + 1)
  const [day, setDay] = useState<number>(today.getDate())
  const [data, setData] = useState<TimelineMemoriesResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const maxDay = MONTH_DAYS[month - 1] ?? 31
  const clampedDay = Math.min(day, maxDay)

  useEffect(() => {
    if (day > maxDay) setDay(maxDay)
  }, [day, maxDay])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    getTimelineMemories({ month, day: clampedDay, windowDays: 20 })
      .then((res) => {
        if (!cancelled) setData(res)
      })
      .catch((caught: unknown) => {
        if (!cancelled) setError(caught instanceof Error ? caught.message : '无法加载往年今日回忆')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [month, clampedDay])

  const isToday = month === today.getMonth() + 1 && clampedDay === today.getDate()

  return (
    <section className="memories-panel" aria-label="往年今日与岁月回眸">
      <div className="memories-head">
        <div>
          <span className="eyebrow">MEMORIES · 往年今日</span>
          <h2>{month} 月 {clampedDay} 日的时光回眸</h2>
          <p className="page-subtitle">
            查看历史同月同日的拍摄足迹；若当日未曾按下快门，自动为您呈现相近时节或高光拍摄日。
          </p>
        </div>
        <div className="memories-date-picker">
          <label>
            <span>月份</span>
            <select value={month} onChange={(event) => setMonth(Number(event.target.value))}>
              {Array.from({ length: 12 }, (_, idx) => idx + 1).map((m) => (
                <option key={m} value={m}>{m} 月</option>
              ))}
            </select>
          </label>
          <label>
            <span>日期</span>
            <select value={clampedDay} onChange={(event) => setDay(Number(event.target.value))}>
              {Array.from({ length: maxDay }, (_, idx) => idx + 1).map((d) => (
                <option key={d} value={d}>{d} 日</option>
              ))}
            </select>
          </label>
          {!isToday && (
            <button
              type="button"
              className="button-secondary"
              onClick={() => {
                setMonth(today.getMonth() + 1)
                setDay(today.getDate())
              }}
            >
              回到今天
            </button>
          )}
        </div>
      </div>

      {loading && <p className="loading-state">正在翻阅往年回忆…</p>}
      {!loading && error && <p className="inline-error" role="alert">{error}</p>}

      {!loading && !error && data && (
        <>
          {data.mode === 'exact' && (
            <div className="memories-grid">
              {data.exact_groups.map((group) => (
                <article key={group.date} className="memory-card memory-card-exact">
                  <div className="memory-card-top">
                    <div>
                      <span className="memory-badge">
                        {group.years_ago === 0 ? '今年今日' : `${group.years_ago} 年前的今天`}
                      </span>
                      <h3>{group.year} 年 {month} 月 {clampedDay} 日</h3>
                      <p className="memory-places">
                        {group.locations.length > 0
                          ? group.locations.map((loc) => loc.name).join(' · ')
                          : `${group.photo_count} 张珍贵影像`}
                      </p>
                    </div>
                    <PhotoStack covers={group.covers} size="sm" />
                  </div>
                  <div className="memory-thumbs">
                    {group.covers.map((cover) => {
                      const url = safeThumb(cover)
                      return url ? (
                        <button
                          key={cover.logical_photo_id}
                          type="button"
                          className="memory-thumb-btn"
                          onClick={() => onOpenDay(group.date)}
                        >
                          <img src={url} alt="" loading="lazy" />
                        </button>
                      ) : null
                    })}
                  </div>
                  <div className="memory-card-foot">
                    <span>共 {group.photo_count.toLocaleString()} 张照片</span>
                    <button type="button" className="button-primary" onClick={() => onOpenDay(group.date)}>
                      查看当天照片 →
                    </button>
                  </div>
                </article>
              ))}
            </div>
          )}

          {(data.mode === 'seasonal' || data.mode === 'highlights') && (
            <>
              <div className="memories-fallback-banner">
                <strong>
                  {data.mode === 'seasonal'
                    ? `历史上的 ${month} 月 ${clampedDay} 日暂无直接拍摄记录 · 以下为相近时节（±20 天内）的回忆`
                    : `历史上的 ${month} 月 ${clampedDay} 日及相近时节暂无记录 · 以下为图库中的高光拍摄日回眸`}
                </strong>
              </div>
              <div className="memories-grid">
                {data.nearby_days.map((item) => (
                  <article key={item.date} className="memory-card">
                    <div className="memory-card-top">
                      <div>
                        <span className="memory-badge memory-badge-soft">
                          {data.mode === 'seasonal' ? `时节相距 ${item.day_offset} 天` : `${item.year} 年度高光`}
                        </span>
                        <h3>{item.date}</h3>
                        <p className="memory-places">
                          {item.locations.length > 0
                            ? item.locations.map((loc) => loc.name).join(' · ')
                            : '未标注具体地点'}
                        </p>
                      </div>
                      <PhotoStack covers={item.covers} size="sm" />
                    </div>
                    <div className="memory-thumbs">
                      {item.covers.map((cover) => {
                        const url = safeThumb(cover)
                        return url ? (
                          <button
                            key={cover.logical_photo_id}
                            type="button"
                            className="memory-thumb-btn"
                            onClick={() => onOpenDay(item.date)}
                          >
                            <img src={url} alt="" loading="lazy" />
                          </button>
                        ) : null
                      })}
                    </div>
                    <div className="memory-card-foot">
                      <span>{item.photo_count.toLocaleString()} 张照片</span>
                      <button type="button" className="button-secondary" onClick={() => onOpenDay(item.date)}>
                        打开当天 →
                      </button>
                    </div>
                  </article>
                ))}
              </div>
            </>
          )}

          {data.mode === 'empty' && <p className="empty-state">图库中还没有带拍摄时间的照片。</p>}
        </>
      )}
    </section>
  )
}

export function CompactMemoriesStrip({
  onOpenDay,
}: {
  onOpenDay: (dayKey: string) => void
}) {
  const [data, setData] = useState<TimelineMemoriesResponse | null>(null)
  const [dismissed, setDismissed] = useState<boolean>(() => {
    try {
      return window.sessionStorage.getItem('photolibrary.memoriesStripDismissed') === '1'
    } catch {
      return false
    }
  })

  useEffect(() => {
    if (dismissed) return
    getTimelineMemories({ windowDays: 18 })
      .then(setData)
      .catch(() => {})
  }, [dismissed])

  if (dismissed || !data || data.mode === 'empty') return null
  const primary =
    data.mode === 'exact' && data.exact_groups[0]
      ? {
          badge: data.exact_groups[0].years_ago === 0 ? '今年今日' : `${data.exact_groups[0].years_ago} 年前的今天`,
          date: data.exact_groups[0].date,
          count: data.exact_groups[0].photo_count,
          covers: data.exact_groups[0].covers,
          places: data.exact_groups[0].locations.map((l) => l.name).join(' · '),
        }
      : data.nearby_days[0]
        ? {
            badge: data.mode === 'seasonal' ? '相近时节回眸' : '岁月高光回眸',
            date: data.nearby_days[0].date,
            count: data.nearby_days[0].photo_count,
            covers: data.nearby_days[0].covers,
            places: data.nearby_days[0].locations.map((l) => l.name).join(' · '),
          }
        : null

  if (!primary) return null

  return (
    <section className="memories-strip" aria-label="往年今日快捷回眸">
      <PhotoStack covers={primary.covers} size="sm" />
      <div className="memories-strip-copy">
        <div className="memories-strip-title">
          <span className="memory-badge">{primary.badge}</span>
          <strong>{primary.date}</strong>
          <span>· {primary.count} 张照片{primary.places ? ` · ${primary.places}` : ''}</span>
        </div>
        <p>重温旧日快门瞬间，或前往时间线按月历与往年今日浏览全部足迹。</p>
      </div>
      <div className="memories-strip-actions">
        <button type="button" className="button-secondary" onClick={() => onOpenDay(primary.date)}>
          查看当天
        </button>
        <a className="button-secondary memories-strip-link" href="#/timeline?tab=memories">
          更多回忆 →
        </a>
        <button
          type="button"
          className="memories-strip-close"
          aria-label="暂时收起回忆提示"
          title="本次会话收起"
          onClick={() => {
            setDismissed(true)
            try {
              window.sessionStorage.setItem('photolibrary.memoriesStripDismissed', '1')
            } catch {
              // ignore
            }
          }}
        >
          ×
        </button>
      </div>
    </section>
  )
}
