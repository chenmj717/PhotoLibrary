export interface TimelineCover {
  logical_photo_id: number
  thumbnail_url: string
}

export interface TimelineDayLocation {
  place_id: number
  name: string
  photo_count: number
}

export interface TimelineDay {
  key: string
  photo_count: number
  covers: TimelineCover[]
  /** Top places of that day; older backends may omit the field entirely. */
  locations?: TimelineDayLocation[]
}

export interface TimelineMonth {
  key: string
  photo_count: number
  days: TimelineDay[]
}

export interface TimelineYear {
  key: string
  photo_count: number
  months: TimelineMonth[]
}

export interface TimelineSummary {
  years: TimelineYear[]
  unknown: { photo_count: number; covers: TimelineCover[] }
  total: number
}

export interface TimelineMemoryYearGroup {
  year: number
  years_ago: number
  date: string
  photo_count: number
  covers: TimelineCover[]
  locations: TimelineDayLocation[]
}

export interface TimelineMemoryHighlightDay {
  date: string
  year: number
  day_offset: number
  photo_count: number
  covers: TimelineCover[]
  locations: TimelineDayLocation[]
}

export interface TimelineMemoriesResponse {
  month: number
  day: number
  mode: 'exact' | 'seasonal' | 'highlights' | 'empty'
  exact_groups: TimelineMemoryYearGroup[]
  nearby_days: TimelineMemoryHighlightDay[]
}
