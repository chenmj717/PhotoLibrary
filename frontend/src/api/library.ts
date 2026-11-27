import { apiFetch } from './client'

export interface ImportPreview {
  path: string
  exists: boolean
  is_directory: boolean
  media_files: number
  standard_images: number
  raw_images: number
  edited_media: number
  sidecars: number
  note: string
}

export interface ImportCounts {
  scanned_files: number
  media_assets: number
  new: number
  updated: number
  unchanged: number
  missing_marked: number
  metadata_errors: number
  scan_errors: number
  thumbnail_total: number
  thumbnail_generated: number
  thumbnail_skipped: number
  thumbnail_errors: number
  logical_photos: number
  members: number
  two_member_groups: number
  singletons: number
}

export interface ImportJob {
  job_id: string
  path: string
  status: 'queued' | 'running' | 'done' | 'failed'
  stage: 'queued' | 'scanning' | 'thumbnails' | 'grouping' | 'done' | 'failed'
  created_at: string
  finished_at: string | null
  counts: Partial<ImportCounts>
  error: string | null
}

export interface ImportJobList {
  items: ImportJob[]
}

export function previewImport(path: string): Promise<ImportPreview> {
  return apiFetch<ImportPreview>(`/api/library/import/preview?path=${encodeURIComponent(path)}`)
}

export function startImport(payload: {
  path: string
  generate_thumbnails?: boolean
  group?: boolean
}): Promise<{ job_id: string; status: string }> {
  return apiFetch('/api/library/import', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function getImportJob(jobId: string): Promise<ImportJob> {
  return apiFetch<ImportJob>(`/api/library/import/jobs/${encodeURIComponent(jobId)}`)
}
