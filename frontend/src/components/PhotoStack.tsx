import type { CSSProperties } from 'react'
import { resolveApiUrl } from '../api/client'

export interface StackCover {
  thumbnail_url: string
  logical_photo_id?: number
  place_id?: number
}

interface PhotoStackProps {
  covers: StackCover[]
  label?: string
  size?: 'sm' | 'md'
}

function coverUrl(cover: StackCover): string | null {
  try {
    return resolveApiUrl(cover.thumbnail_url)
  } catch {
    return null
  }
}

export function PhotoStack({ covers, label, size = 'md' }: PhotoStackProps) {
  const visible = covers.slice(0, 3)
  return (
    <span className={`photo-stack photo-stack-${size}`} aria-label={label} role="img">
      {visible.length === 0 && <span className="photo-stack-empty" aria-hidden="true" />}
      {visible.map((cover, index) => {
        const url = coverUrl(cover)
        if (!url) return null
        return (
          <img
            key={(cover.logical_photo_id ?? cover.place_id ?? index).toString() + '-' + index}
            className="photo-stack-item"
            style={{ '--stack-index': index } as CSSProperties}
            src={url}
            alt=""
            loading="lazy"
          />
        )
      })}
    </span>
  )
}
