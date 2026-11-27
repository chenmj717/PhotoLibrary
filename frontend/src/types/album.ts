import type { LogicalPhotoListItem } from './logicalPhoto'

export interface AlbumItem {
  id: number
  name: string
  description: string | null
  photo_count: number
  cover: LogicalPhotoListItem | null
  created_at: string
  updated_at: string
}

export interface AlbumPage {
  items: AlbumItem[]
  page: number
  page_size: number
  total: number
  pages: number
}

export type MediaKindRule = 'raw' | 'video' | 'live' | 'image'

export interface SmartAlbumRules {
  q?: string | null
  favorite?: boolean | null
  min_rating?: number | null
  place_id?: number | null
  country?: string | null
  region?: string | null
  city?: string | null
  tag_id?: number | null
  year?: number | null
  month?: number | null
  date_from?: string | null
  date_to?: string | null
  camera_model?: string | null
  media_kind?: MediaKindRule | null
  location?: 'missing' | 'located' | null
}

export interface SmartAlbumItem {
  id: number
  name: string
  description: string | null
  rules: SmartAlbumRules
  photo_count: number
  cover: LogicalPhotoListItem | null
  created_at: string
  updated_at: string
}

export interface SmartAlbumPreview {
  photo_count: number
  sample: LogicalPhotoListItem[]
}
