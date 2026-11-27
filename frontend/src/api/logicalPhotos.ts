import { apiFetch } from './client'
import type { LogicalPhotoDetail, LogicalPhotoPage } from '../types/logicalPhoto'

export interface GetLogicalPhotosParams {
  page?: number
  pageSize?: number
  favorite?: boolean
  min_rating?: number
  date?: string
  date_from?: string
  date_to?: string
  location?: 'missing' | 'located'
  country?: string
  region?: string
  city?: string
  camera_model?: string
  media_kind?: 'raw' | 'video' | 'live' | 'image'
  q?: string
  year?: number
  month?: number
  tag_id?: number
}

export function getLogicalPhotos(params: GetLogicalPhotosParams = {}): Promise<LogicalPhotoPage> {
  const query = new URLSearchParams()
  if (params.page !== undefined) query.set('page', String(params.page))
  if (params.pageSize !== undefined) query.set('page_size', String(params.pageSize))
  if (params.favorite !== undefined) query.set('favorite', params.favorite ? 'true' : 'false')
  if (params.min_rating !== undefined) query.set('min_rating', String(params.min_rating))
  if (params.date) query.set('date', params.date)
  if (params.date_from) query.set('date_from', params.date_from)
  if (params.date_to) query.set('date_to', params.date_to)
  if (params.location) query.set('location', params.location)
  if (params.country) query.set('country', params.country)
  if (params.region) query.set('region', params.region)
  if (params.city) query.set('city', params.city)
  if (params.camera_model) query.set('camera_model', params.camera_model)
  if (params.media_kind) query.set('media_kind', params.media_kind)
  if (params.q) query.set('q', params.q)
  if (params.year !== undefined) query.set('year', String(params.year))
  if (params.month !== undefined) query.set('month', String(params.month))
  if (params.tag_id !== undefined) query.set('tag_id', String(params.tag_id))
  const suffix = query.size ? `?${query.toString()}` : ''
  return apiFetch<LogicalPhotoPage>(`/api/logical-photos${suffix}`)
}

export function getLogicalPhoto(logicalPhotoId: number): Promise<LogicalPhotoDetail> {
  return apiFetch<LogicalPhotoDetail>(`/api/logical-photos/${logicalPhotoId}`)
}

export function setLogicalPhotoFavorite(
  logicalPhotoId: number,
  favorite: boolean,
): Promise<{ logical_photo_id: number; favorite: boolean }> {
  return apiFetch(`/api/logical-photos/${logicalPhotoId}/favorite`, {
    method: 'PUT',
    body: JSON.stringify({ favorite }),
  })
}

export function setLogicalPhotoRating(
  logicalPhotoId: number,
  rating: number,
): Promise<{ logical_photo_id: number; rating: number }> {
  return apiFetch(`/api/logical-photos/${logicalPhotoId}/rating`, {
    method: 'PUT',
    body: JSON.stringify({ rating }),
  })
}

export interface CalendarMonth {
  month: number
  count: number
}

export interface CalendarYear {
  year: number
  count: number
  months: CalendarMonth[]
}

export interface LogicalPhotoCalendar {
  years: CalendarYear[]
  unknown: number
}

export function getLogicalPhotoCalendar(): Promise<LogicalPhotoCalendar> {
  return apiFetch('/api/logical-photos/calendar')
}