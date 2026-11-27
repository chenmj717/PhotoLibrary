import { apiFetch } from './client'
import type { MapRegionsResponse } from '../types/map'

export function getMapRegions(): Promise<MapRegionsResponse> {
  return apiFetch<MapRegionsResponse>('/api/map/regions')
}
