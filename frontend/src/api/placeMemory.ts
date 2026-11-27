import { apiFetch } from './client'

export interface PlaceMemoryPhoto {
  logical_photo_id: number
  thumbnail_url: string
}

export interface PlaceMemoryItem {
  place_id: number
  emoji: string | null
  note: string | null
  cover_logical_photo_id: number | null
  cover_thumbnail_url: string | null
  representative_photo_ids: number[]
  representative_photos: PlaceMemoryPhoto[]
  custom_image_url: string | null
  updated_at: string | null
}

export function getPlaceMemory(placeId: number): Promise<PlaceMemoryItem> {
  return apiFetch<PlaceMemoryItem>('/api/places/' + placeId + '/memory')
}

export function updatePlaceMemory(
  placeId: number,
  payload: { emoji?: string | null; note?: string | null; cover_logical_photo_id?: number | null; representative_photo_ids?: number[] },
): Promise<PlaceMemoryItem> {
  return apiFetch<PlaceMemoryItem>('/api/places/' + placeId + '/memory', {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

export function getPlaceMemories(placeIds: number[]): Promise<{ items: PlaceMemoryItem[] }> {
  if (placeIds.length === 0) return Promise.resolve({ items: [] })
  const query = placeIds.slice(0, 100).join(',')
  return apiFetch<{ items: PlaceMemoryItem[] }>('/api/place-memories?place_ids=' + encodeURIComponent(query))
}

export function uploadPlaceMemoryImage(placeId: number, file: File): Promise<PlaceMemoryItem> {
  const form = new FormData()
  form.append('file', file)
  return apiFetch<PlaceMemoryItem>('/api/places/' + placeId + '/memory/image', { method: 'POST', body: form })
}

export function deletePlaceMemoryImage(placeId: number): Promise<PlaceMemoryItem> {
  return apiFetch<PlaceMemoryItem>('/api/places/' + placeId + '/memory/image', { method: 'DELETE' })
}
