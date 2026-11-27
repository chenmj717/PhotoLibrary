import { apiFetch } from './client'
import type { TimelineMemoriesResponse, TimelineSummary } from '../types/timeline'

export function getTimelineSummary(): Promise<TimelineSummary> {
  return apiFetch<TimelineSummary>('/api/timeline/summary')
}

export function getTimelineMemories(
  params: { month?: number; day?: number; windowDays?: number } = {},
): Promise<TimelineMemoriesResponse> {
  const query = new URLSearchParams()
  if (params.month !== undefined) query.set('month', String(params.month))
  if (params.day !== undefined) query.set('day', String(params.day))
  if (params.windowDays !== undefined) query.set('window_days', String(params.windowDays))
  const suffix = query.size ? `?${query.toString()}` : ''
  return apiFetch<TimelineMemoriesResponse>(`/api/timeline/memories${suffix}`)
}
