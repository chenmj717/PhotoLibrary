import type { LogicalPhotoListItem } from '../types/logicalPhoto'

export const UNKNOWN_DATE_LABEL = 'Unknown date'

const MONTH_NAMES = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
]

export interface TimelineDayGroup {
  key: string
  label: string
  items: LogicalPhotoListItem[]
}

export interface TimelineMonthGroup {
  key: string
  label: string
  photoCount: number
  days: TimelineDayGroup[]
}

export interface TimelineYearGroup {
  key: string
  label: string
  photoCount: number
  months: TimelineMonthGroup[]
}

export interface TimelineGroups {
  years: TimelineYearGroup[]
  unknown: TimelineDayGroup | null
}

const CAPTURE_DATE_PATTERN = /^(\d{4})-(\d{2})-(\d{2})/

interface ParsedCaptureDate {
  dateKey: string
  dateLabel: string
  yearKey: string
  monthKey: string
  monthLabel: string
}

/**
 * Parse the leading calendar date of an EXIF capture_time string.
 *
 * capture_time is the camera wall clock without a timezone. It is therefore
 * read with plain string slicing and never converted into a Date, so the
 * browser timezone can never shift a photo into another day or month.
 * Missing or unparseable values return null (they belong to "Unknown date").
 */
function parseCaptureDate(captureTime: string | null): ParsedCaptureDate | null {
  if (typeof captureTime !== 'string') return null
  const match = CAPTURE_DATE_PATTERN.exec(captureTime)
  if (!match) return null
  const [, year, month, day] = match
  const monthIndex = Number(month) - 1
  const dayNumber = Number(day)
  const monthName: string | undefined = MONTH_NAMES[monthIndex]
  if (!monthName || !Number.isInteger(dayNumber) || dayNumber < 1 || dayNumber > 31) {
    return null
  }
  return {
    dateKey: `${year}-${month}-${day}`,
    dateLabel: `${dayNumber} ${monthName} ${year}`,
    yearKey: year,
    monthKey: `${year}-${month}`,
    monthLabel: `${monthName} ${year}`,
  }
}

/**
 * Group Logical Photos into Year -> Month -> Day sections in the order the
 * API returned them (capture_time descending, unknown dates last).
 * Filenames, folders and file modification times are never used as a date.
 */
export function buildTimelineGroups(items: LogicalPhotoListItem[]): TimelineGroups {
  const years: TimelineYearGroup[] = []
  const yearsByKey = new Map<string, TimelineYearGroup>()
  const monthsByKey = new Map<string, TimelineMonthGroup>()
  const daysByKey = new Map<string, TimelineDayGroup>()
  const unknownItems: LogicalPhotoListItem[] = []

  for (const item of items) {
    const parsed = parseCaptureDate(item.representative.capture_time)
    if (!parsed) {
      unknownItems.push(item)
      continue
    }

    let year = yearsByKey.get(parsed.yearKey)
    if (!year) {
      year = { key: parsed.yearKey, label: parsed.yearKey, photoCount: 0, months: [] }
      yearsByKey.set(parsed.yearKey, year)
      years.push(year)
    }

    let month = monthsByKey.get(parsed.monthKey)
    if (!month) {
      month = { key: parsed.monthKey, label: parsed.monthLabel, photoCount: 0, days: [] }
      monthsByKey.set(parsed.monthKey, month)
      year.months.push(month)
    }

    let day = daysByKey.get(parsed.dateKey)
    if (!day) {
      day = { key: parsed.dateKey, label: parsed.dateLabel, items: [] }
      daysByKey.set(parsed.dateKey, day)
      month.days.push(day)
    }

    day.items.push(item)
    month.photoCount += 1
    year.photoCount += 1
  }

  return {
    years,
    unknown: unknownItems.length > 0
      ? { key: 'unknown', label: UNKNOWN_DATE_LABEL, items: unknownItems }
      : null,
  }
}
