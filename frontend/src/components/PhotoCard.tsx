import { useState } from 'react'
import type { ReactNode } from 'react'
import { resolveApiUrl } from '../api/client'
import type { PhotoListItem } from '../types/photo'

interface PhotoCardProps {
  photo: PhotoListItem
  logicalPhotoId?: number
  memberCount?: number
  eager?: boolean
  onOpen?: () => void
  favorite?: boolean
  onToggleFavorite?: () => void
  selectable?: boolean
  selected?: boolean
  onToggleSelect?: () => void
  searchQuery?: string
}

function Highlight({ text, query }: { text: string; query?: string }) {
  if (!query) return <>{text}</>
  const lowerText = text.toLowerCase()
  const lowerQuery = query.toLowerCase()
  if (!lowerQuery) return <>{text}</>
  const parts: ReactNode[] = []
  let start = 0
  let index = lowerText.indexOf(lowerQuery)
  while (index !== -1) {
    if (index > start) parts.push(text.slice(start, index))
    parts.push(
      <mark className="search-hit" key={index}>
        {text.slice(index, index + query.length)}
      </mark>,
    )
    start = index + query.length
    index = lowerText.indexOf(lowerQuery, start)
  }
  if (start < text.length) parts.push(text.slice(start))
  return <>{parts}</>
}

function getPreviewUrl(path: string | null): string | null {
  if (!path) return null
  try {
    return resolveApiUrl(path)
  } catch {
    return null
  }
}

export function PhotoCard({
  photo,
  logicalPhotoId,
  memberCount = 1,
  eager = false,
  onOpen,
  favorite,
  onToggleFavorite,
  selectable = false,
  selected = false,
  onToggleSelect,
  searchQuery,
}: PhotoCardProps) {
  const [previewFailed, setPreviewFailed] = useState(false)
  const previewUrl = getPreviewUrl(photo.thumbnail_url)
  const width = photo.width && photo.width > 0 ? photo.width : undefined
  const height = photo.height && photo.height > 0 ? photo.height : undefined
  const placeholderRatio = width && height ? `${width} / ${height}` : '4 / 3'
  const date = photo.capture_time?.slice(0, 10)
  const isFavorite = favorite ?? photo.favorite
  const activate = () => {
    if (selectable) {
      onToggleSelect?.()
      return
    }
    onOpen?.()
  }

  return (
    <article
      className={`photo-card${selected ? ' photo-card-selected' : ''}${selectable ? ' photo-card-selectable' : ''}`}
      data-photo-id={photo.id}
      data-logical-photo-id={logicalPhotoId}
      data-media-type={photo.media_type}
    >
      <div className="photo-media">
        {!previewUrl || previewFailed ? (
          <div className="preview-placeholder" style={{ aspectRatio: placeholderRatio }}>
            预览不可用
          </div>
        ) : (
          <img
            src={previewUrl}
            alt={photo.file_name}
            width={width}
            height={height}
            loading={eager ? 'eager' : 'lazy'}
            decoding="async"
            onError={() => setPreviewFailed(true)}
          />
        )}

        <button
          type="button"
          className="photo-card-activate"
          onClick={activate}
          aria-label={
            selectable
              ? `${selected ? '取消选择' : '选择'} ${photo.file_name}`
              : `查看 ${photo.file_name} 的详情`
          }
        />

        {photo.media_type === 'RAW_IMAGE' && <span className="raw-badge">RAW</span>}
        {photo.media_type === 'VIDEO' && <span className="video-badge">▶ 视频</span>}
        {memberCount > 1 && <span className="versions-badge">{memberCount} 个版本</span>}
        {photo.is_missing && <span className="missing-badge">源文件缺失</span>}

        {onToggleFavorite && (
          <button
            type="button"
            className={`favorite-button${isFavorite ? ' favorite-active' : ''}`}
            aria-pressed={isFavorite}
            aria-label={isFavorite ? `将 ${photo.file_name} 从收藏中移除` : `将 ${photo.file_name} 添加到收藏`}
            onClick={(event) => {
              event.stopPropagation()
              onToggleFavorite()
            }}
          >
            {isFavorite ? '♥' : '♡'}
          </button>
        )}

        {selectable && (
          <span className={`select-check${selected ? ' select-check-on' : ''}`} aria-hidden="true">
            {selected ? '✓' : ''}
          </span>
        )}
      </div>

      <button type="button" className="photo-card-caption-button" onClick={activate}>
        <span className="photo-name" title={photo.file_name}><Highlight text={photo.file_name} query={searchQuery} /></span>
        {date && <time dateTime={date}>{date}</time>}
      </button>
    </article>
  )
}