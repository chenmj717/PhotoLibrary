import { apiFetch } from './client'

export interface TagItem {
  id: number
  name: string
  photo_count: number
  created_at: string
}

export interface TagList {
  items: TagItem[]
  total: number
}

export function getTags(params: { q?: string; sort?: 'name' | 'count'; limit?: number } = {}): Promise<TagList> {
  const query = new URLSearchParams()
  if (params.q) query.set('q', params.q)
  if (params.sort) query.set('sort', params.sort)
  if (params.limit !== undefined) query.set('limit', String(params.limit))
  const suffix = query.toString()
  return apiFetch(`/api/tags${suffix ? '?' + suffix : ''}`)
}

export function createTag(name: string): Promise<{ tag: TagItem; created: boolean }> {
  return apiFetch('/api/tags', { method: 'POST', body: JSON.stringify({ name }) })
}

export function renameTag(tagId: number, name: string): Promise<TagItem> {
  return apiFetch(`/api/tags/${tagId}`, { method: 'PATCH', body: JSON.stringify({ name }) })
}

export function deleteTag(tagId: number): Promise<{ deleted: boolean; unlinked: number }> {
  return apiFetch(`/api/tags/${tagId}`, { method: 'DELETE' })
}

export function addTagsToPhotos(payload: {
  logical_photo_ids: number[]
  tag_id?: number
  name?: string
}): Promise<{ tag: TagItem; added: number; already: number; missing_ids: number[] }> {
  return apiFetch('/api/logical-photos/tags', { method: 'POST', body: JSON.stringify(payload) })
}

export function removeTagFromPhotos(payload: {
  logical_photo_ids: number[]
  tag_id: number
}): Promise<{ removed: number; missing_ids: number[] }> {
  return apiFetch('/api/logical-photos/tags/remove', { method: 'POST', body: JSON.stringify(payload) })
}

export function getLogicalPhotoTags(logicalPhotoId: number): Promise<{ items: TagItem[] }> {
  return apiFetch(`/api/logical-photos/${logicalPhotoId}/tags`)
}
