import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import type { KeyboardEvent as ReactKeyboardEvent } from 'react'
import { PhotoStack } from './PhotoStack'
import { resolveApiUrl } from '../api/client'
import type { PulseDay } from './TimelinePulse'
import '../time-river.css'

interface TimelineRiverProps {
  days: PulseDay[]
  zoom: number
  onOpenDay: (dayKey: string) => void
  onZoomDelta?: (delta: number) => void
}

type Orientation = 'horizontal' | 'vertical'
type CardSide = 'above' | 'below' | 'left' | 'right'

interface ChapterOverride {
  name?: string
  mergedIntoPrevious?: boolean
}

type ChapterOverrides = Record<string, ChapterOverride>

interface RiverPoint {
  index: number
  ordinal: number
  x: number
  y: number
  amplitude: number
  ratio: number
  day: PulseDay
}

interface Milestone {
  day: PulseDay
  point: RiverPoint
  side: CardSide
  sideIndex: number
}

interface ChapterPlace {
  id: number
  name: string
  count: number
}

interface Chapter {
  startKey: string
  endKey: string
  startOrdinal: number
  endOrdinal: number
  days: PulseDay[]
  photoCount: number
  places: ChapterPlace[]
  autoStartKeys: string[]
  customName?: string
}

interface HorizontalLayout {
  mode: 'horizontal'
  width: number
  height: number
  margin: number
  level: number
  firstOrdinal: number
  lastOrdinal: number
  span: number
  cardWidth: number
  cardHeight: number
  xForOrdinal: (ordinal: number) => number
}

interface VerticalLayout {
  mode: 'vertical'
  width: number
  height: number
  level: number
  firstOrdinal: number
  lastOrdinal: number
  span: number
  top: number
  bottom: number
  axisX: number
  maxAmp: number
  narrow: boolean
  cardWidth: number
  cardHeight: number
  yForOrdinal: (ordinal: number) => number
}

type RiverLayout = HorizontalLayout | VerticalLayout

interface AxisTick {
  key: string
  label: string
  position: number
}

const HORIZONTAL_HEIGHT = 640
const H_CENTER = 250
const H_MAX_AMP = 100
const H_MIN_AMP = 14
const H_CARD_H = 98
const H_TOP_CARD_Y = 8
const H_BOTTOM_CARD_Y = 404
const H_CHAPTER_TRACK_Y = 552
const H_CHAPTER_LABEL_ROWS = [574, 598]

const V_MARGIN_TOP = 46
const V_MARGIN_BOTTOM = 58
const V_CARD_HEIGHT = 170
const V_CARD_HEIGHT_NARROW = 150
const V_MIN_AMP = 14

const MAX_MILESTONES = 10
const MAX_CHAPTERS = 6
const TRIP_GAP_DAYS = 7
const MAX_RIVER_SIZE = 40000

const ZOOM_PX_PER_DAY = [0, 1.8, 4.4, 9.5]
const VERTICAL_ZOOM_PX_PER_DAY = [0, 1.3, 3.2, 6.8]
const ZOOM_MIN_FACTOR = [1, 1.28, 1.7, 2.2]

const OVERRIDES_KEY = 'photolibrary.timeline.chapterOverrides.v1'
const ORIENTATION_KEY = 'photolibrary.timeline.orientation.v1'

function clamp(value: number, minimum: number, maximum: number): number {
  return Math.max(minimum, Math.min(maximum, value))
}

function keyOrdinal(key: string): number {
  const parts = key.split('-')
  return Math.floor(
    Date.UTC(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2])) / 86400000,
  )
}

function dayDate(key: string): string {
  return Number(key.slice(0, 4)) + '.' + key.slice(5, 7) + '.' + key.slice(8, 10)
}

function monthDate(key: string): string {
  return key.slice(0, 4) + '.' + key.slice(5, 7)
}

function dayLongDate(key: string): string {
  return (
    Number(key.slice(0, 4)) +
    ' 年 ' +
    Number(key.slice(5, 7)) +
    ' 月 ' +
    Number(key.slice(8, 10)) +
    ' 日'
  )
}

function loadChapterOverrides(): ChapterOverrides {
  try {
    const raw = window.localStorage.getItem(OVERRIDES_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {}
    const result: ChapterOverrides = {}
    for (const key of Object.keys(parsed)) {
      const value = parsed[key]
      if (!value || typeof value !== 'object') continue
      const entry: ChapterOverride = {}
      if (typeof value.name === 'string' && value.name.trim()) entry.name = value.name.trim()
      if (value.mergedIntoPrevious === true) entry.mergedIntoPrevious = true
      if (Object.keys(entry).length > 0) result[key] = entry
    }
    return result
  } catch {
    return {}
  }
}

function saveChapterOverrides(overrides: ChapterOverrides): void {
  try {
    if (Object.keys(overrides).length === 0) window.localStorage.removeItem(OVERRIDES_KEY)
    else window.localStorage.setItem(OVERRIDES_KEY, JSON.stringify(overrides))
  } catch {
    // storage can be unavailable in private mode; editing still works in memory
  }
}

function loadOrientation(): Orientation {
  try {
    return window.localStorage.getItem(ORIENTATION_KEY) === 'vertical'
      ? 'vertical'
      : 'horizontal'
  } catch {
    return 'horizontal'
  }
}

function saveOrientation(orientation: Orientation): void {
  try {
    window.localStorage.setItem(ORIENTATION_KEY, orientation)
  } catch {
    // ignore storage failures
  }
}

function smoothPath(points: { x: number; y: number }[]): string {
  if (points.length === 0) return ''
  if (points.length === 1) return 'M ' + points[0].x + ' ' + points[0].y
  let path = 'M ' + points[0].x.toFixed(2) + ' ' + points[0].y.toFixed(2)
  for (let index = 0; index < points.length - 1; index += 1) {
    const before = points[index - 1] ?? points[index]
    const start = points[index]
    const end = points[index + 1]
    const after = points[index + 2] ?? end
    const control1X = start.x + (end.x - before.x) / 7
    const control1Y = start.y + (end.y - before.y) / 7
    const control2X = end.x - (after.x - start.x) / 7
    const control2Y = end.y - (after.y - start.y) / 7
    path +=
      ' C ' +
      control1X.toFixed(2) +
      ' ' +
      control1Y.toFixed(2) +
      ' ' +
      control2X.toFixed(2) +
      ' ' +
      control2Y.toFixed(2) +
      ' ' +
      end.x.toFixed(2) +
      ' ' +
      end.y.toFixed(2)
  }
  return path
}

function ribbonArea(
  edgeA: { x: number; y: number }[],
  edgeB: { x: number; y: number }[],
): string {
  if (edgeA.length === 0 || edgeB.length === 0) return ''
  if (edgeA.length === 1) return ''
  const lastB = edgeB[edgeB.length - 1]
  const forward = smoothPath(edgeA)
  const reversed = smoothPath([...edgeB].reverse())
  return (
    forward +
    ' L ' + lastB.x.toFixed(2) + ' ' + lastB.y.toFixed(2) +
    ' ' + reversed.replace(/^M [-d.]+ [-d.]+/, '').trim() +
    ' L ' + edgeA[0].x.toFixed(2) + ' ' + edgeA[0].y.toFixed(2) + ' Z'
  )
}

function selectMilestones(
  points: RiverPoint[],
  layout: RiverLayout,
): Milestone[] {
  if (points.length === 0) return []
  const horizontal = layout.mode === 'horizontal'
  const minimumGap = horizontal
    ? layout.cardWidth * 0.72
    : layout.cardHeight * 0.55
  const maxMilestones = horizontal ? MAX_MILESTONES : 20
  const candidates = points
    .filter((point) => point.day.photoCount > 0 && point.day.covers.length > 0)
    .sort(
      (left, right) =>
        right.day.photoCount - left.day.photoCount ||
        left.ordinal - right.ordinal,
    )
  const accepted: RiverPoint[] = []
  const addIfFree = (candidate: RiverPoint) => {
    if (accepted.length >= maxMilestones) return false
    const overlaps = accepted.some((point) =>
      horizontal
        ? Math.abs(point.x - candidate.x) < minimumGap
        : Math.abs(point.y - candidate.y) < minimumGap,
    )
    if (overlaps) return false
    accepted.push(candidate)
    return true
  }
  // Seed one representative day per travel chapter. This guarantees every
  // chapter (including smaller ones such as 黄山) gets a photo card.
  const chapters = buildAutoChapters(points.map((point) => point.day))
  for (const chapter of chapters) {
    const keys = new Set(chapter.days.map((day) => day.key))
    let best: RiverPoint | null = null
    for (const candidate of candidates) {
      if (!keys.has(candidate.day.key)) continue
      if (!best || candidate.day.photoCount > best.day.photoCount) best = candidate
    }
    // Chapter cards are mandatory: every trip must have a card, even when
    // its date is close to the previous chapter. Consecutive cards alternate
    // above/below, so this does not stack them on top of each other.
    if (best && !accepted.some((point) => point.day.key === best!.day.key)) {
      accepted.push(best)
      if (accepted.length >= maxMilestones) break
    }
  }
  // Vertical view is the detailed view: every day with more than 20 photos
  // gets its own card (scroll to browse), not just one per chapter.
  if (!horizontal) {
    for (const candidate of candidates) {
      if (candidate.day.photoCount <= 20) continue
      addIfFree(candidate)
    }
  }
  // Seed one representative day per calendar quarter, so a place visited
  // several times does not collapse to only its first/busiest visit.
  const quarterBest = new Map<string, RiverPoint>()
  for (const candidate of candidates) {
    const month = Number(candidate.day.key.slice(5, 7))
    const quarter = candidate.day.key.slice(0, 4) + '-Q' + Math.ceil(month / 3)
    const current = quarterBest.get(quarter)
    if (!current || candidate.day.photoCount > current.day.photoCount) quarterBest.set(quarter, candidate)
  }
  const quarterSeeds = Array.from(quarterBest.values()).sort((a, b) => a.ordinal - b.ordinal)
  for (const seed of quarterSeeds) addIfFree(seed)
  for (const candidate of candidates) {
    if (accepted.length >= MAX_MILESTONES) break
    addIfFree(candidate)
  }
  accepted.sort((left, right) =>
    horizontal ? left.x - right.x : left.y - right.y,
  )
  let leftIndex = 0
  let rightIndex = 0
  return accepted.map((point, order) => {
    let side: CardSide
    if (horizontal) side = order % 2 === 0 ? 'above' : 'below'
    else if (layout.mode === 'vertical' && layout.narrow) side = 'right'
    else side = order % 2 === 0 ? 'left' : 'right'
    const sideIndex = side === 'left' ? leftIndex++ : rightIndex++
    return { day: point.day, point, side, sideIndex }
  })
}

function aggregateChapterPlaces(days: PulseDay[]): ChapterPlace[] {
  const totals = new Map<number, ChapterPlace>()
  for (const day of days) {
    for (const place of day.locations) {
      const existing = totals.get(place.place_id)
      if (existing) existing.count += place.photo_count
      else {
        totals.set(place.place_id, {
          id: place.place_id,
          name: place.name,
          count: place.photo_count,
        })
      }
    }
  }
  return Array.from(totals.values()).sort((left, right) => right.count - left.count)
}

function makeChapter(days: PulseDay[]): Chapter {
  return {
    startKey: days[0].key,
    endKey: days[days.length - 1].key,
    startOrdinal: keyOrdinal(days[0].key),
    endOrdinal: keyOrdinal(days[days.length - 1].key),
    days,
    photoCount: days.reduce((total, day) => total + day.photoCount, 0),
    places: aggregateChapterPlaces(days),
    autoStartKeys: [days[0].key],
  }
}

function mergeChapters(left: Chapter, right: Chapter): Chapter {
  const days = [...left.days, ...right.days]
  return {
    startKey: left.startKey,
    endKey: right.endKey,
    startOrdinal: left.startOrdinal,
    endOrdinal: right.endOrdinal,
    days,
    photoCount: left.photoCount + right.photoCount,
    places: aggregateChapterPlaces(days),
    autoStartKeys: [...left.autoStartKeys, ...right.autoStartKeys],
  }
}

function buildAutoChapters(days: PulseDay[]): Chapter[] {
  if (days.length === 0) return []
  const groups: PulseDay[][] = []
  let current: PulseDay[] = []
  let previousOrdinal: number | null = null
  for (const day of days) {
    const ordinal = keyOrdinal(day.key)
    if (previousOrdinal !== null && ordinal - previousOrdinal > TRIP_GAP_DAYS) {
      groups.push(current)
      current = []
    }
    current.push(day)
    previousOrdinal = ordinal
  }
  if (current.length > 0) groups.push(current)
  const chapters = groups
    .map(makeChapter)
    .filter((chapter) => chapter.photoCount >= 12 || chapter.days.length >= 2)
  while (chapters.length > MAX_CHAPTERS) {
    let mergeAt = 0
    let smallestGap = Number.POSITIVE_INFINITY
    for (let index = 0; index < chapters.length - 1; index += 1) {
      const gap = chapters[index + 1].startOrdinal - chapters[index].endOrdinal
      if (gap < smallestGap) {
        smallestGap = gap
        mergeAt = index
      }
    }
    chapters[mergeAt] = mergeChapters(chapters[mergeAt], chapters[mergeAt + 1])
    chapters.splice(mergeAt + 1, 1)
  }
  return chapters
}

function applyChapterOverrides(
  autoChapters: Chapter[],
  overrides: ChapterOverrides,
): Chapter[] {
  const merged: Chapter[] = []
  for (const chapter of autoChapters) {
    const override = overrides[chapter.startKey]
    if (override?.mergedIntoPrevious && merged.length > 0) {
      merged[merged.length - 1] = mergeChapters(merged[merged.length - 1], chapter)
    } else {
      merged.push(chapter)
    }
  }
  return merged.map((chapter) => ({
    ...chapter,
    customName: overrides[chapter.startKey]?.name,
  }))
}

function chapterLabel(chapter: Chapter): string {
  const custom = chapter.customName?.trim()
  if (custom) return custom + ' · ' + chapter.photoCount.toLocaleString() + ' 张'
  const place = chapter.places.length > 0 ? chapter.places[0].name : ''
  return (
    monthDate(chapter.startKey) +
    ' · ' +
    (place ? place + ' · ' : '') +
    chapter.photoCount.toLocaleString() +
    ' 张'
  )
}

function estimateLabelWidth(label: string): number {
  let width = 0
  for (const character of label) {
    width += character.charCodeAt(0) > 255 ? 12 : 6.6
  }
  return Math.min(300, width + 22)
}

function buildTicks(
  days: PulseDay[],
  firstOrdinal: number,
  lastOrdinal: number,
  positionFor: (ordinal: number) => number,
  spacingThreshold: number,
): { months: AxisTick[]; years: AxisTick[] } {
  const months: AxisTick[] = []
  const years: AxisTick[] = []
  if (days.length === 0) return { months, years }
  const startDate = new Date(firstOrdinal * 86400000)
  let year = startDate.getUTCFullYear()
  let month = startDate.getUTCMonth()
  for (let guard = 0; guard < 600; guard += 1) {
    const ordinal = Math.floor(Date.UTC(year, month, 1) / 86400000)
    if (ordinal > lastOrdinal) break
    months.push({
      key: 'month-' + year + '-' + String(month + 1).padStart(2, '0'),
      label: month + 1 + '月',
      position: positionFor(Math.max(ordinal, firstOrdinal)),
    })
    month += 1
    if (month > 11) {
      month = 0
      year += 1
    }
  }
  const monthSpacing =
    months.length > 1
      ? (months[months.length - 1].position - months[0].position) / (months.length - 1)
      : 0
  let step = 1
  while (monthSpacing * step < spacingThreshold && step < 24) {
    step *= step === 1 ? 3 : 2
  }
  const filteredMonths = months.filter((_, index) => index % step === 0)

  const startYear = startDate.getUTCFullYear()
  const lastYear = new Date(lastOrdinal * 86400000).getUTCFullYear()
  const firstNextJanuary = Math.floor(Date.UTC(startYear + 1, 0, 1) / 86400000)
  if (positionFor(firstNextJanuary) - positionFor(firstOrdinal) >= spacingThreshold + 12) {
    years.push({
      key: 'year-' + startYear,
      label: String(startYear),
      position: positionFor(firstOrdinal),
    })
  }
  for (let y = startYear + 1; y <= lastYear; y += 1) {
    years.push({
      key: 'year-' + y,
      label: String(y),
      position: positionFor(Math.max(Math.floor(Date.UTC(y, 0, 1) / 86400000), firstOrdinal)),
    })
  }
  const filteredYears = years.filter(
    (tick, index) => index === 0 || tick.position - years[index - 1].position >= spacingThreshold + 10,
  )
  return { months: filteredMonths, years: filteredYears }
}

export function TimelineRiver({
  days,
  zoom,
  onOpenDay,
  onZoomDelta,
}: TimelineRiverProps) {
  const viewportRef = useRef<HTMLDivElement | null>(null)
  const focusRef = useRef<{
    mode: Orientation
    ratio: number
    focal: number
    expiresAt: number
  } | null>(null)
  const previousSizeRef = useRef<{ mode: Orientation | null; size: number }>({
    mode: null,
    size: 0,
  })
  const zoomDeltaRef = useRef(onZoomDelta)

  const [orientation, setOrientation] = useState<Orientation>(loadOrientation)
  const [visual] = useState<'waveform' | 'river'>('waveform')
  const [dayCoverOverrides, setDayCoverOverrides] = useState<Record<string, { logical_photo_id: number; thumbnail_url: string }>>(() => {
    const next: Record<string, { logical_photo_id: number; thumbnail_url: string }> = {}
    for (let index = 0; index < localStorage.length; index += 1) {
      const key = localStorage.key(index)
      if (!key || !key.startsWith('photolibrary.day-cover.')) continue
      try {
        const value = JSON.parse(localStorage.getItem(key) || '')
        if (value && typeof value.logical_photo_id === 'number' && typeof value.thumbnail_url === 'string') {
          next[key.slice('photolibrary.day-cover.'.length)] = value
        }
      } catch {}
    }
    return next
  })
  useEffect(() => {
    const handle = (event: Event) => {
      const detail = (event as CustomEvent<{ dayKey: string; logical_photo_id: number; thumbnail_url: string }>).detail
      if (!detail?.dayKey) return
      setDayCoverOverrides((existing) => ({ ...existing, [detail.dayKey]: { logical_photo_id: detail.logical_photo_id, thumbnail_url: detail.thumbnail_url } }))
    }
    window.addEventListener('photolibrary:day-cover', handle)
    return () => window.removeEventListener('photolibrary:day-cover', handle)
  }, [])
  const coversFor = (day: { covers: { logical_photo_id?: number; thumbnail_url: string }[]; key: string }) => {
    const override = dayCoverOverrides[day.key]
    if (!override) return day.covers
    return [{ logical_photo_id: override.logical_photo_id, thumbnail_url: override.thumbnail_url }, ...day.covers.filter((cover) => cover.logical_photo_id !== override.logical_photo_id)].slice(0, 3)
  }
  const [overrides, setOverrides] = useState<ChapterOverrides>(loadChapterOverrides)
  const [containerWidth, setContainerWidth] = useState(1060)
  const [containerHeight, setContainerHeight] = useState(620)
  const [scrollPosition, setScrollPosition] = useState(0)
  const [maxScroll, setMaxScroll] = useState(0)
  const [hoveredDay, setHoveredDay] = useState<string | null>(null)
  const [orientationEpoch, setOrientationEpoch] = useState(0)

  useEffect(() => {
    zoomDeltaRef.current = onZoomDelta
  }, [onZoomDelta])

  const gradientId = useId().replace(/:/g, '')
  const riverFillId = 'tr-river-fill-' + gradientId
  const riverSheenId = 'tr-river-sheen-' + gradientId
  const isVertical = orientation === 'vertical'

  const updateOverrides = (next: ChapterOverrides) => {
    setOverrides(next)
    saveChapterOverrides(next)
  }

  const changeOrientation = (next: Orientation) => {
    if (next === orientation) return
    setOrientation(next)
    saveOrientation(next)
    setOrientationEpoch((value) => value + 1)
    focusRef.current = null
    const element = viewportRef.current
    if (element) {
      element.scrollLeft = 0
      element.scrollTop = 0
    }
    setScrollPosition(0)
  }

  // Measure the scroll viewport in both axes; vertical mode needs the height
  // for the "fit the whole span" overview.
  useEffect(() => {
    const element = viewportRef.current
    if (!element) return
    const measure = () => {
      setContainerWidth(element.clientWidth)
      setContainerHeight(element.clientHeight)
    }
    const updateScroll = () => {
      const position = orientation === 'vertical' ? element.scrollTop : element.scrollLeft
      setScrollPosition(position)
      setMaxScroll(
        Math.max(
          0,
          orientation === 'vertical'
            ? element.scrollHeight - element.clientHeight
            : element.scrollWidth - element.clientWidth,
        ),
      )
    }
    measure()
    updateScroll()
    element.addEventListener('scroll', updateScroll, { passive: true })
    let observer: ResizeObserver | null = null
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(() => {
        measure()
        updateScroll()
      })
      observer.observe(element)
    } else {
      window.addEventListener('resize', measure)
    }
    return () => {
      element.removeEventListener('scroll', updateScroll)
      if (observer) observer.disconnect()
      else window.removeEventListener('resize', measure)
    }
  }, [orientation])

  // Native non-passive wheel listener. Vertical wheel always zooms (never
  // scrolls the page). Horizontal wheel pans the horizontal river only.
  useEffect(() => {
    const element = viewportRef.current
    if (!element) return
    let cooldownUntil = 0
    const handleWheel = (event: WheelEvent) => {
      // Vertical mode: normal wheel scrolls up/down; Ctrl/Cmd + wheel zooms.
      if (isVertical && !event.ctrlKey && !event.metaKey) return
      event.preventDefault()
      event.stopPropagation()
      if (
        !isVertical &&
        Math.abs(event.deltaX) > Math.abs(event.deltaY) &&
        event.deltaX !== 0
      ) {
        element.scrollLeft += event.deltaX
        return
      }
      const delta = event.deltaY < 0 ? 1 : event.deltaY > 0 ? -1 : 0
      if (delta === 0) return
      const now = performance.now()
      if (now < cooldownUntil) return
      cooldownUntil = now + 190
      const callback = zoomDeltaRef.current
      if (!callback) return
      const rect = element.getBoundingClientRect()
      if (isVertical) {
        const focal = event.clientY - rect.top
        focusRef.current = {
          mode: 'vertical',
          ratio: (element.scrollTop + focal) / Math.max(1, element.scrollHeight),
          focal,
          expiresAt: now + 900,
        }
      } else {
        const focal = event.clientX - rect.left
        focusRef.current = {
          mode: 'horizontal',
          ratio: (element.scrollLeft + focal) / Math.max(1, element.scrollWidth),
          focal,
          expiresAt: now + 900,
        }
      }
      callback(delta)
    }
    element.addEventListener('wheel', handleWheel, { passive: false })
    return () => element.removeEventListener('wheel', handleWheel)
  }, [isVertical])

  const layout = useMemo<RiverLayout>(() => {
    const ordinals = days.map((day) => keyOrdinal(day.key))
    const firstOrdinal = ordinals.length > 0 ? ordinals[0] : 0
    const lastOrdinal = ordinals.length > 0 ? ordinals[ordinals.length - 1] : 0
    const span = Math.max(1, lastOrdinal - firstOrdinal)
    const indexForOrdinal = (ordinal: number): number => {
      if (days.length <= 1) return 0
      let index = ordinals.findIndex((value) => value >= ordinal)
      if (index <= 0) return 0
      if (index < 0) return days.length - 1
      const previous = ordinals[index - 1]
      const current = ordinals[index]
      return index - 1 + (ordinal - previous) / Math.max(1, current - previous)
    }
    const level = clamp(Math.round(zoom), 0, 3)
    if (isVertical) {
      const narrow = containerWidth < 720
      const viewportHeight = containerHeight || 620
      const height = Math.min(
        MAX_RIVER_SIZE,
        Math.max(
          viewportHeight,
          viewportHeight * ZOOM_MIN_FACTOR[level],
          V_MARGIN_TOP + V_MARGIN_BOTTOM + days.length * (54 + level * 18),
        ),
      )
      const usableHeight = Math.max(1, height - V_MARGIN_TOP - V_MARGIN_BOTTOM)
      const axisX = narrow ? 54 : containerWidth / 2
      const maxAmp = narrow ? 16 : clamp(containerWidth * 0.12, 42, 72)
      const cardHeight = narrow ? V_CARD_HEIGHT_NARROW : V_CARD_HEIGHT
      const cardWidth = narrow
        ? Math.max(190, containerWidth - (axisX + maxAmp + 30) - 12)
        : Math.min(590, axisX - maxAmp - 62)
      return {
        mode: 'vertical',
        width: containerWidth,
        height,
        level,
        firstOrdinal,
        lastOrdinal,
        span,
        top: V_MARGIN_TOP,
        bottom: V_MARGIN_BOTTOM,
        axisX,
        maxAmp: Math.max(V_MIN_AMP + 4, maxAmp),
        narrow,
        cardWidth,
        cardHeight,
        yForOrdinal: (ordinal: number) =>
          days.length <= 1
            ? height / 2
            : V_MARGIN_TOP + (indexForOrdinal(ordinal) / Math.max(1, days.length - 1)) * usableHeight,
      }
    }
    const margin = containerWidth < 720 ? 34 : 68
    const width = Math.min(
      MAX_RIVER_SIZE,
      Math.max(
        containerWidth,
        containerWidth * ZOOM_MIN_FACTOR[level],
        margin * 2 + days.length * (18 + level * 18),
      ),
    )
    const usableWidth = Math.max(1, width - margin * 2)
    return {
      mode: 'horizontal',
      width,
      height: HORIZONTAL_HEIGHT,
      margin,
      level,
      firstOrdinal,
      lastOrdinal,
      span,
      cardWidth: containerWidth < 720 ? 230 : 260,
      cardHeight: H_CARD_H,
      xForOrdinal: (ordinal: number) =>
        days.length <= 1
          ? width / 2
          : margin + (indexForOrdinal(ordinal) / Math.max(1, days.length - 1)) * usableWidth,
    }
  }, [containerHeight, containerWidth, days, isVertical, zoom])

  const maxCount = useMemo(
    () => days.reduce((maximum, day) => Math.max(maximum, day.photoCount), 1),
    [days],
  )

  const points = useMemo<RiverPoint[]>(() => {
    return days.map((day, index) => {
      const ordinal = keyOrdinal(day.key)
      const ratio = Math.pow(day.photoCount / maxCount, 0.52)
      const maxAmp =
        layout.mode === 'horizontal' ? H_MAX_AMP : layout.maxAmp
      const minAmp = layout.mode === 'horizontal' ? H_MIN_AMP : V_MIN_AMP
      return {
        index,
        ordinal,
        x: layout.mode === 'horizontal' ? layout.xForOrdinal(ordinal) : layout.axisX,
        y: layout.mode === 'horizontal' ? H_CENTER : layout.yForOrdinal(ordinal),
        amplitude: minAmp + ratio * (maxAmp - minAmp),
        ratio,
        day,
      }
    })
  }, [days, layout, maxCount])

  const idleWave = useMemo(() => {
    if (layout.mode === 'horizontal') {
      const start = layout.margin
      const end = layout.width - layout.margin
      let path = ''
      for (let x = start; x <= end; x += 6) {
        const y = H_CENTER + Math.sin(x / 42) * 7 + Math.sin(x / 17) * 2.5
        path += (path ? ' L ' : 'M ') + x.toFixed(1) + ' ' + y.toFixed(1)
      }
      return path
    }
    const start = layout.top + 8
    const end = layout.height - layout.bottom - 8
    let path = ''
    for (let y = start; y <= end; y += 6) {
      const x = layout.axisX + Math.sin(y / 42) * 7 + Math.sin(y / 17) * 2.5
      path += (path ? ' L ' : 'M ') + x.toFixed(1) + ' ' + y.toFixed(1)
    }
    return path
  }, [layout])

  const waveArea = useMemo(() => {
    if (points.length === 0) return ''
    const amplitude = 1.3
    if (layout.mode === 'horizontal') {
      const top = points.map((point) => ({ x: point.x, y: H_CENTER - point.amplitude * amplitude }))
      const bottom = [...points].reverse().map((point) => ({ x: point.x, y: H_CENTER + point.amplitude * amplitude }))
      const topPath = smoothPath(top)
      const bottomPath = smoothPath(bottom).replace(/^M /, 'L ')
      return topPath + ' L ' + bottom[0].x.toFixed(1) + ' ' + bottom[0].y.toFixed(1) + ' ' + bottomPath + ' Z'
    }
    const left = points.map((point) => ({ x: layout.axisX - point.amplitude * amplitude, y: point.y }))
    const right = [...points].reverse().map((point) => ({ x: layout.axisX + point.amplitude * amplitude, y: point.y }))
    const leftPath = smoothPath(left)
    const rightPath = smoothPath(right).replace(/^M /, 'L ')
    return leftPath + ' L ' + right[0].x.toFixed(1) + ' ' + right[0].y.toFixed(1) + ' ' + rightPath + ' Z'
  }, [points, layout])


  const water = useMemo(() => {
    if (points.length === 0) {
      return { area: '', edgeA: '', edgeB: '', currents: [] as string[] }
    }
    if (layout.mode === 'vertical') {
      const left = points.map((point) => ({ x: point.x - point.amplitude, y: point.y }))
      const right = points.map((point) => ({ x: point.x + point.amplitude, y: point.y }))
      const currents = [0.3, 0.62].map((fraction) =>
        smoothPath(
          points.map((point) => ({
            x:
              point.x - point.amplitude +
              point.amplitude * 2 * fraction +
              Math.sin(point.y / 150 + fraction * 6) * 1.6,
            y: point.y,
          })),
        ),
      )
      return {
        area: ribbonArea(left, right),
        edgeA: smoothPath(left),
        edgeB: smoothPath(right),
        currents,
      }
    }
    const top = points.map((point) => ({ x: point.x, y: point.y - point.amplitude }))
    const bottom = points.map((point) => ({ x: point.x, y: point.y + point.amplitude }))
    const currents = [0.28, 0.5, 0.72].map((fraction) =>
      smoothPath(
        points.map((point) => ({
          x: point.x,
          y:
            point.y - point.amplitude +
            point.amplitude * 2 * fraction +
            Math.sin(point.x / 120 + fraction * 6) * 2.2,
        })),
      ),
    )
    return {
      area: ribbonArea(top, bottom),
      edgeA: smoothPath(top),
      edgeB: smoothPath(bottom),
      currents,
    }
  }, [layout.mode, points])

  const textureDots = useMemo(() => {
    const dots: { key: string; x: number; y: number; r: number; opacity: number }[] = []
    if (points.length === 0) return dots
    const stride = Math.max(1, Math.ceil(points.length / 150))
    for (let index = 0; index < points.length; index += stride) {
      const point = points[index]
      const wave = Math.sin(index * 1.7)
      if (layout.mode === 'vertical') {
        dots.push({ key: 'tx-a-' + point.day.key, x: point.x - point.amplitude * 0.45 + wave * 3, y: point.y + wave * 9, r: 1.2, opacity: 0.26 })
        dots.push({ key: 'tx-b-' + point.day.key, x: point.x + point.amplitude * 0.55 - wave * 4, y: point.y - wave * 13, r: 1.0, opacity: 0.2 })
      } else {
        const amplitude = point.amplitude * 2
        dots.push({ key: 'tx-a-' + point.day.key, x: point.x + wave * 5, y: point.y - point.amplitude + amplitude * 0.3, r: 1.3, opacity: 0.28 })
        dots.push({ key: 'tx-b-' + point.day.key, x: point.x - wave * 7, y: point.y - point.amplitude + amplitude * 0.62, r: 1.0, opacity: 0.2 })
      }
    }
    return dots
  }, [layout.mode, points])

  const ticks = useMemo(
    () =>
      buildTicks(
        days,
        layout.firstOrdinal,
        layout.lastOrdinal,
        (ordinal) =>
          layout.mode === 'horizontal'
            ? layout.xForOrdinal(ordinal)
            : layout.yForOrdinal(ordinal),
        layout.mode === 'horizontal' ? 46 : 44,
      ),
    [days, layout],
  )

  const autoChapters = useMemo(() => buildAutoChapters(days), [days])
  const chapters = useMemo(
    () => applyChapterOverrides(autoChapters, overrides),
    [autoChapters, overrides],
  )
  const milestones = useMemo(() => selectMilestones(points, layout), [points, layout])

  const chapterGeometry = useMemo(() => {
    return chapters.map((chapter) => {
      if (layout.mode === 'horizontal') {
        const leftAnchor = layout.xForOrdinal(chapter.startOrdinal)
        const rightAnchor = layout.xForOrdinal(chapter.endOrdinal)
        const center = (leftAnchor + rightAnchor) / 2
        const narrow = rightAnchor - leftAnchor < 34
        const label = chapterLabel(chapter)
        return {
          chapter,
          label,
          start: narrow ? center - 17 : Math.min(leftAnchor, rightAnchor),
          end: narrow ? center + 17 : Math.max(leftAnchor, rightAnchor),
          center,
          labelWidth: estimateLabelWidth(label),
          labelPosition: 0,
          labelRow: 0,
        }
      }
      const start = layout.yForOrdinal(chapter.startOrdinal)
      const end = layout.yForOrdinal(chapter.endOrdinal)
      return {
        chapter,
        label: chapterLabel(chapter),
        start,
        end: Math.max(end, start + 22),
        center: (start + end) / 2,
        labelWidth: 0,
        labelPosition: start,
        labelRow: 0,
      }
    })
  }, [chapters, layout])

  const horizontalChapterLabels = useMemo(() => {
    if (layout.mode !== 'horizontal') return []
    const lastRight = [Number.NEGATIVE_INFINITY, Number.NEGATIVE_INFINITY]
    for (const entry of [...chapterGeometry].sort((left, right) => left.center - right.center)) {
      const desired = clamp(
        entry.center - entry.labelWidth / 2,
        6,
        Math.max(6, layout.width - entry.labelWidth - 6),
      )
      let row = 0
      if (desired < lastRight[0] + 8) row = 1
      if (row === 1 && desired < lastRight[1] + 8) row = 0
      entry.labelPosition = desired
      entry.labelRow = row
      lastRight[row] = desired + entry.labelWidth
    }
    return chapterGeometry
  }, [chapterGeometry, layout])

  const cardPosition = (milestone: Milestone) => {
    if (layout.mode === 'horizontal') {
      const center = clamp(
        milestone.point.x,
        layout.cardWidth / 2 + 10,
        Math.max(layout.cardWidth / 2 + 10, layout.width - layout.cardWidth / 2 - 10),
      )
      const top = milestone.side === 'above' ? H_TOP_CARD_Y : H_BOTTOM_CARD_Y
      return {
        left: center - layout.cardWidth / 2,
        top,
        anchorX: center,
        anchorY: milestone.side === 'above' ? top + layout.cardHeight : top,
      }
    }
    const sideCount = milestones.filter((item) => item.side === milestone.side).length
    const available = Math.max(layout.cardHeight, layout.height - layout.top - layout.bottom - layout.cardHeight)
    const top = layout.top + (milestone.sideIndex / Math.max(1, sideCount - 1)) * available
    const anchorY = top + layout.cardHeight / 2
    if (milestone.side === 'left') {
      const left = 90
      return { left, top, anchorX: left + layout.cardWidth, anchorY }
    }
    const left = layout.width - layout.cardWidth - 90
    return { left, top, anchorX: left, anchorY }
  }

  const leaderPath = (milestone: Milestone, position: { left: number; top: number; anchorX: number; anchorY: number }): string => {
    const startX = milestone.point.x
    const startY = milestone.point.y
    if (layout.mode === 'horizontal') {
      const middleY = (startY + position.anchorY) / 2
      const bow = Math.min(90, Math.abs(position.anchorX - startX) * 0.35)
      return (
        'M ' + startX.toFixed(2) + ' ' + startY +
        ' Q ' + ((startX + position.anchorX) / 2).toFixed(2) + ' ' + (middleY - bow).toFixed(2) +
        ' ' + position.anchorX.toFixed(2) + ' ' + position.anchorY
      )
    }
    const middleX = (startX + position.anchorX) / 2
    const bow = Math.min(90, Math.abs(position.anchorY - startY) * 0.35)
    return (
      'M ' + startX.toFixed(2) + ' ' + startY +
      ' Q ' + (middleX - bow).toFixed(2) + ' ' + ((startY + position.anchorY) / 2).toFixed(2) +
      ' ' + position.anchorX.toFixed(2) + ' ' + position.anchorY
    )
  }

  useLayoutEffect(() => {
    const element = viewportRef.current
    if (!element) return
    const mode = layout.mode
    const size = mode === 'horizontal' ? layout.width : layout.height
    const maximum = Math.max(
      0,
      mode === 'horizontal'
        ? layout.width - element.clientWidth
        : layout.height - element.clientHeight,
    )
    const pending = focusRef.current
    focusRef.current = null
    if (pending && pending.mode === mode && performance.now() <= pending.expiresAt) {
      if (mode === 'horizontal') {
        element.scrollLeft = clamp(pending.ratio * layout.width - pending.focal, 0, maximum)
      } else {
        element.scrollTop = clamp(pending.ratio * layout.height - pending.focal, 0, maximum)
      }
    } else if (
      previousSizeRef.current.mode === mode &&
      previousSizeRef.current.size > 0 &&
      Math.abs(previousSizeRef.current.size - size) > 1
    ) {
      if (mode === 'horizontal') {
        const ratio = (element.scrollLeft + element.clientWidth / 2) / previousSizeRef.current.size
        element.scrollLeft = clamp(ratio * layout.width - element.clientWidth / 2, 0, maximum)
      } else {
        const ratio = (element.scrollTop + element.clientHeight / 2) / previousSizeRef.current.size
        element.scrollTop = clamp(ratio * layout.height - element.clientHeight / 2, 0, maximum)
      }
    }
    previousSizeRef.current = { mode, size }
    setScrollPosition(mode === 'horizontal' ? element.scrollLeft : element.scrollTop)
    setMaxScroll(maximum)
  }, [layout.height, layout.mode, layout.width])

  useEffect(() => {
    const element = viewportRef.current
    if (!element) return
    element.scrollLeft = 0
    element.scrollTop = 0
    setScrollPosition(0)
    setHoveredDay(null)
  }, [orientation, orientationEpoch])

  useEffect(() => {
    if (!isVertical) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      if (document.querySelector('.modal-backdrop, .detail-backdrop')) return
      changeOrientation('horizontal')
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [isVertical])

  const renameChapter = (chapter: Chapter) => {
    if (typeof window === 'undefined' || typeof window.prompt !== 'function') return
    const current = chapter.customName ?? ''
    const answer = window.prompt('重命名旅行章节(留空恢复自动名称)', current)
    if (answer === null) return
    const trimmed = answer.trim()
    const entry: ChapterOverride = {
      ...(overrides[chapter.startKey] || {}),
    }
    if (trimmed) entry.name = trimmed
    else delete entry.name
    const next = { ...overrides }
    if (Object.keys(entry).length === 0) delete next[chapter.startKey]
    else next[chapter.startKey] = entry
    updateOverrides(next)
  }

  const mergeNextChapter = (index: number) => {
    const next = chapters[index + 1]
    if (!next) return
    const nextAutoStart = next.autoStartKeys[0]
    updateOverrides({
      ...overrides,
      [nextAutoStart]: {
        ...(overrides[nextAutoStart] || {}),
        mergedIntoPrevious: true,
      },
    })
  }

  const openChapter = (chapter: Chapter) => {
    const first = chapter.days[0]
    if (first) onOpenDay(first.key)
  }

  const handleChapterKeyDown = (event: ReactKeyboardEvent<SVGGElement>, chapter: Chapter) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      openChapter(chapter)
    }
  }

  const hoveredPoint = hoveredDay ? points.find((point) => point.day.key === hoveredDay) : undefined
  const hoveredPlaces = hoveredPoint ? hoveredPoint.day.locations.slice(0, 2) : []
  const hasOverrides = Object.keys(overrides).length > 0

  const scrollPercentage = Math.round(
    (Math.min(scrollPosition, maxScroll) / Math.max(1, maxScroll)) * 100,
  )

  if (days.length === 0) {
    return (
      <div className="tr-root tr-empty-root">
        <p className="tr-empty">没有带日期的照片,时间河流暂时是干涸的。</p>
      </div>
    )
  }

  return (
    <div className={'tr-root' + (isVertical ? ' tr-root-vertical' : ' tr-root-horizontal')}>
      <div className="tr-toolbar">
        <p className="tr-subtitle">
          {isVertical
            ? '纵向时间河流:起伏是当天拍摄量,左侧标签是旅行章节,引线左右是代表照片。'
            : '横向时间河流:按真实日期流动,起伏是当天拍摄量;下方括号是旅行章节,引线旁是代表照片。'}
        </p>
        <div className="tr-toolbar-side">
          <div className="tr-orientation" role="group" aria-label="河流方向">
            <button
              type="button"
              className={!isVertical ? 'tr-orientation-active' : ''}
              aria-pressed={!isVertical}
              onClick={() => changeOrientation('horizontal')}
            >
              横向
            </button>
            <button
              type="button"
              className={isVertical ? 'tr-orientation-active' : ''}
              aria-pressed={isVertical}
              onClick={() => changeOrientation('vertical')}
            >
              纵向
            </button>
          </div>
          <span className="tr-wheel-hint">
            {isVertical ? 'Ctrl/⌘ + 滚轮缩放 · 滚轮上下浏览' : '滚轮缩放 · 横向滚动平移'}
          </span>
          <span className="tr-scale-note">
            {layout.level === 0 ? '全览' : '第 ' + (layout.level + 1) + ' 级视图'}
          </span>
          {isVertical && (
            <button
              type="button"
              className="button-secondary tr-exit-fullscreen-btn"
              onClick={() => changeOrientation('horizontal')}
              title="按 Esc 或点击返回横向常规视图"
            >
              退出全屏
            </button>
          )}
        </div>
      </div>

      <div className="tr-chapter-bar" role="group" aria-label="旅行章节编辑">
        <span className="tr-chapter-bar-title">章节</span>
        {chapters.map((chapter, index) => (
          <span
            key={chapter.startKey}
            className={'tr-chapter-chip' + (chapter.customName ? ' tr-chapter-chip-edited' : '')}
          >
            <button
              type="button"
              className="tr-chapter-chip-label"
              onClick={() => openChapter(chapter)}
              title={'打开 ' + dayLongDate(chapter.days[0].key) + ' 的照片'}
            >
              {chapterLabel(chapter)}
            </button>
            <button
              type="button"
              className="tr-chapter-chip-action"
              aria-label="重命名章节"
              title="重命名章节"
              onClick={() => renameChapter(chapter)}
            >
              ✎
            </button>
            <button
              type="button"
              className="tr-chapter-chip-action"
              aria-label={'与下一章合并：' + chapterLabel(chapter)}
              title="与下一章合并"
              disabled={index === chapters.length - 1}
              onClick={() => mergeNextChapter(index)}
            >
              ↓
            </button>
          </span>
        ))}
        <button
          type="button"
          className="tr-chapters-reset"
          onClick={() => updateOverrides({})}
          disabled={!hasOverrides}
          title="清除所有自定义章节与合并"
        >
          重置章节
        </button>
      </div>

      <div
        className={'tr-viewport' + (isVertical ? ' tr-viewport-vertical' : '')}
        ref={viewportRef}
        data-orientation={orientation}
        data-zoom={layout.level}
        aria-label={isVertical ? '纵向时间河流,滚轮缩放' : '横向时间河流,滚轮缩放'}
      >
        <div
          key={orientationEpoch}
          className={'tr-canvas tr-canvas-' + orientation}
          style={{ width: layout.width + 'px', height: layout.height + 'px' }}
        >
          <svg
            className="tr-svg"
            width={layout.width}
            height={layout.height}
            viewBox={'0 0 ' + layout.width + ' ' + layout.height}
            role="img"
            aria-label="时间长河：真实日期间距，河面起伏表示每日照片数量，含旅行章节"
          >
            <defs>
              <linearGradient id={riverFillId} x1="0" y1="0" x2={isVertical ? '1' : '0'} y2={isVertical ? '0' : '1'}>
                <stop offset="0%" className="tr-stop-sky" />
                <stop offset="44%" className="tr-stop-mid" />
                <stop offset="58%" className="tr-stop-deep" />
                <stop offset="100%" className="tr-stop-shallow" />
              </linearGradient>
              <linearGradient id={riverSheenId} x1="0" y1="0" x2={isVertical ? '0' : '1'} y2={isVertical ? '1' : '0'}>
                <stop offset="0%" className="tr-stop-sheen-a" />
                <stop offset="45%" className="tr-stop-sheen-b" />
                <stop offset="100%" className="tr-stop-sheen-c" />
              </linearGradient>
            </defs>

            {layout.mode === 'vertical' && chapterGeometry.map((entry) => (
              <g key={'vband-' + entry.chapter.startKey} aria-hidden="true">
                <rect
                  className="tr-chapter-band-v"
                  x={4}
                  y={entry.start}
                  width={Math.max(2, layout.width - 8)}
                  height={Math.max(10, entry.end - entry.start)}
                  rx={20}
                />
                <line
                  className="tr-vchapter-line"
                  x1={8}
                  x2={layout.width - 8}
                  y1={entry.start}
                  y2={entry.start}
                />
              </g>
            ))}

            <line
              className="tr-axis-halo"
              x1={layout.mode === 'horizontal' ? layout.margin : layout.axisX}
              x2={layout.mode === 'horizontal' ? layout.width - layout.margin : layout.axisX}
              y1={layout.mode === 'horizontal' ? H_CENTER : layout.top}
              y2={layout.mode === 'horizontal' ? H_CENTER : layout.height - layout.bottom}
            />
            <line
              className="tr-center-line"
              x1={layout.mode === 'horizontal' ? layout.margin : layout.axisX}
              x2={layout.mode === 'horizontal' ? layout.width - layout.margin : layout.axisX}
              y1={layout.mode === 'horizontal' ? H_CENTER : layout.top}
              y2={layout.mode === 'horizontal' ? H_CENTER : layout.height - layout.bottom}
            />

            {visual === 'river' && (<g key={'water-' + layout.mode + '-' + layout.level} className="tr-water-layer">
              {water.area && <path className="tr-water" d={water.area} fill={'url(#' + riverFillId + ')'} />}
              {water.area && <path className="tr-water-sheen" d={water.area} fill={'url(#' + riverSheenId + ')'} />}
              {water.edgeA && <path className="tr-water-halo" d={water.edgeA} />}
              {water.edgeB && <path className="tr-water-halo" d={water.edgeB} />}
              {water.edgeA && <path className="tr-water-edge" d={water.edgeA} />}
              {water.edgeB && <path className="tr-water-edge" d={water.edgeB} />}
              {water.currents.map((path, index) => (
                <path key={'current-' + index} className={'tr-current tr-current-' + index} d={path} />
              ))}
              {textureDots.map((dot) => (
                <circle key={dot.key} className="tr-texture" cx={dot.x} cy={dot.y} r={dot.r} opacity={dot.opacity} />
              ))}
            </g>)}

            {visual === 'waveform' && (
              <g className="tr-waveform-layer">
                {waveArea && <path className="tr-wave-area" d={waveArea} />}
                {idleWave && <path className="tr-idle-wave" d={idleWave} />}
                {points.map((point) => {
                  const amplitude = point.amplitude * 1.3
                  const isVertical = layout.mode === 'vertical'
                  return (
                    <g key={'wave-' + point.day.key}>
                      <line
                        className="tr-wave-needle"
                        x1={isVertical ? layout.axisX : point.x}
                        x2={isVertical ? layout.axisX + amplitude : point.x}
                        y1={isVertical ? point.y : H_CENTER}
                        y2={isVertical ? point.y : H_CENTER - amplitude}
                        opacity={0.28 + Math.min(0.55, point.day.photoCount / 260)}
                      />
                      <line
                        className="tr-wave-needle tr-wave-needle-down"
                        x1={isVertical ? layout.axisX : point.x}
                        x2={isVertical ? layout.axisX - amplitude : point.x}
                        y1={isVertical ? point.y : H_CENTER}
                        y2={isVertical ? point.y : H_CENTER + amplitude}
                        opacity={0.16 + Math.min(0.35, point.day.photoCount / 400)}
                      />
                    </g>
                  )
                })}
              </g>
            )}

            <line
              className="tr-axis-foreground-halo"
              x1={layout.mode === 'horizontal' ? layout.margin : layout.axisX}
              x2={layout.mode === 'horizontal' ? layout.width - layout.margin : layout.axisX}
              y1={layout.mode === 'horizontal' ? H_CENTER : layout.top}
              y2={layout.mode === 'horizontal' ? H_CENTER : layout.height - layout.bottom}
            />
            <line
              className="tr-axis-foreground"
              x1={layout.mode === 'horizontal' ? layout.margin : layout.axisX}
              x2={layout.mode === 'horizontal' ? layout.width - layout.margin : layout.axisX}
              y1={layout.mode === 'horizontal' ? H_CENTER : layout.top}
              y2={layout.mode === 'horizontal' ? H_CENTER : layout.height - layout.bottom}
            />

            {layout.mode === 'horizontal' ? (
              <>
                {ticks.months.map((tick) => (
                  <g key={tick.key}>
                    <line className="tr-month-tick" x1={tick.position} x2={tick.position} y1={H_CENTER - 8} y2={H_CENTER + 8} />
                    <text className="tr-month-label" x={tick.position} y={H_CENTER + 25} textAnchor="middle">{tick.label}</text>
                  </g>
                ))}
                {ticks.years.map((tick) => (
                  <text key={tick.key} className="tr-year-label" x={tick.position} y={H_CENTER - 17} textAnchor="middle">{tick.label}</text>
                ))}
              </>
            ) : (
              <>
                {ticks.months.map((tick) => (
                  <g key={tick.key}>
                    <line className="tr-month-tick" y1={tick.position} y2={tick.position} x1={layout.axisX - 7} x2={layout.axisX + 7} />
                    <text
                      className="tr-month-label"
                      x={layout.narrow ? layout.axisX - 12 : layout.axisX + 34}
                      y={tick.position + 3}
                      textAnchor={layout.narrow ? 'end' : 'start'}
                    >
                      {tick.label}
                    </text>
                  </g>
                ))}
                {ticks.years.map((tick) => (
                  <text
                    key={tick.key}
                    className="tr-year-label"
                    x={layout.axisX - (layout.narrow ? 16 : 34)}
                    y={tick.position + 4}
                    textAnchor="end"
                  >
                    {tick.label}
                  </text>
                ))}
              </>
            )}

            <g className="tr-leader-layer">
              {milestones.map((milestone) => (
                <path key={'leader-' + milestone.day.key} className="tr-leader-path" d={leaderPath(milestone, cardPosition(milestone))} />
              ))}
            </g>

            <g key={'dots-' + layout.mode + '-' + layout.level} className="tr-dot-layer">
              {points.map((point) => (
                <g
                  key={'dot-' + point.day.key}
                  className="tr-dot-group"
                  data-timeline-day={point.day.key}
                  onClick={() => onOpenDay(point.day.key)}
                  onMouseEnter={() => setHoveredDay(point.day.key)}
                  onMouseLeave={() => setHoveredDay(null)}
                >
                  <circle className="tr-dot-hit" cx={point.x} cy={point.y} r={11} />
                  <circle
                    className={hoveredDay === point.day.key ? 'tr-dot tr-dot-hover' : 'tr-dot'}
                    cx={point.x}
                    cy={point.y}
                    r={hoveredDay === point.day.key ? 4.8 : 2.5}
                  />
                </g>
              ))}
            </g>

          </svg>

          {visual === 'waveform' && isVertical && points.map((point, index) => {
            const cover = coversFor(point.day)[0]
            if (!cover) return null
            let url = ''
            try { url = resolveApiUrl(cover.thumbnail_url) } catch { return null }
            const big = point.day.photoCount >= 100
            const medium = point.day.photoCount >= 30
            const size = big ? 58 : medium ? 52 : 46
            const vertical = layout.mode === 'vertical'
            const left = vertical ? (index % 2 === 0 ? layout.axisX + 160 : layout.axisX - size - 110) : point.x
            const beadAmplitude = point.amplitude * 1.3
            const top = vertical
              ? point.y - size / 2
              : (index % 2 === 0 ? H_CENTER - beadAmplitude - size - 7 : H_CENTER + beadAmplitude + 7)
            return (
              <button
                key={'bead-' + point.day.key}
                type="button"
                className="tr-day-bead"
                style={{ left, top, width: size, height: size }}
                onClick={() => onOpenDay(point.day.key)}
                title={dayLongDate(point.day.key) + ' · ' + point.day.photoCount + ' 张'}
                aria-label={dayLongDate(point.day.key) + ',' + point.day.photoCount + ' 张照片'}
              >
                <img src={url} alt="" loading="lazy" />
                {big && <span>{point.day.photoCount}</span>}
              </button>
            )
          })}

          {milestones.map((milestone) => {
            const position = cardPosition(milestone)
            const places = milestone.day.locations.slice(0, 2).map((place) => place.name).join(' · ') || '地点未标注'
            return (
              <button
                key={'card-' + milestone.day.key}
                type="button"
                className={'tr-card' + (isVertical ? ' tr-card-vertical tr-card-' + milestone.side : ' tr-card-' + milestone.side)}
                style={{ left: position.left + 'px', top: position.top + 'px', width: layout.cardWidth + 'px', height: layout.cardHeight + 'px' }}
                onClick={() => onOpenDay(milestone.day.key)}
                aria-label={dayLongDate(milestone.day.key) + ',' + milestone.day.photoCount + ' 张照片,查看当天'}
              >
                <span className="tr-card-photo"><PhotoStack covers={coversFor(milestone.day)} size="md" /></span>
                <span className="tr-card-copy">
                  <strong>{dayDate(milestone.day.key)}</strong>
                  <span className="tr-card-place" title={places}>{places}</span>
                  <span className="tr-card-count">{milestone.day.photoCount.toLocaleString()} 张照片</span>
                </span>
              </button>
            )
          })}

          {hoveredPoint && (
            <div className="tr-tooltip" style={{ left: clamp(isVertical ? hoveredPoint.x + 26 : hoveredPoint.x - 100, 8, Math.max(8, layout.width - 214)) + 'px', top: clamp(isVertical ? hoveredPoint.y - 58 : H_CENTER - 104, 8, Math.max(8, layout.height - 90)) + 'px' }} role="status">
              <strong>{dayLongDate(hoveredPoint.day.key)}</strong>
              <span>{hoveredPoint.day.photoCount.toLocaleString()} 张照片</span>
              {hoveredPlaces.map((place) => (
                <span key={place.place_id} className="tr-tooltip-place">{place.name} · {place.photo_count}</span>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="tr-scrollbar">
        <span className="tr-scroll-hint">{isVertical ? '浏览河流' : '平移河流'}</span>
        <input type="range" min={0} max={Math.max(0, maxScroll)} value={Math.min(scrollPosition, Math.max(0, maxScroll))} onChange={(event) => { const value = Number(event.target.value); const element = viewportRef.current; if (element) { if (orientation === 'vertical') element.scrollTop = value; else element.scrollLeft = value } setScrollPosition(value) }} aria-label={isVertical ? '浏览河流' : '平移河流'} />
        <span className="tr-scroll-pct">{scrollPercentage}%</span>
      </div>
    </div>
  )
}

