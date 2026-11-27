import { useCallback, useState } from 'react'
import { setLogicalPhotoFavorite } from '../api/logicalPhotos'

export interface FavoriteToggleState {
  favoriteFor: (logicalPhotoId: number, fallback: boolean) => boolean
  toggle: (logicalPhotoId: number, current: boolean) => Promise<boolean>
  setFavoriteValue: (logicalPhotoId: number, favorite: boolean) => void
  error: string | null
}

export function useFavoriteToggle(): FavoriteToggleState {
  const [overrides, setOverrides] = useState<Record<number, boolean>>({})
  const [error, setError] = useState<string | null>(null)

  const favoriteFor = useCallback(
    (logicalPhotoId: number, fallback: boolean) =>
      overrides[logicalPhotoId] ?? fallback,
    [overrides],
  )

  const toggle = useCallback(
    async (logicalPhotoId: number, current: boolean): Promise<boolean> => {
      const next = !current
      setOverrides((existing) => ({ ...existing, [logicalPhotoId]: next }))
      setError(null)
      try {
        await setLogicalPhotoFavorite(logicalPhotoId, next)
        return next
      } catch (caught: unknown) {
        setOverrides((existing) => ({ ...existing, [logicalPhotoId]: current }))
        setError(caught instanceof Error ? caught.message : 'Unable to update favorite')
        return current
      }
    },
    [],
  )

  const setFavoriteValue = useCallback((logicalPhotoId: number, favorite: boolean) => {
    setOverrides((existing) => ({ ...existing, [logicalPhotoId]: favorite }))
  }, [])

  return { favoriteFor, toggle, setFavoriteValue, error }
}
