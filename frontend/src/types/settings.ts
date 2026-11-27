export interface SettingsCounts {
  photos: number
  logical_photos: number
  logical_photo_members: number
  places: number
  logical_photo_locations: number
  logical_photo_location_clears: number
  albums: number
  smart_albums?: number
  trips: number
}

export interface SettingsInfo {
  version: string
  database_path: string
  database_size_bytes: number
  thumbnail_dir: string
  counts: SettingsCounts
  geocoding: {
    enabled: boolean
    endpoint: string
    min_interval_seconds: number
  }
}
