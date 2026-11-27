import { apiFetch } from './client'
import type { TripItem, TripPage } from '../types/trip'
import type { LogicalPhotoPage } from '../types/logicalPhoto'

function querySuffix(query: URLSearchParams): string {
  return query.size ? `?${query.toString()}` : ''
}

export function getTrips(params: { page?: number; pageSize?: number } = {}): Promise<TripPage> {
  const query = new URLSearchParams()
  if (params.page !== undefined) query.set('page', String(params.page))
  if (params.pageSize !== undefined) query.set('page_size', String(params.pageSize))
  return apiFetch<TripPage>(`/api/trips${querySuffix(query)}`)
}

export function createTrip(payload: {
  name: string
  description?: string | null
  start_date?: string | null
  end_date?: string | null
  place_ids?: number[]
}): Promise<TripItem> {
  return apiFetch<TripItem>('/api/trips', { method: 'POST', body: JSON.stringify(payload) })
}

export function getTrip(tripId: number): Promise<TripItem> {
  return apiFetch<TripItem>(`/api/trips/${tripId}`)
}

export function updateTrip(
  tripId: number,
  payload: {
    name?: string
    description?: string | null
    start_date?: string | null
    end_date?: string | null
    cover_logical_photo_id?: number | null
  },
): Promise<TripItem> {
  return apiFetch<TripItem>(`/api/trips/${tripId}`, { method: 'PATCH', body: JSON.stringify(payload) })
}

export function deleteTrip(tripId: number): Promise<{ deleted: boolean; id: number }> {
  return apiFetch(`/api/trips/${tripId}`, { method: 'DELETE' })
}

export function addTripPhotos(
  tripId: number,
  logicalPhotoIds: number[],
): Promise<{ added: number; already_present: number }> {
  return apiFetch(`/api/trips/${tripId}/photos`, {
    method: 'POST',
    body: JSON.stringify({ logical_photo_ids: logicalPhotoIds }),
  })
}

export function removeTripPhoto(tripId: number, logicalPhotoId: number): Promise<{ removed: boolean }> {
  return apiFetch(`/api/trips/${tripId}/photos/${logicalPhotoId}`, { method: 'DELETE' })
}

export function getTripPhotos(
  tripId: number,
  params: { page?: number; pageSize?: number } = {},
): Promise<LogicalPhotoPage> {
  const query = new URLSearchParams()
  if (params.page !== undefined) query.set('page', String(params.page))
  if (params.pageSize !== undefined) query.set('page_size', String(params.pageSize))
  return apiFetch<LogicalPhotoPage>(`/api/trips/${tripId}/logical-photos${querySuffix(query)}`)
}