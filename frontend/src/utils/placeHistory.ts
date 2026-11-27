import type { PlaceIndexEntry } from '../data/placeIndex'

const STORAGE_KEY = 'photolibrary.recentPlaceCities'
const MAX_ITEMS = 6

function isEntry(value: unknown): value is PlaceIndexEntry {
  if (typeof value !== 'object' || value === null) return false
  const entry = value as Record<string, unknown>
  return (
    typeof entry.country === 'string' &&
    typeof entry.city === 'string' &&
    typeof entry.latitude === 'number' &&
    typeof entry.longitude === 'number'
  )
}

export function getRecentPlaceCities(): PlaceIndexEntry[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed.filter(isEntry).slice(0, MAX_ITEMS)
  } catch {
    return []
  }
}

export function addRecentPlaceCity(entry: PlaceIndexEntry): PlaceIndexEntry[] {
  const next = [
    entry,
    ...getRecentPlaceCities().filter(
      (item) =>
        item.country !== entry.country ||
        (item.region ?? '') !== (entry.region ?? '') ||
        item.city !== entry.city,
    ),
  ].slice(0, MAX_ITEMS)
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
  } catch {
    // localStorage may be unavailable; recent cities are a convenience only
  }
  return next
}
