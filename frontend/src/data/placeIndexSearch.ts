import { PLACE_INDEX } from './placeIndex'
import type { PlaceIndexEntry } from './placeIndex'

export interface SearchPlaceIndexOptions {
  country?: string | null
  limit?: number
}

function normalize(value: string): string {
  return value.toLowerCase().replace(/\s+/g, '')
}

export interface CountryFacet {
  country: string
  count: number
}

export const INDEX_COUNTRIES: CountryFacet[] = (() => {
  const counts = new Map<string, number>()
  for (const entry of PLACE_INDEX) {
    counts.set(entry.country, (counts.get(entry.country) ?? 0) + 1)
  }
  const preferred = ['中国', '日本']
  return Array.from(counts.entries())
    .map(([country, count]) => ({ country, count }))
    .sort((a, b) => {
      const rankA = preferred.indexOf(a.country)
      const rankB = preferred.indexOf(b.country)
      if (rankA !== rankB) {
        if (rankA === -1) return 1
        if (rankB === -1) return -1
        return rankA - rankB
      }
      return b.count - a.count || a.country.localeCompare(b.country, 'zh-CN')
    })
})()

export function searchPlaceIndexIn(
  query: string,
  options: SearchPlaceIndexOptions = {},
): PlaceIndexEntry[] {
  const needle = normalize(query.trim())
  if (!needle) return []
  const limit = options.limit ?? 40
  const country = options.country ?? null
  const scored: { entry: PlaceIndexEntry; score: number }[] = []
  for (const entry of PLACE_INDEX) {
    if (country && entry.country !== country) continue
    const city = normalize(entry.city)
    const region = normalize(entry.region ?? '')
    const countryName = normalize(entry.country)
    const aliases = (entry.en ?? []).map(normalize)
    let score = -1
    if (city.startsWith(needle)) score = 0
    else if (city.includes(needle)) score = 1
    else if (region.includes(needle)) score = 2
    else if (countryName.includes(needle)) score = 3
    else if (aliases.some((alias) => alias.startsWith(needle))) score = 4
    else if (aliases.some((alias) => alias.includes(needle))) score = 5
    if (score >= 0) scored.push({ entry, score })
  }
  scored.sort((a, b) => a.score - b.score || a.entry.city.localeCompare(b.entry.city, 'zh-CN'))
  return scored.slice(0, limit).map((item) => item.entry)
}

export function browsePlaceIndex(country: string, limit = 40): PlaceIndexEntry[] {
  return PLACE_INDEX.filter((entry) => entry.country === country)
    .slice()
    .sort((a, b) => a.city.localeCompare(b.city, 'zh-CN'))
    .slice(0, limit)
}

const HOT_CITY_NAMES = ['杭州', '京都', '东京', '巴黎', '纽约', '曼谷', '巴塞罗那', '悉尼'] as const

export const HOT_CITIES: PlaceIndexEntry[] = HOT_CITY_NAMES.reduce<PlaceIndexEntry[]>((items, name) => {
  const match = PLACE_INDEX.find((entry) => entry.city === name || entry.city.startsWith(name))
  if (match && !items.some((item) => item.city === match.city)) items.push(match)
  return items
}, [])

export function placeIndexCoordinates(entry: PlaceIndexEntry): string {
  return `${entry.latitude.toFixed(2)}, ${entry.longitude.toFixed(2)}`
}
