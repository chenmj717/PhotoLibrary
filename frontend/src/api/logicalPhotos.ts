import { apiFetch } from './client'
import type { LogicalPhotoDetail, LogicalPhotoPage } from '../types/logicalPhoto'

export interface GetLogicalPhotosParams {
  page?: number
  pageSize?: number
  favorite?: boolean
  date?: string
  location?: 'missing' | 'located'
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
  if (params.date) query.set('date', params.date)
  if (params.location) query.set('location', params.location)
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