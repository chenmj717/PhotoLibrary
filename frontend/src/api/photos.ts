import { apiFetch, resolveApiUrl } from './client'
import type { PhotoDetail, PhotoPage } from '../types/photo'

export interface GetPhotosParams {
  page?: number
  pageSize?: number
  extension?: string
}

export function getPhotos(params: GetPhotosParams = {}): Promise<PhotoPage> {
  const query = new URLSearchParams()
  if (params.page !== undefined) query.set('page', String(params.page))
  if (params.pageSize !== undefined) query.set('page_size', String(params.pageSize))
  if (params.extension !== undefined) query.set('extension', params.extension)
  const suffix = query.size ? `?${query.toString()}` : ''
  return apiFetch<PhotoPage>(`/api/photos${suffix}`)
}

export function getPhoto(photoId: number): Promise<PhotoDetail> {
  return apiFetch<PhotoDetail>(`/api/photos/${photoId}`)
}

export function streamPhotoUrl(photoId: number): string {
  return resolveApiUrl(`/api/photos/${photoId}/file`)
}
