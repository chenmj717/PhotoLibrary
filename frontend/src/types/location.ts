export interface LocationPlace {
  id: number
  name: string
  country: string | null
  region: string | null
  city: string | null
  district: string | null
  latitude: number | null
  longitude: number | null
}

export interface RawGps {
  latitude: number
  longitude: number
}

export interface LocationAssignment {
  place: LocationPlace
  source: string
  confidence: number
  confirmed: boolean
  manual_override: boolean
  layer: 'user' | 'auto'
  updated_at: string
}

export interface LogicalPhotoLocation {
  logical_photo_id: number
  raw: RawGps | null
  auto: LocationAssignment | null
  user: LocationAssignment | null
  effective: LocationAssignment | null
  cleared: boolean
}

export interface LocationCoverage {
  logical_photos: number
  photos: number
  photos_with_gps: number
  logical_photos_with_gps: number
  located_logical_photos: number
  without_location: number
  cleared_logical_photos: number
  suggested_unconfirmed: number
  manual_locations: number
  auto_locations: number
}

export interface AutoRunResult {
  geocoding_enabled: boolean
  geocoded: number
  geocoding_skipped: number
  suggested: number
  remaining_without_location: number
  notes: string
}
