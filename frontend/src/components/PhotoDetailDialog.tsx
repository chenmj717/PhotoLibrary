import { useCallback, useEffect, useRef, useState } from 'react'
import {
  getLogicalPhoto,
  setLogicalPhotoFavorite,
  setLogicalPhotoRating,
} from '../api/logicalPhotos'
import { clearLocationsBatch, getLogicalPhotoLocation } from '../api/location'
import { updatePlaceMemory } from '../api/placeMemory'
import { AssignPlaceDialog } from './AssignPlaceDialog'
import { addTagsToPhotos, getLogicalPhotoTags, getTags, removeTagFromPhotos } from '../api/tags'
import type { TagItem } from '../api/tags'
import { resolveApiUrl } from '../api/client'
import { streamPhotoUrl } from '../api/photos'
import type { LogicalPhotoDetail, LogicalPhotoMember } from '../types/logicalPhoto'
import type { LogicalPhotoLocation } from '../types/location'

interface PhotoDetailDialogProps {
  logicalPhotoId: number
  dayKey?: string
  onClose: () => void
  onFavoriteChanged?: (logicalPhotoId: number, favorite: boolean) => void
  onLocationChanged?: () => void
  onPrev?: () => void
  onNext?: () => void
  positionLabel?: string
}

function readableRole(member: LogicalPhotoMember): string {
  if (member.role === 'raw_original') return 'RAW 原件'
  if (member.role === 'edited_media') return '编辑媒体'
  if (member.role === 'standard_image') {
    return ['.jpg', '.jpeg'].includes(member.extension.toLowerCase())
      ? 'JPEG · 标准'
      : '标准图像'
  }
  return '照片版本'
}

function formatCaptureTime(value: string | null): string | null {
  return value ? value.slice(0, 19).replace('T', ' ') : null
}

function formatShutterSpeed(seconds: number | null): string | null {
  if (seconds === null || !Number.isFinite(seconds) || seconds <= 0) return null
  if (seconds < 1) {
    const denominator = Math.round(1 / seconds)
    if (denominator >= 2 && Math.abs(1 / denominator - seconds) / seconds < 0.03) {
      return `1/${denominator} s`
    }
  }
  return `${Number(seconds.toFixed(3))} s`
}

function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '未知大小'
  const units = ['bytes', 'KB', 'MB', 'GB']
  let value = bytes
  let unitIndex = 0
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024
    unitIndex += 1
  }
  return unitIndex === 0 ? `${value} 字节` : `${value.toFixed(1)} ${units[unitIndex]}`
}

function exifRows(member: LogicalPhotoMember): { label: string; value: string }[] {
  const rows: { label: string; value: string }[] = []
  const add = (label: string, value: string | null) => {
    if (value) rows.push({ label, value })
  }

  add('拍摄时间', formatCaptureTime(member.capture_time))
  add('相机', [member.camera_make, member.camera_model].filter(Boolean).join(' ') || null)
  add('镜头', member.lens_model)
  add('焦距', member.focal_length !== null && member.focal_length > 0
    ? `${Number(member.focal_length.toFixed(1))} mm` : null)
  add('光圈', member.aperture !== null && member.aperture > 0
    ? `f/${Number(member.aperture.toFixed(1))}` : null)
  add('快门', formatShutterSpeed(member.shutter_speed))
  add('ISO', member.iso !== null && member.iso > 0 ? `ISO ${member.iso}` : null)
  add('尺寸', member.width !== null && member.height !== null
    && member.width > 0 && member.height > 0 ? `${member.width} × ${member.height}` : null)
  return rows
}

function formatLocationPlace(place: {
  name: string
  district: string | null
  city: string | null
  region: string | null
  country: string | null
}): string {
  const levels = [place.name, place.district, place.city, place.region, place.country]
    .filter((value): value is string => Boolean(value))
    .filter((value, index, values) => values.indexOf(value) === index)
  return levels.join(' · ')
}

function previewUrl(path: string | null): string | null {
  if (!path) return null
  try {
    return resolveApiUrl(path)
  } catch {
    return null
  }
}

export function PhotoDetailDialog({
  logicalPhotoId,
  dayKey,
  onClose,
  onFavoriteChanged,
  onLocationChanged,
  onPrev,
  onNext,
  positionLabel,
}: PhotoDetailDialogProps) {
  const [detail, setDetail] = useState<LogicalPhotoDetail | null>(null)
  const [selectedPhotoId, setSelectedPhotoId] = useState<number | null>(null)
  const [failedPreviewPhotoId, setFailedPreviewPhotoId] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [location, setLocation] = useState<LogicalPhotoLocation | null>(null)
  const [dayCoverSaved, setDayCoverSaved] = useState<string | null>(null)
  const [locationFailed, setLocationFailed] = useState(false)
  const [favorite, setFavorite] = useState<boolean | null>(null)
  const [rating, setRating] = useState<number | null>(null)
  const [savingPreference, setSavingPreference] = useState(false)
  const [preferenceError, setPreferenceError] = useState<string | null>(null)
  const [tags, setTags] = useState<TagItem[]>([])
  const [tagSuggestions, setTagSuggestions] = useState<TagItem[]>([])
  const [tagInput, setTagInput] = useState('')
  const [tagBusy, setTagBusy] = useState(false)
  const [tagError, setTagError] = useState<string | null>(null)
  const [showMotion, setShowMotion] = useState(false)
  const [showAssignPlace, setShowAssignPlace] = useState(false)
  const [locationBusy, setLocationBusy] = useState(false)
  const [locationMessage, setLocationMessage] = useState<string | null>(null)
  const [iconicBusy, setIconicBusy] = useState(false)
  const requestSequence = useRef(0)
  const closeButton = useRef<HTMLButtonElement>(null)

  const loadDetail = useCallback(async () => {
    const sequence = ++requestSequence.current
    setLoading(true)
    setError(null)
    setDetail(null)
    try {
      const loaded = await getLogicalPhoto(logicalPhotoId)
      if (sequence !== requestSequence.current) return
      if (!loaded.members.some((member) => member.photo_id === loaded.representative_photo_id)) {
        throw new Error('代表版本缺失')
      }
      setDetail(loaded)
      setSelectedPhotoId(loaded.representative_photo_id)
      setFailedPreviewPhotoId(null)
      setFavorite(loaded.representative.favorite)
      setRating(loaded.representative.rating)
      setTags(loaded.tags ?? [])
    } catch (caught: unknown) {
      if (sequence === requestSequence.current) {
        setError(caught instanceof Error ? caught.message : '未知接口错误')
      }
    } finally {
      if (sequence === requestSequence.current) setLoading(false)
    }
  }, [logicalPhotoId])

  useEffect(() => {
    void loadDetail()
    return () => { requestSequence.current += 1 }
  }, [loadDetail])

  const loadLocation = useCallback(async () => {
    setLocationFailed(false)
    try {
      setLocation(await getLogicalPhotoLocation(logicalPhotoId))
    } catch {
      setLocationFailed(true)
    }
  }, [logicalPhotoId])

  useEffect(() => {
    setLocation(null)
    void loadLocation()
  }, [loadLocation])

  const setAsPlaceIconic = async () => {
    if (iconicBusy || !location?.effective) return
    setIconicBusy(true)
    setLocationMessage(null)
    try {
      await updatePlaceMemory(location.effective.place.id, { cover_logical_photo_id: logicalPhotoId })
      setLocationMessage('已设为「' + location.effective.place.name + '」的地图标志图')
    } catch (caught: unknown) {
      setLocationMessage(caught instanceof Error ? caught.message : '设置失败')
    } finally {
      setIconicBusy(false)
    }
  }

  const clearLocation = async () => {
    if (locationBusy) return
    if (!window.confirm('确定清除这张照片的地点吗？')) return
    setLocationBusy(true)
    setLocationMessage(null)
    try {
      await clearLocationsBatch([logicalPhotoId])
      setLocationMessage('已清除地点')
      await loadLocation()
      onLocationChanged?.()
    } catch (caught: unknown) {
      setLocationMessage(caught instanceof Error ? caught.message : '清除失败')
    } finally {
      setLocationBusy(false)
    }
  }

  useEffect(() => {
    getTags({ sort: 'count' }).then((result) => setTagSuggestions(result.items)).catch(() => {})
  }, [])

  const refreshTags = async () => {
    const result = await getLogicalPhotoTags(logicalPhotoId)
    setTags(result.items)
  }

  const addTag = async () => {
    const value = tagInput.trim()
    if (!value || tagBusy) return
    setTagBusy(true)
    setTagError(null)
    try {
      await addTagsToPhotos({ logical_photo_ids: [logicalPhotoId], name: value })
      setTagInput('')
      await refreshTags()
      const list = await getTags({ sort: 'count' })
      setTagSuggestions(list.items)
    } catch (caught: unknown) {
      setTagError(caught instanceof Error ? caught.message : '未知接口错误')
    } finally {
      setTagBusy(false)
    }
  }

  const removeTag = async (tag: TagItem) => {
    if (tagBusy) return
    setTagBusy(true)
    setTagError(null)
    try {
      await removeTagFromPhotos({ logical_photo_ids: [logicalPhotoId], tag_id: tag.id })
      await refreshTags()
      const list = await getTags({ sort: 'count' })
      setTagSuggestions(list.items)
    } catch (caught: unknown) {
      setTagError(caught instanceof Error ? caught.message : '未知接口错误')
    } finally {
      setTagBusy(false)
    }
  }

  useEffect(() => {
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    closeButton.current?.focus()
    return () => {
      document.body.style.overflow = previousOverflow
      previousFocus?.focus({ preventScroll: true })
    }
  }, [])

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null
      const typing = target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
        return
      }
      if (!typing && event.key === 'ArrowLeft' && onPrev) {
        event.preventDefault()
        onPrev()
      } else if (!typing && event.key === 'ArrowRight' && onNext) {
        event.preventDefault()
        onNext()
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [onClose, onPrev, onNext])

  const changeFavorite = async () => {
    if (favorite === null || savingPreference) return
    const next = !favorite
    setSavingPreference(true)
    setPreferenceError(null)
    setFavorite(next)
    onFavoriteChanged?.(logicalPhotoId, next)
    try {
      await setLogicalPhotoFavorite(logicalPhotoId, next)
    } catch (caught: unknown) {
      setFavorite(!next)
      onFavoriteChanged?.(logicalPhotoId, !next)
      setPreferenceError(caught instanceof Error ? caught.message : '无法更新收藏')
    } finally {
      setSavingPreference(false)
    }
  }

  const changeRating = async (nextRating: number) => {
    if (rating === null || savingPreference) return
    const previous = rating
    setSavingPreference(true)
    setPreferenceError(null)
    setRating(nextRating)
    try {
      await setLogicalPhotoRating(logicalPhotoId, nextRating)
    } catch (caught: unknown) {
      setRating(previous)
      setPreferenceError(caught instanceof Error ? caught.message : '无法更新评分')
    } finally {
      setSavingPreference(false)
    }
  }

  const selectedMember = detail?.members.find((member) => member.photo_id === selectedPhotoId)
  const displayableExtensions = ['jpg', 'jpeg', 'png', 'webp', 'gif', 'avif', 'bmp']
  const selectedIsDisplayable = selectedMember ? displayableExtensions.includes(selectedMember.extension.toLowerCase().replace('.', '')) : false
  const selectedPreviewUrl = selectedMember
    ? (selectedIsDisplayable ? streamPhotoUrl(selectedMember.photo_id) : previewUrl(selectedMember.thumbnail_url))
    : null
  const videoMember = detail?.members.find(
    (member) => member.media_type === 'VIDEO' || ['mp4', 'mov', 'm4v', 'webm', 'avi', 'mkv'].includes(member.extension.toLowerCase().replace('.', '')),
  ) ?? null
  const isVideo = detail?.representative.media_type === 'VIDEO'
  const isLivePhoto = Boolean(videoMember) && !isVideo
  const motionMember = isVideo ? selectedMember : videoMember
  const showVideo = Boolean(motionMember) && (isVideo || showMotion)
  const rows = selectedMember ? exifRows(selectedMember) : []

  return (
    <div
      className="detail-backdrop"
      onClick={(event) => { if (event.target === event.currentTarget) onClose() }}
    >
      <section className="detail-dialog detail-dialog-workbench" role="dialog" aria-modal="true" aria-labelledby="photo-detail-title">
        <header className="detail-header">
          <div className="detail-header-title">
            <h2 id="photo-detail-title">{detail?.representative.file_name ?? '照片详情'}</h2>
            {isLivePhoto && <span className="detail-live-badge">LIVE</span>}
            {isVideo && <span className="detail-live-badge">视频</span>}
            {positionLabel && <span className="detail-pos-badge">{positionLabel}</span>}
          </div>
          <div className="detail-header-actions">
            {(onPrev || onNext) && (
              <div className="detail-step-nav" role="group" aria-label="切换前后照片">
                <button type="button" className="detail-nav-btn" onClick={onPrev} disabled={!onPrev} title="上一张 (←)" aria-label="上一张照片">←</button>
                <button type="button" className="detail-nav-btn" onClick={onNext} disabled={!onNext} title="下一张 (→)" aria-label="下一张照片">→</button>
              </div>
            )}
            <button ref={closeButton} type="button" className="detail-close" onClick={onClose} aria-label="关闭照片详情">关闭</button>
          </div>
        </header>

        {loading && <p className="detail-message" role="status">正在加载照片…</p>}

        {!loading && (error || (detail && !selectedMember)) && (
          <div className="detail-message detail-error" role="alert">
            <h3>无法加载照片详情</h3>
            <p>{error ?? '所选版本不可用'}</p>
            <button type="button" onClick={() => void loadDetail()}>重试</button>
          </div>
        )}

        {!loading && detail && selectedMember && (
          <div className="detail-workbench">
            <div className="detail-preview">
              {onPrev && (
                <button type="button" className="detail-stage-arrow detail-stage-prev" onClick={onPrev} aria-label="上一张照片" title="上一张 (←)">‹</button>
              )}
              {showVideo && motionMember ? (
                <video
                  key={motionMember.photo_id}
                  className="detail-video"
                  controls
                  autoPlay
                  loop
                  playsInline
                  poster={previewUrl(detail.representative.thumbnail_url) ?? undefined}
                  src={streamPhotoUrl(motionMember.photo_id)}
                >
                  当前浏览器无法播放这个视频。
                </video>
              ) : !selectedPreviewUrl || failedPreviewPhotoId === selectedMember.photo_id ? (
                <p>预览不可用</p>
              ) : (
                <div className="detail-preview-frame">
                  <img
                    key={selectedMember.photo_id}
                    src={selectedPreviewUrl}
                    alt={selectedMember.file_name}
                    onError={() => setFailedPreviewPhotoId(selectedMember.photo_id)}
                  />
                  {(isVideo || isLivePhoto) && (
                    <button
                      type="button"
                      className="detail-play-button"
                      onClick={() => setShowMotion(true)}
                      aria-label={isLivePhoto ? '播放 Live 照片' : '播放视频'}
                    >
                      <span aria-hidden="true">▶</span>
                      {isLivePhoto ? '播放 Live' : '播放视频'}
                    </button>
                  )}
                </div>
              )}
              {showVideo && !isVideo && (
                <button type="button" className="detail-motion-stop" onClick={() => setShowMotion(false)}>
                  只看照片
                </button>
              )}
              {onNext && (
                <button type="button" className="detail-stage-arrow detail-stage-next" onClick={onNext} aria-label="下一张照片" title="下一张 (→)">›</button>
              )}
            </div>

            <div className="detail-columns">
              <div className="detail-info">
                <h3>照片信息</h3>
                {rows.length > 0 && (
                  <dl className="detail-facts">
                    {rows.map((row) => (
                      <div key={row.label}><dt>{row.label}</dt><dd>{row.value}</dd></div>
                    ))}
                  </dl>
                )}
                <div className="detail-preferences">
                  <h4>收藏与评分</h4>
                  <div className="detail-preference-row">
                    <button
                      type="button"
                      className={`favorite-toggle${favorite ? ' favorite-toggle-active' : ''}`}
                      onClick={() => void changeFavorite()}
                      disabled={savingPreference || favorite === null}
                      aria-pressed={favorite === true}
                    >
                      {favorite ? '♥ 已收藏' : '♡ 收藏'}
                    </button>
                    <div className="rating-stars" role="group" aria-label="评分">
                      {[1, 2, 3, 4, 5].map((star) => (
                        <button
                          key={star}
                          type="button"
                          className={`rating-star${(rating ?? 0) >= star ? ' rating-star-active' : ''}`}
                          onClick={() => void changeRating(star)}
                          disabled={savingPreference || rating === null}
                          aria-label={`设为 ${star} 星`}
                        >
                          ★
                        </button>
                      ))}
                      {(rating ?? 0) > 0 && (
                        <button
                          type="button"
                          className="rating-clear"
                          onClick={() => void changeRating(0)}
                          disabled={savingPreference}
                        >
                          清除
                        </button>
                      )}
                    </div>
                  </div>
                  {preferenceError && <p className="detail-preference-error">{preferenceError}</p>}
                </div>

                {dayKey && detail && (
                  <div className="detail-day-cover">
                    <button type="button" className="button-secondary" onClick={() => {
                      const thumbnail = detail.representative.thumbnail_url
                      if (!thumbnail) return
                      const payload = { logical_photo_id: logicalPhotoId, thumbnail_url: thumbnail }
                      localStorage.setItem('photolibrary.day-cover.' + dayKey, JSON.stringify(payload))
                      window.dispatchEvent(new CustomEvent('photolibrary:day-cover', { detail: { dayKey, ...payload } }))
                      setDayCoverSaved('已设为 ' + dayKey + ' 的代表照片')
                    }}>设为当天代表图</button>
                    <span className="settings-note">{dayCoverSaved || '把当前照片设为 ' + dayKey + ' 的代表照片'}</span>
                  </div>
                )}

                <div className="detail-location">
                  <div className="detail-location-head">
                    <h4>地点</h4>
                    {location && (
                      <div className="detail-location-actions">
                        <button type="button" className="button-secondary" onClick={() => setShowAssignPlace(true)}>
                          {location.effective ? "修改地点" : "分配地点"}
                        </button>
                        {location.effective && (
                          <button type="button" className="button-secondary" onClick={() => void setAsPlaceIconic()} disabled={iconicBusy}>
                            {iconicBusy ? '设置中…' : '设为地点标志图'}
                          </button>
                        )}
                        {location.effective && (
                          <button type="button" className="button-secondary" onClick={() => void clearLocation()} disabled={locationBusy}>
                            {locationBusy ? "正在清除…" : "清除地点"}
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                  {locationFailed ? (
                    <p>地点不可用</p>
                  ) : location === null ? (
                    <p>正在加载地点…</p>
                  ) : (
                    <>
                      {location.effective ? (
                        <p>
                          {formatLocationPlace(location.effective.place)}
                          <span className={`location-badge location-${location.effective.layer}`}>
                            {location.effective.layer === 'user'
                              ? location.effective.manual_override ? '手工' : '已确认'
                              : '自动建议'}
                          </span>
                        </p>
                      ) : location.cleared ? (
                        <p>地点已清除</p>
                      ) : (
                        <p>未设置地点</p>
                      )}
                      {location.raw && (
                        <small className="detail-coordinates">
                          GPS {location.raw.latitude.toFixed(5)}, {location.raw.longitude.toFixed(5)}
                        </small>
                      )}
                      {locationMessage && <p className="settings-note" role="status">{locationMessage}</p>}
                    </>
                  )}
                </div>
                <div className="detail-tags">
                <h4>标签</h4>
                <div className="tag-chip-list">
                  {tags.length === 0 && <span className="settings-note">还没有标签</span>}
                  {tags.map((tag) => (
                    <span className="tag-chip" key={tag.id}>
                      # {tag.name}
                      <button type="button" aria-label={'移除标签 ' + tag.name} onClick={() => void removeTag(tag)} disabled={tagBusy}>×</button>
                    </span>
                  ))}
                </div>
                <div className="tag-add-row">
                  <input
                    value={tagInput}
                    onChange={(event) => setTagInput(event.target.value)}
                    onKeyDown={(event) => { if (event.key === 'Enter') void addTag() }}
                    placeholder="添加标签，例如：旅行精选"
                    list="detail-tag-suggestions"
                    maxLength={40}
                    disabled={tagBusy}
                  />
                  <button type="button" className="button-secondary" onClick={() => void addTag()} disabled={tagBusy || !tagInput.trim()}>
                    {tagBusy ? '处理中…' : '添加'}
                  </button>
                </div>
                <datalist id="detail-tag-suggestions">
                  {tagSuggestions.map((tag) => (
                    <option key={tag.id} value={tag.name}>{tag.photo_count} 张照片</option>
                  ))}
                </datalist>
                {tagError && <p className="detail-preference-error" role="alert">{tagError}</p>}
              </div>

              <div className="detail-file">
                  <h4>文件</h4>
                  <p>{selectedMember.file_name} · {selectedMember.extension.toUpperCase()} · {formatFileSize(selectedMember.file_size)}</p>
                  <small>{selectedMember.file_path}</small>
                </div>
              </div>

              <div className="detail-versions">
                <h3>版本</h3>
                <div className="version-options">
                  {detail.members.map((member) => (
                    <button
                      key={member.photo_id}
                      type="button"
                      className={`version-option${member.photo_id === selectedMember.photo_id ? ' version-selected' : ''}`}
                      data-version-photo-id={member.photo_id}
                      aria-pressed={member.photo_id === selectedMember.photo_id}
                      onClick={() => setSelectedPhotoId(member.photo_id)}
                    >
                      <span className="version-role">{readableRole(member)}</span>
                      <span className="version-name">{member.file_name}</span>
                      <span className="version-meta">
                        {member.extension.toUpperCase()}
                        {member.photo_id === detail.representative_photo_id && <span className="representative-label">代表版本</span>}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}
      </section>
      {showAssignPlace && (
        <AssignPlaceDialog
          logicalPhotoIds={[logicalPhotoId]}
          selectedPhotos={[{ id: logicalPhotoId, capture_time: detail?.representative.capture_time ?? null }]}
          onClose={() => setShowAssignPlace(false)}
          onApplied={(message) => {
            setShowAssignPlace(false)
            setLocationMessage(message)
            void loadLocation()
            onLocationChanged?.()
          }}
        />
      )}
    </div>
  )
}