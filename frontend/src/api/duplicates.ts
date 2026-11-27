import { apiFetch } from './client'
import type { PhotoListItem } from '../types/photo'

export interface DuplicateItem {
  logical_photo_id: number
  representative: PhotoListItem
  file_name: string
  capture_time: string | null
}

export interface DuplicateGroup {
  group_id: string
  kind: 'exact' | 'similar'
  score: number
  items: DuplicateItem[]
}

export interface DuplicateResponse {
  items: DuplicateGroup[]
  total: number
  exact_groups: number
  similar_groups: number
}

export function getDuplicates(threshold = 0.96, limit = 50): Promise<DuplicateResponse> {
  return apiFetch(`/api/duplicates?threshold=${threshold}&limit=${limit}`)
}