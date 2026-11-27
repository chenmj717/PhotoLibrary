export interface MapCover {
  logical_photo_id?: number
  place_id?: number
  thumbnail_url: string
}

export interface MapRegionPlace {
  place_id: number
  name: string
  city: string | null
  latitude: number | null
  longitude: number | null
  photo_count: number
  covers: MapCover[]
}

export interface MapRegion {
  key: string
  country: string | null
  region: string | null
  photo_count: number
  place_count: number
  latitude: number | null
  longitude: number | null
  covers: MapCover[]
  places: MapRegionPlace[]
}

export interface MapUnlocatedPlace {
  place_id: number
  name: string
  country: string | null
  region: string | null
  city: string | null
  photo_count: number
}

export interface MapRegionsResponse {
  regions: MapRegion[]
  unlocated: MapUnlocatedPlace[]
  totals: { regions: number; places: number; photos: number }
}
