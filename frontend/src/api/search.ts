import { apiFetch } from './client'
import type { PhotoListItem } from '../types/photo'

export interface SemanticResult {
  logical_photo_id: number
  score: number
  representative: PhotoListItem
}

export interface SemanticSearchResponse {
  query: string
  items: SemanticResult[]
  total: number
}

export interface EmbeddingJob {
  job_id: string
  status: 'queued' | 'running' | 'done' | 'failed'
  stage: string
  processed: number
  total: number
  errors: number
  error: string | null
}

export function semanticSearch(q: string, limit = 50): Promise<SemanticSearchResponse> {
  const query = new URLSearchParams({ q, limit: String(limit) })
  return apiFetch(`/api/search/semantic?${query.toString()}`)
}

export function similarPhotos(logicalPhotoId: number, limit = 24): Promise<{ items: SemanticResult[] }> {
  return apiFetch(`/api/logical-photos/${logicalPhotoId}/similar?limit=${limit}`)
}

export function buildEmbeddings(payload: { scope: 'missing' | 'all'; logical_photo_ids?: number[] }): Promise<{ job_id: string; status: string }> {
  return apiFetch('/api/embeddings/build', { method: 'POST', body: JSON.stringify(payload) })
}

export function getEmbeddingJob(jobId: string): Promise<EmbeddingJob> {
  return apiFetch(`/api/embeddings/jobs/${encodeURIComponent(jobId)}`)
}
