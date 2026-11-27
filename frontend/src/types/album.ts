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
