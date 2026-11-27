export type MediaType =
  | 'STANDARD_IMAGE'
  | 'RAW_IMAGE'
  | 'SIDECAR'
  | 'EDITED_MEDIA'
  | 'VIDEO'
  | 'OTHER'

export interface PhotoListItem {
  id: number
  file_name: string
  extension: string
  media_type: MediaType
  capture_time: string | null
  width: number | null
  height: number | null
  camera_make: string | null
  camera_model: string | null
  focal_length: number | null
  aperture: number | null
  shutter_speed: number | null
  iso: number | null
  rating: number
  favorite: boolean
  is_missing: boolean
  thumbnail_url: string | null
  latitude: number | null
  longitude: number | null
  country: string | null
  region: string | null
  city: string | null
  district: string | null
  place_name: string | null
}

export interface PhotoDetail extends PhotoListItem {
  file_path: string
  file_size: number
  file_mtime_ns: number | null
  lens_model: string | null
  location_source: string | null
  created_at: string
  updated_at: string
  last_seen_at: string | null
}

export interface PhotoPage {
  items: PhotoListItem[]
  page: number
  page_size: number
  total: number
  pages: number
}