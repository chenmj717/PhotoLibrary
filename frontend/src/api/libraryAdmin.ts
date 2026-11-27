import { apiFetch } from './client'

export interface LibrarySettings {
  library_root: string | null
  exists: boolean
  is_directory: boolean
  photo_count: number
  remapped?: number
  previous_root?: string | null
}

export interface OrganizeDateCount {
  date: string
  count: number
}

export interface OrganizeSample {
  source_path: string
  destination_path: string
  date: string | null
}

export interface OrganizePreview {
  source: string
  target: string
  scope: 'source' | 'loose'
  total: number
  dated: number
  undated: number
  conflicts: number
  already_in_place: number
  by_date: OrganizeDateCount[]
  sample: OrganizeSample[]
}

export interface OrganizeResult {
  planned: number
  organized: number
  copied: number
  moved: number
  undated: number
  skipped_conflict: number
  already_in_place: number
  errors: number
  manifest_path: string | null
  synced?: Record<string, number>
}

export interface OrganizeJob {
  job_id: string
  status: 'queued' | 'running' | 'done' | 'failed'
  stage: string
  source: string
  target: string
  mode: 'copy' | 'move'
  counts: Record<string, number>
  result: OrganizeResult | null
  error: string | null
  created_at: string
  finished_at: string | null
}

export function getLibrarySettings(): Promise<LibrarySettings> {
  return apiFetch('/api/library/settings')
}

export function updateLibrarySettings(payload: {
  library_root: string
  remap_existing?: boolean
}): Promise<LibrarySettings> {
  return apiFetch('/api/library/settings', {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

export function previewOrganize(payload: {
  source_path?: string
  scope?: 'source' | 'loose'
  library_root?: string
}): Promise<OrganizePreview> {
  return apiFetch('/api/library/organize/preview', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function startOrganize(payload: {
  source_path?: string
  scope?: 'source' | 'loose'
  mode: 'copy' | 'move'
  library_root?: string
}): Promise<{ job_id: string; status: string }> {
  return apiFetch('/api/library/organize', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function getOrganizeJob(jobId: string): Promise<OrganizeJob> {
  return apiFetch(`/api/library/organize/jobs/${encodeURIComponent(jobId)}`)
}

export interface BackupItem {
  name: string
  path: string
  size_bytes: number
  created_at: string
}

export interface BackupList {
  items: BackupItem[]
}

export function getBackups(limit = 10): Promise<BackupList> {
  return apiFetch(`/api/library/backups?limit=${limit}`)
}

export function createBackup(reason = 'manual'): Promise<BackupItem> {
  return apiFetch('/api/library/backups', {
    method: 'POST',
    body: JSON.stringify({ reason }),
  })
}

export function restoreBackup(name: string): Promise<{ restored: boolean; safety_backup: string | null }> {
  return apiFetch(`/api/library/backups/${encodeURIComponent(name)}/restore`, {
    method: 'POST',
  })
}

export interface MissingSummary {
  missing_photos: number
  missing_logical_photos: number
}

export function getMissingSummary(): Promise<MissingSummary> {
  return apiFetch('/api/library/missing')
}

export function purgeMissingPhotos(): Promise<{ purged_photos: number; purged_logical_photos: number }> {
  return apiFetch('/api/library/missing/purge', { method: 'POST' })
}
