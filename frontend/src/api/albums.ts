import { apiFetch } from './client'
import type { AlbumItem, AlbumPage } from '../types/album'
import type { LogicalPhotoPage } from '../types/logicalPhoto'

function querySuffix(query: URLSearchParams): string {
  return query.size ? `?${query.toString()}` : ''
}

export function getAlbums(params: { page?: number; pageSize?: number } = {}): Promise<AlbumPage> {
  const query = new URLSearchParams()
  if (params.page !== undefined) query.set('page', String(params.page))
  if (params.pageSize !== undefined) query.set('page_size', String(params.pageSize))
  return apiFetch<AlbumPage>(`/api/albums${querySuffix(query)}`)
}

export function createAlbum(payload: { name: string; description?: string | null }): Promise<AlbumItem> {
  return apiFetch<AlbumItem>('/api/albums', { method: 'POST', body: JSON.stringify(payload) })
}

export function getAlbum(albumId: number): Promise<AlbumItem> {
  return apiFetch<AlbumItem>(`/api/albums/${albumId}`)
}

export function updateAlbum(
  albumId: number,
  payload: { name?: string; description?: string | null; cover_logical_photo_id?: number | null },
): Promise<AlbumItem> {
  return apiFetch<AlbumItem>(`/api/albums/${albumId}`, { method: 'PATCH', body: JSON.stringify(payload) })
}

export function deleteAlbum(albumId: number): Promise<{ deleted: boolean; id: number }> {
  return apiFetch(`/api/albums/${albumId}`, { method: 'DELETE' })
}

export function addAlbumPhotos(
  albumId: number,
  logicalPhotoIds: number[],
): Promise<{ added: number; already_present: number }> {
  return apiFetch(`/api/albums/${albumId}/photos`, {
    method: 'POST',
    body: JSON.stringify({ logical_photo_ids: logicalPhotoIds }),
  })
}

export function removeAlbumPhoto(
  albumId: number,
  logicalPhotoId: number,
): Promise<{ removed: boolean }> {
  return apiFetch(`/api/albums/${albumId}/photos/${logicalPhotoId}`, { method: 'DELETE' })
}

export function getAlbumPhotos(
  albumId: number,
  params: { page?: number; pageSize?: number } = {},
): Promise<LogicalPhotoPage> {
  const query = new URLSearchParams()
  if (params.page !== undefined) query.set('page', String(params.page))
  if (params.pageSize !== undefined) query.set('page_size', String(params.pageSize))
  return apiFetch<LogicalPhotoPage>(`/api/albums/${albumId}/logical-photos${querySuffix(query)}`)
}
