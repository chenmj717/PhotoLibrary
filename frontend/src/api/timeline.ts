import { apiFetch } from './client'
import type { TimelineSummary } from '../types/timeline'

export function getTimelineSummary(): Promise<TimelineSummary> {
  return apiFetch<TimelineSummary>('/api/timeline/summary')
}
