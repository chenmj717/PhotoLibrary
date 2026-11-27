import { apiFetch } from './client'
import type { AutoRunResult, LocationCoverage, LogicalPhotoLocation } from '../types/location'

export function getLogicalPhotoLocation(
  logicalPhotoId: number,
): Promise<LogicalPhotoLocation> {
  return apiFetch<LogicalPhotoLocation>(`/api/logical-photos/${logicalPhotoId}/location`)
}

const BATCH_LIMIT = 200

function uniqueValidIds(ids: number[]): number[] {
  return Array.from(new Set(ids.filter((id) => Number.isInteger(id) && id > 0)))
}

function chunkIds(ids: number[]): number[][] {
  const chunks: number[][] = []
  for (let index = 0; index < ids.length; index += BATCH_LIMIT) {
    chunks.push(ids.slice(index, index + BATCH_LIMIT))
  }
  return chunks
}

export async function assignLocationsBatch(
  logicalPhotoIds: number[],
  placeId: number,
): Promise<{ place: { id: number; name: string }; updated: number; unchanged: number }> {
  const ids = uniqueValidIds(logicalPhotoIds)
  if (ids.length === 0) throw new Error('没有可分配的有效照片')
  let updated = 0
  let unchanged = 0
  let place = { id: placeId, name: '' }
  for (const chunk of chunkIds(ids)) {
    const result = await apiFetch<{ place: { id: number; name: string }; updated: number; unchanged: number }>(
      '/api/logical-photos/location-batch',
      { method: 'POST', body: JSON.stringify({ logical_photo_ids: chunk, place_id: placeId }) },
    )
    place = result.place
    updated += result.updated
    unchanged += result.unchanged
  }
  return { place, updated, unchanged }
}

export async function clearLocationsBatch(
  logicalPhotoIds: number[],
): Promise<{ cleared: number; unchanged: number }> {
  const ids = uniqueValidIds(logicalPhotoIds)
  if (ids.length === 0) throw new Error('没有可清理的有效照片')
  let cleared = 0
  let unchanged = 0
  for (const chunk of chunkIds(ids)) {
    const result = await apiFetch<{ cleared: number; unchanged: number }>(
      '/api/logical-photos/location-batch-clear',
      { method: 'POST', body: JSON.stringify({ logical_photo_ids: chunk }) },
    )
    cleared += result.cleared
    unchanged += result.unchanged
  }
  return { cleared, unchanged }
}

export async function confirmLocationsBatch(logicalPhotoIds: number[]): Promise<{
  confirmed: number
  unchanged: number
  skipped_manual: number
  skipped_no_assignment: number
}> {
  const ids = uniqueValidIds(logicalPhotoIds)
  if (ids.length === 0) throw new Error('没有可确认的有效照片')
  let confirmed = 0
  let unchanged = 0
  let skippedManual = 0
  let skippedNoAssignment = 0
  for (const chunk of chunkIds(ids)) {
    const result = await apiFetch<{
      confirmed: number
      unchanged: number
      skipped_manual: number
      skipped_no_assignment: number
    }>('/api/logical-photos/location-batch-confirm', {
      method: 'POST',
      body: JSON.stringify({ logical_photo_ids: chunk }),
    })
    confirmed += result.confirmed
    unchanged += result.unchanged
    skippedManual += result.skipped_manual
    skippedNoAssignment += result.skipped_no_assignment
  }
  return { confirmed, unchanged, skipped_manual: skippedManual, skipped_no_assignment: skippedNoAssignment }
}

export function getLocationCoverage(): Promise<LocationCoverage> {
  return apiFetch<LocationCoverage>('/api/locations/coverage')
}

export function runLocationRecognition(limit = 50): Promise<AutoRunResult> {
  return apiFetch<AutoRunResult>('/api/locations/auto-run', {
    method: 'POST',
    body: JSON.stringify({ limit }),
  })
}