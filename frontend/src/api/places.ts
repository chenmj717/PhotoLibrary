import { apiFetch } from './client'
import type { Place, PlacePage } from '../types/place'
import type { LogicalPhotoPage } from '../types/logicalPhoto'

export interface GetPlacesParams {
  q?: string
  page?: number
  pageSize?: number
}

export interface PlaceInput {
  name: string
  country?: string | null
  region?: string | null
  city?: string | null
  district?: string | null
  latitude?: number | null
  longitude?: number | null
}

export interface CreatePlaceResponse {
  place: Omit<Place, 'photo_count'>
  created: boolean
}

function querySuffix(query: URLSearchParams): string {
  return query.size ? `?${query.toString()}` : ''
}

export function getPlaces(params: GetPlacesParams = {}): Promise<PlacePage> {
  const query = new URLSearchParams()
  if (params.q) query.set('q', params.q)
  if (params.page !== undefined) query.set('page', String(params.page))
  if (params.pageSize !== undefined) query.set('page_size', String(params.pageSize))
  return apiFetch<PlacePage>(`/api/places${querySuffix(query)}`)
}

export function createPlace(payload: PlaceInput): Promise<CreatePlaceResponse> {
  return apiFetch<CreatePlaceResponse>('/api/places', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function updatePlace(placeId: number, payload: Partial<PlaceInput>): Promise<Place> {
  return apiFetch<Place>(`/api/places/${placeId}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export function getPlace(placeId: number): Promise<Place> {
  return apiFetch<Place>(`/api/places/${placeId}`)
}

export function getPlaceLogicalPhotos(
  placeId: number,
  params: { page?: number; pageSize?: number; favorite?: boolean } = {},
): Promise<LogicalPhotoPage> {
  const query = new URLSearchParams()
  if (params.page !== undefined) query.set('page', String(params.page))
  if (params.pageSize !== undefined) query.set('page_size', String(params.pageSize))
  if (params.favorite !== undefined) query.set('favorite', params.favorite ? 'true' : 'false')
  return apiFetch<LogicalPhotoPage>(`/api/places/${placeId}/logical-photos${querySuffix(query)}`)
}