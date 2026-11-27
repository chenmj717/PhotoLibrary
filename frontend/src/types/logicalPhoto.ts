import type { PhotoDetail, PhotoListItem } from './photo'
import type { TagItem } from '../api/tags'

export type LogicalPhotoRepresentative = PhotoListItem

export interface LogicalPhotoListItem {
  id: number
  grouping_method: string
  member_count: number
  representative: LogicalPhotoRepresentative
  created_at: string
  updated_at: string
}

export interface LogicalPhotoPage {
  items: LogicalPhotoListItem[]
  page: number
  page_size: number
  total: number
  pages: number
}

export interface LogicalPhotoMember extends PhotoDetail {
  photo_id: number
  role: string
  match_method: string
  confidence: number
}

export interface LogicalPhotoDetail {
  id: number
  grouping_method: string
  representative_photo_id: number
  representative: LogicalPhotoRepresentative
  members: LogicalPhotoMember[]
  tags?: TagItem[]
  created_at: string
  updated_at: string
}