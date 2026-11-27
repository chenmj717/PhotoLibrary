import { apiFetch } from './client'

export interface AutoTagLabel {
  name: string
  prompt: string
}

export interface AutoTagStatus {
  runtime_available: boolean
  model_installed: boolean
  model_size_bytes: number
  model_dir: string
  labels: AutoTagLabel[]
  pending_suggestions: number
  processed_photos: number
}

export interface ModelDownloadJob {
  job_id: string
  status: 'queued' | 'running' | 'done' | 'failed'
  stage: string
  downloaded_bytes: number
  total_bytes: number
  file: string | null
  error: string | null
}

export interface AutoTagRunJob {
  job_id: string
  status: 'queued' | 'running' | 'done' | 'failed'
  stage: string
  scope: string
  threshold: number
  processed: number
  total: number
  suggestions: number
  errors: number
  error: string | null
}

export interface SuggestionSummary {
  name: string
  count: number
  avg_confidence: number
}

export function getAutoTagStatus(): Promise<AutoTagStatus> {
  return apiFetch('/api/auto-tagging/status')
}

export function startModelDownload(): Promise<{ job_id: string; status: string }> {
  return apiFetch('/api/auto-tagging/model/download', { method: 'POST' })
}

export function getModelDownloadJob(jobId: string): Promise<ModelDownloadJob> {
  return apiFetch(`/api/auto-tagging/model/jobs/${encodeURIComponent(jobId)}`)
}

export function startAutoTagRun(payload: {
  scope: 'unprocessed' | 'all' | 'selected'
  logical_photo_ids?: number[]
  threshold?: number
}): Promise<{ job_id: string; status: string }> {
  return apiFetch('/api/auto-tagging/run', { method: 'POST', body: JSON.stringify(payload) })
}

export function getAutoTagRunJob(jobId: string): Promise<AutoTagRunJob> {
  return apiFetch(`/api/auto-tagging/jobs/${encodeURIComponent(jobId)}`)
}

export function getAutoTagSuggestions(): Promise<{ items: SuggestionSummary[]; total: number; pending_photos: number }> {
  return apiFetch('/api/auto-tagging/suggestions')
}

export function acceptAutoTagSuggestions(payload: { names?: string[]; ids?: number[] }): Promise<{
  accepted: number
  tags_created: number
  photos_linked: number
}> {
  return apiFetch('/api/auto-tagging/suggestions/accept', { method: 'POST', body: JSON.stringify(payload) })
}

export function rejectAutoTagSuggestions(payload: { names?: string[]; ids?: number[] }): Promise<{ rejected: number }> {
  return apiFetch('/api/auto-tagging/suggestions/reject', { method: 'POST', body: JSON.stringify(payload) })
}
