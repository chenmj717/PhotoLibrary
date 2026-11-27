import { apiFetch } from './client'
import type { SettingsInfo } from '../types/settings'

export function getSettings(): Promise<SettingsInfo> {
  return apiFetch<SettingsInfo>('/api/settings')
}
