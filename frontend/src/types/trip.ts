import type { LogicalPhotoListItem } from './logicalPhoto'

export interface TripItem {
  id: number
  name: string
  description: string | null
  start_date: string | null
  end_date: string | null
  photo_count: number
  cover: LogicalPhotoListItem | null
  created_at: string
  updated_at: string
}

export interface TripPage {
  items: TripItem[]
  page: number
  page_size: number
  total: number
  pages: number
}
