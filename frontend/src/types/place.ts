export interface PlaceCover {
  logical_photo_id: number
  thumbnail_url: string
}

export interface Place {
  id: number
  name: string
  country: string | null
  region: string | null
  city: string | null
  district: string | null
  latitude: number | null
  longitude: number | null
  photo_count: number
  covers?: PlaceCover[]
}

export interface PlacePage {
  items: Place[]
  page: number
  page_size: number
  total: number
  pages: number
}
