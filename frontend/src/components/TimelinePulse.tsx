import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { ChangeEvent, PointerEvent as ReactPointerEvent } from 'react'
import type { TimelineCover, TimelineDayLocation } from '../types/timeline'

export interface PulseDay {
  key: string
  photoCount: number
  covers: TimelineCover[]
  locations: TimelineDayLocation[]
}

/**
 * Zoom presets: the chart keeps the whole chronological series and grows in
 * width as the zoom level increases, so the surrounding scroll container is
 * what actually moves the "viewport" over a 1000+ day library.
 */
export const PULSE_ZOOM_LEVELS = [
  { label: '全览', pxPerDay: 0 },
  { label: '年视野', pxPerDay: 5 },
  { label: '月视野', pxPerDay: 13 },
  { label: '日视野', pxPerDay: 30 },
] as const

export const MAX_PULSE_ZOOM = PULSE_ZOOM_LEVELS.length - 1

export function pulseZoomLabel(zoom: number): string {
  const index = Math.max(0, Math.min(MAX_PULSE_ZOOM, Math.round(zoom)))
  return PULSE_ZOOM_LEVELS[index].label
}

export interface PulseVisibleRange {
  start: number
  end: number
}

interface TimelinePulseProps {
  days: PulseDay[]
  zoom: number
  onOpenDay: (dayKey: string) => void
  onVisibleRangeChange?: (range: PulseVisibleRange) => void
}

const CHART_HEIGHT = 236
const SIDE_PAD = 22
const TOP_PAD = 18
const AXIS_Y = 184
const MONTH_LABEL_Y = 204
const YEAR_LABEL_Y = 224
const MIN_PLOT_WIDTH = 260
const MAX_CHART_WIDTH = 32000

function clamp(value: number, minimum: number, maximum: number): number {
  return Math.max(minimum, Math.min(maximum, value))
}

function dayParts(key: string): { year: string; month: number; day: number } {
  const parts = key.split('-')
  return {
    year: parts[0] ?? '',
    month: Number(parts[1] ?? '1'),
    day: Number(parts[2] ?? '1'),
  }
}

function formatDayLabel(key: string): string {
  const parts = dayParts(key)
  return parts.year + ' 年 ' + parts.month + ' 月 ' + parts.day + ' 日'
}

function formatMonthLabel(key: string): string {
  return Number(key.slice(5, 7)) + ' 月'
}

function formatRangeLabel(
  startDay: PulseDay | undefined,
  endDay: PulseDay | undefined,
): string {
  if (!startDay || !endDay) return '暂无视野'
  if (startDay.key === endDay.key) return formatDayLabel(startDay.key)
  const first = dayParts(startDay.key)
  const last = dayParts(endDay.key)
  return (
    first.year +
    '.' +
    String(first.month).padStart(2, '0') +
    ' — ' +
    last.year +
    '.' +
    String(last.month).padStart(2, '0')
  )
}

interface PulsePoint {
  index: number
  x: number
  y: number
  ratio: number
  day: PulseDay
}

export function TimelinePulse({
  days,
  zoom,
  onOpenDay,
  onVisibleRangeChange,
}: TimelinePulseProps) {
  const scrollRef = useRef<HTMLDivElement | null>(null)
  const pressRef = useRef<{ x: number; y: number } | null>(null)
  const lastRangeRef = useRef<PulseVisibleRange | null>(null)
  const previousGeometryRef = useRef<{ width: number; slot: number }>({ width: 0, slot: 0 })

  const [containerWidth, setContainerWidth] = useState(0)
  const [scrollLeft, setScrollLeft] = useState(0)
  const [hoverIndex, setHoverIndex] = useState<number | null>(null)

  // Track the scroll container width so the fitted view fills the card exactly.
  useEffect(() => {
    const node = scrollRef.current
    if (!node) return
    const measure = () => setContainerWidth(node.clientWidth)
    measure()
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', measure)
      return () => window.removeEventListener('resize', measure)
    }
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    return () => observer.disconnect()
  }, [])

  const chartWidth = useMemo(() => {
    const fitted = Math.max(containerWidth, MIN_PLOT_WIDTH)
    if (days.length === 0) return fitted
    const level = Math.max(0, Math.min(MAX_PULSE_ZOOM, Math.round(zoom)))
    const pxPerDay = PULSE_ZOOM_LEVELS[level].pxPerDay
    if (pxPerDay <= 0) return fitted
    // Always widen a little when zooming in, even for a sparse 60-day series;
    // dense libraries are dominated by the per-day width instead.
    const minimumZoomWidth = fitted * (1 + level * 0.45)
    return Math.min(
      MAX_CHART_WIDTH,
      Math.max(
        minimumZoomWidth,
        SIDE_PAD * 2 + days.length * pxPerDay,
      ),
    )
  }, [containerWidth, days.length, zoom])

  const plotWidth = Math.max(chartWidth - SIDE_PAD * 2, days.length)
  const slot = days.length > 0 ? plotWidth / days.length : plotWidth
  const maxCount = useMemo(
    () => days.reduce((maximum, day) => Math.max(maximum, day.photoCount), 1),
    [days],
  )

  const points = useMemo<PulsePoint[]>(() => {
    const usableHeight = AXIS_Y - TOP_PAD
    return days.map((day, index) => {
      const ratio = Math.sqrt(day.photoCount / maxCount)
      const barHeight = Math.max(day.photoCount > 0 ? 4 : 0, ratio * usableHeight)
      return {
        index,
        x: SIDE_PAD + slot * (index + 0.5),
        y: AXIS_Y - barHeight,
        ratio,
        day,
      }
    })
  }, [days, maxCount, slot])

  const linePath = useMemo(() => {
    if (points.length === 0) return ''
    if (points.length === 1) {
      const point = points[0]
      const half = Math.max(6, slot / 2)
      return (
        'M ' +
        (point.x - half) +
        ' ' +
        AXIS_Y +
        ' L ' +
        point.x +
        ' ' +
        point.y +
        ' L ' +
        (point.x + half) +
        ' ' +
        AXIS_Y
      )
    }
    return points
      .map((point, index) => {
        const command = index === 0 ? 'M' : 'L'
        return command + ' ' + point.x.toFixed(2) + ' ' + point.y.toFixed(2)
      })
      .join(' ')
  }, [points, slot])

  const areaPath = useMemo(() => {
    if (points.length === 0) return ''
    if (points.length === 1) {
      return linePath + ' Z'
    }
    const first = points[0]
    const last = points[points.length - 1]
    const line = points
      .map((point) => 'L ' + point.x.toFixed(2) + ' ' + point.y.toFixed(2))
      .join(' ')
    return (
      'M ' +
      first.x.toFixed(2) +
      ' ' +
      AXIS_Y +
      ' ' +
      line +
      ' L ' +
      last.x.toFixed(2) +
      ' ' +
      AXIS_Y +
      ' Z'
    )
  }, [linePath, points])

  const yearTicks = useMemo(
    () =>
      points.filter(
        (point, index) =>
          index === 0 ||
          point.day.key.slice(0, 4) !== points[index - 1].day.key.slice(0, 4),
      ),
    [points],
  )

  const monthTicks = useMemo(
    () =>
      points.filter(
        (point, index) =>
          index === 0 ||
          point.day.key.slice(0, 7) !== points[index - 1].day.key.slice(0, 7),
      ),
    [points],
  )

  // Skip labels that would collide on a sparse axis (e.g. one photo every
  // few weeks at the full overview): keep a minimum pixel gap between ticks.
  const renderedMonthTicks = useMemo(() => {
    const ticks: PulsePoint[] = []
    let previousX = Number.NEGATIVE_INFINITY
    for (const tick of monthTicks) {
      if (tick.x - previousX >= 56) {
        ticks.push(tick)
        previousX = tick.x
      }
    }
    return ticks
  }, [monthTicks])

  const renderedYearTicks = useMemo(() => {
    const ticks: PulsePoint[] = []
    let previousX = Number.NEGATIVE_INFINITY
    for (const tick of yearTicks) {
      if (tick.x - previousX >= 42) {
        ticks.push(tick)
        previousX = tick.x
      }
    }
    return ticks
  }, [yearTicks])

  const showMonthLabels = slot >= 9 || days.length <= 24
  const showDots = slot >= 3.5 || days.length <= 320

  const maxScroll = Math.max(0, chartWidth - containerWidth)

  // Keep the same calendar center when the zoom level changes the chart width.
  useLayoutEffect(() => {
    const node = scrollRef.current
    const previous = previousGeometryRef.current
    if (node && days.length > 0 && previous.width > 0 && previous.width !== chartWidth && node.clientWidth > 0) {
      const centerX = node.scrollLeft + node.clientWidth / 2
      const centerIndex = clamp(
        (centerX - SIDE_PAD) / previous.slot - 0.5,
        0,
        days.length - 1,
      )
      const target = SIDE_PAD + slot * (centerIndex + 0.5) - node.clientWidth / 2
      node.scrollLeft = clamp(target, 0, Math.max(0, chartWidth - node.clientWidth))
      setScrollLeft(node.scrollLeft)
    }
    previousGeometryRef.current = { width: chartWidth, slot }
  }, [chartWidth, days.length, slot])

  // Clamp the scroll offset whenever the chart shrinks back (zoom out/reset).
  useEffect(() => {
    const node = scrollRef.current
    if (!node) return
    if (node.scrollLeft > maxScroll) {
      node.scrollLeft = maxScroll
    }
    if (Math.abs(node.scrollLeft - scrollLeft) > 0.5) {
      setScrollLeft(node.scrollLeft)
    }
  }, [maxScroll, scrollLeft])

  const visibleStart =
    days.length === 0
      ? 0
      : clamp(Math.floor((scrollLeft - SIDE_PAD) / slot), 0, days.length - 1)
  const visibleEnd =
    days.length === 0
      ? 0
      : clamp(
          Math.ceil(
            (scrollLeft + Math.max(containerWidth, 1) - SIDE_PAD) / slot,
          ) - 1,
          visibleStart,
          days.length - 1,
        )

  useEffect(() => {
    if (!onVisibleRangeChange || days.length === 0 || containerWidth === 0) return
    const previous = lastRangeRef.current
    if (
      previous &&
      previous.start === visibleStart &&
      previous.end === visibleEnd
    ) {
      return
    }
    lastRangeRef.current = { start: visibleStart, end: visibleEnd }
    onVisibleRangeChange({ start: visibleStart, end: visibleEnd })
  }, [containerWidth, days.length, onVisibleRangeChange, visibleEnd, visibleStart])

  const handleScroll = () => {
    const node = scrollRef.current
    if (node) setScrollLeft(node.scrollLeft)
  }

  const handleSliderChange = (event: ChangeEvent<HTMLInputElement>) => {
    const node = scrollRef.current
    if (!node) return
    const next = Number(event.target.value)
    node.scrollLeft = next
    setScrollLeft(next)
  }

  const indexFromPointer = (event: ReactPointerEvent<SVGSVGElement>): number => {
    const rect = event.currentTarget.getBoundingClientRect()
    const scale = chartWidth / Math.max(1, rect.width)
    const localX = (event.clientX - rect.left) * scale
    return clamp(
      Math.floor((localX - SIDE_PAD) / slot),
      0,
      Math.max(0, days.length - 1),
    )
  }

  const handlePointerMove = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (days.length === 0) return
    setHoverIndex(indexFromPointer(event))
  }

  const handlePointerDown = (event: ReactPointerEvent<SVGSVGElement>) => {
    pressRef.current = { x: event.clientX, y: event.clientY }
  }

  const handlePointerUp = (event: ReactPointerEvent<SVGSVGElement>) => {
    const press = pressRef.current
    pressRef.current = null
    if (!press || days.length === 0) return
    if (Math.hypot(event.clientX - press.x, event.clientY - press.y) > 8) return
    const index = indexFromPointer(event)
    const day = days[index]
    if (day) onOpenDay(day.key)
  }

  const activePoint = hoverIndex !== null ? points[hoverIndex] : null
  const tooltipLeft = activePoint
    ? clamp(activePoint.x - 100, 8, Math.max(8, chartWidth - 208))
    : 0

  if (days.length === 0) {
    return <p className="tl2-pulse-empty">还没有带日期的照片。</p>
  }

  return (
    <div className="tl2-pulse">
      <div
        className="tl2-pulse-scroll"
        ref={scrollRef}
        onScroll={handleScroll}
        data-zoom={zoom}
      >
        <div className="tl2-pulse-canvas" style={{ width: chartWidth + 'px' }}>
          <svg
            className="tl2-pulse-svg"
            width={chartWidth}
            height={CHART_HEIGHT}
            viewBox={'0 0 ' + chartWidth + ' ' + CHART_HEIGHT}
            role="img"
            aria-label={
              '每日照片数量脉冲图，共 ' +
              days.length +
              ' 个拍摄日，单日最多 ' +
              maxCount +
              ' 张照片'
            }
            onPointerMove={handlePointerMove}
            onPointerLeave={() => setHoverIndex(null)}
            onPointerDown={handlePointerDown}
            onPointerUp={handlePointerUp}
          >
            <defs>
              <linearGradient id="tl2-pulse-gradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#3f7d5b" stopOpacity="0.34" />
                <stop offset="70%" stopColor="#7aa585" stopOpacity="0.1" />
                <stop offset="100%" stopColor="#7aa585" stopOpacity="0.02" />
              </linearGradient>
            </defs>

            {yearTicks.map((tick) => (
              <line
                key={'year-line-' + tick.day.key.slice(0, 4)}
                className="tl2-pulse-year-line"
                x1={tick.x}
                x2={tick.x}
                y1={TOP_PAD - 4}
                y2={AXIS_Y}
              />
            ))}

            <line
              className="tl2-pulse-baseline"
              x1={SIDE_PAD}
              x2={chartWidth - SIDE_PAD}
              y1={AXIS_Y}
              y2={AXIS_Y}
            />

            <path className="tl2-pulse-area" d={areaPath} fill="url(#tl2-pulse-gradient)" />
            <path className="tl2-pulse-line" d={linePath} />

            {showDots &&
              points.map((point) => (
                <circle
                  key={'dot-' + point.day.key}
                  className={
                    hoverIndex === point.index
                      ? 'tl2-pulse-dot tl2-pulse-dot-active'
                      : 'tl2-pulse-dot'
                  }
                  data-timeline-day={point.day.key}
                  cx={point.x}
                  cy={point.y}
                  r={2.2 + point.ratio * 1.8}
                />
              ))}

            {activePoint && (
              <line
                className="tl2-pulse-cursor"
                x1={activePoint.x}
                x2={activePoint.x}
                y1={TOP_PAD - 6}
                y2={AXIS_Y}
              />
            )}

            {showMonthLabels &&
              renderedMonthTicks.map((tick) => (
                <text
                  key={'month-' + tick.day.key.slice(0, 7)}
                  className="tl2-pulse-month-label"
                  x={tick.x}
                  y={MONTH_LABEL_Y}
                  textAnchor={
                    tick.x < 22 ? 'start' : tick.x > chartWidth - 22 ? 'end' : 'middle'
                  }
                >
                  {formatMonthLabel(tick.day.key)}
                </text>
              ))}

            {renderedYearTicks.map((tick) => (
              <text
                key={'year-label-' + tick.day.key.slice(0, 4)}
                className="tl2-pulse-year-label"
                x={tick.x}
                y={YEAR_LABEL_Y}
                textAnchor={
                  tick.x < 22 ? 'start' : tick.x > chartWidth - 22 ? 'end' : 'middle'
                }
              >
                {tick.day.key.slice(0, 4)}
              </text>
            ))}
          </svg>

          {activePoint && (
            <div className="tl2-pulse-tooltip" style={{ left: tooltipLeft + 'px' }}>
              <strong>{formatDayLabel(activePoint.day.key)}</strong>
              <span>{activePoint.day.photoCount.toLocaleString()} 张照片</span>
              {activePoint.day.locations.slice(0, 2).map((place) => (
                <span key={place.place_id} className="tl2-pulse-tooltip-place">
                  {place.name} · {place.photo_count.toLocaleString()} 张
                </span>
              ))}
              {activePoint.day.locations.length === 0 && (
                <span className="tl2-pulse-tooltip-place">暂无地点信息</span>
              )}
            </div>
          )}
        </div>
      </div>

      <div className="tl2-pulse-foot">
        <span className="tl2-pulse-range" aria-live="polite">
          视野：{formatRangeLabel(days[visibleStart], days[visibleEnd])}
        </span>
        {maxScroll > 0 ? (
          <label className="tl2-pulse-slider-label">
            <span>平移</span>
            <input
              className="tl2-pulse-slider"
              type="range"
              min={0}
              max={Math.round(maxScroll)}
              step={1}
              value={Math.round(scrollLeft)}
              onChange={handleSliderChange}
              aria-label="平移时间线视野"
            />
          </label>
        ) : (
          <span className="tl2-pulse-fit">已完整显示全部拍摄日</span>
        )}
      </div>
      <p className="tl2-pulse-hint">
        横轴按有照片的日子排列，纵轴为当天照片数（平方根比例）。悬停查看数量与地点，点击脉冲打开当天照片；放大后可用滑块或横向滚动平移视野。
      </p>
    </div>
  )
}
