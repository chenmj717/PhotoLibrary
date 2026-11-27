import { useEffect, useMemo, useRef, useState } from 'react'
import { resolveApiUrl } from '../api/client'
import { getPlace, getPlaceLogicalPhotos } from '../api/places'
import { streamPhotoUrl } from '../api/photos'
import { setLogicalPhotoFavorite } from '../api/logicalPhotos'
import { deletePlaceMemoryImage, getPlaceMemory, updatePlaceMemory, uploadPlaceMemoryImage } from '../api/placeMemory'
import type { PlaceMemoryItem } from '../api/placeMemory'
import { SOUVENIR_EMOJIS, getPlaceMotifs, getPlaceTheme } from '../data/placeThemes'
import type { LogicalPhotoListItem } from '../types/logicalPhoto'
import type { Place } from '../types/place'

interface PlaceStoryPanelProps {
  placeId: number
  onClose: () => void
  onOpenPhoto: (logicalPhotoId: number) => void
  onMemoryChanged?: () => void
}

function thumbUrl(item: LogicalPhotoListItem): string | null {
  const path = item.representative.thumbnail_url
  if (!path) return null
  try {
    return resolveApiUrl(path)
  } catch {
    return null
  }
}

function originalUrl(item: LogicalPhotoListItem): string | null {
  const extension = item.representative.extension.toLowerCase().replace('.', '')
  if (['jpg', 'jpeg', 'png', 'webp', 'gif', 'avif', 'bmp'].includes(extension)) {
    return streamPhotoUrl(item.representative.id)
  }
  return thumbUrl(item)
}
function hierarchy(place: Place): string {
  const values = [place.country, place.region, place.city, place.district]
    .filter((value): value is string => Boolean(value) && value !== place.name)
    .filter((value, index, list) => list.indexOf(value) === index)
  return values.join(' · ')
}

export function PlaceStoryPanel({ placeId, onClose, onOpenPhoto, onMemoryChanged }: PlaceStoryPanelProps) {
  const [place, setPlace] = useState<Place | null>(null)
  const [photos, setPhotos] = useState<LogicalPhotoListItem[]>([])
  const [allPhotos, setAllPhotos] = useState<LogicalPhotoListItem[]>([])
  const [allPhotosLoading, setAllPhotosLoading] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [memory, setMemory] = useState<PlaceMemoryItem | null>(null)
  const [editing, setEditing] = useState(false)
  const [draftEmoji, setDraftEmoji] = useState('')
  const [draftNote, setDraftNote] = useState('')
  const [draftCover, setDraftCover] = useState<number | null>(null)
  const [favoritePhotos, setFavoritePhotos] = useState<LogicalPhotoListItem[]>([])
  const [favoritesLoading, setFavoritesLoading] = useState(false)
  const [uploadBusy, setUploadBusy] = useState(false)
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const [savedMessage, setSavedMessage] = useState<string | null>(null)
  const [linkFavorite, setLinkFavorite] = useState(false)
  const [coverPickerOpen, setCoverPickerOpen] = useState(false)
  const [representativePickerOpen, setRepresentativePickerOpen] = useState(false)
  const [draftRepresentatives, setDraftRepresentatives] = useState<number[]>([])
  const [representativeSaving, setRepresentativeSaving] = useState(false)

  const chooseCoverNow = async (id: number) => {
    setDraftCover(id)
    try {
      const updated = await updatePlaceMemory(placeId, {
        emoji: draftEmoji || theme?.emoji || null,
        note: draftNote.trim() || null,
        cover_logical_photo_id: id,
      })
      setMemory(updated)
      setCoverPickerOpen(false)
      setSavedMessage('地图标志图已更新')
      onMemoryChanged?.()
    } catch (caught: unknown) {
      setSavedMessage(caught instanceof Error ? caught.message : '更新地图标志图失败')
    }
  }

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    setMemory(null)
    setPhotos([])
    setAllPhotos([])
    setFavoritePhotos([])
    setAllPhotosLoading(true)
    Promise.all([getPlace(placeId), getPlaceLogicalPhotos(placeId, { pageSize: 6 }), getPlaceMemory(placeId)])
      .then(([loadedPlace, page, loadedMemory]) => {
        if (cancelled) return
        setPlace(loadedPlace)
        setPhotos(page.items)
        setMemory(loadedMemory)
        setDraftRepresentatives(loadedMemory.representative_photo_ids ?? [])
        void (async () => {
          try {
            const collected: LogicalPhotoListItem[] = []
            let pageNumber = 1
            let totalPages = 1
            do {
              const result = await getPlaceLogicalPhotos(placeId, { page: pageNumber, pageSize: 200 })
              collected.push(...result.items)
              totalPages = result.pages
              pageNumber += 1
            } while (pageNumber <= totalPages && pageNumber <= 50)
            if (!cancelled) setAllPhotos(collected)
          } catch { /* keep the first page available */ }
          finally { if (!cancelled) setAllPhotosLoading(false) }
        })()
      })
      .catch((caught: unknown) => {
        if (!cancelled) setError(caught instanceof Error ? caught.message : '无法加载地点记忆')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => { cancelled = true }
  }, [placeId])

  const theme = useMemo(() => (place ? getPlaceTheme(place) : null), [place])
  const coverPhoto = useMemo(() => {
    if (memory?.cover_logical_photo_id !== null && memory?.cover_logical_photo_id !== undefined) {
      const match = [...allPhotos, ...photos, ...favoritePhotos].find((item) => item.id === memory.cover_logical_photo_id)
      if (match) return match
    }
    return allPhotos[0] ?? photos[0] ?? null
  }, [memory?.cover_logical_photo_id, allPhotos, photos, favoritePhotos])

  const representativePhotos = useMemo(() => {
    const ids = memory?.representative_photo_ids ?? []
    if (ids.length === 0) return photos
    const pool = [...allPhotos, ...photos, ...favoritePhotos]
    const result: LogicalPhotoListItem[] = []
    for (const id of ids) {
      const match = pool.find((item) => item.id === id)
      if (match && !result.some((item) => item.id === id)) result.push(match)
    }
    return result.length > 0 ? result : photos
  }, [memory?.representative_photo_ids, allPhotos, photos, favoritePhotos])

  const openRepresentativePicker = () => {
    setDraftRepresentatives(memory?.representative_photo_ids ?? [])
    setRepresentativePickerOpen(true)
  }

  const toggleRepresentative = (id: number) => {
    setDraftRepresentatives((current) => current.includes(id)
      ? current.filter((value) => value !== id)
      : current.length >= 12 ? current : [...current, id])
  }

  const saveRepresentatives = async () => {
    setRepresentativeSaving(true)
    try {
      const updated = await updatePlaceMemory(placeId, { representative_photo_ids: draftRepresentatives })
      setMemory(updated)
      setRepresentativePickerOpen(false)
      setSavedMessage('地点代表照片已更新')
      onMemoryChanged?.()
    } catch (caught: unknown) {
      setSavedMessage(caught instanceof Error ? caught.message : '代表照片保存失败')
    } finally { setRepresentativeSaving(false) }
  }

  const startEditing = () => {
    setDraftEmoji(memory?.emoji ?? theme?.emoji ?? '📍')
    setDraftNote(memory?.note ?? '')
    setDraftCover(memory?.cover_logical_photo_id ?? null)
    setDraftRepresentatives(memory?.representative_photo_ids ?? [])
    setLinkFavorite(false)
    setEditing(true)
    setSavedMessage(null)
  }

  const uploadSouvenir = async (file: File) => {
    if (uploadBusy) return
    setUploadBusy(true)
    setSavedMessage(null)
    try {
      const updated = await uploadPlaceMemoryImage(placeId, file)
      setMemory(updated)
      setSavedMessage('纪念品图片已保存')
      onMemoryChanged?.()
    } catch (caught: unknown) {
      setSavedMessage(caught instanceof Error ? caught.message : '上传失败')
    } finally {
      setUploadBusy(false)
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  const removeSouvenir = async () => {
    if (uploadBusy) return
    setUploadBusy(true)
    setSavedMessage(null)
    try {
      const updated = await deletePlaceMemoryImage(placeId)
      setMemory(updated)
      setSavedMessage('已移除纪念品图片')
      onMemoryChanged?.()
    } catch (caught: unknown) {
      setSavedMessage(caught instanceof Error ? caught.message : '移除失败')
    } finally {
      setUploadBusy(false)
    }
  }

  const save = async () => {
    setEditing(false)
    try {
      const updated = await updatePlaceMemory(placeId, {
        emoji: draftEmoji || theme?.emoji || null,
        note: draftNote.trim() || null,
        cover_logical_photo_id: draftCover,
      })
      setMemory(updated)
      let suffix = '已保存到照片库'
      if (linkFavorite && draftCover !== null) {
        try {
          await setLogicalPhotoFavorite(draftCover, true)
          suffix += '，并把标志图加入收藏'
        } catch {
          suffix += '；收藏失败，请稍后重试'
        }
      }
      setSavedMessage(suffix)
      onMemoryChanged?.()
    } catch (caught: unknown) {
      setSavedMessage(caught instanceof Error ? caught.message : '保存失败')
    }
  }

  const loadFavorites = async () => {
    if (favoritesLoading) return
    setFavoritesLoading(true)
    try {
      const page = await getPlaceLogicalPhotos(placeId, { favorite: true, pageSize: 8 })
      setFavoritePhotos(page.items)
      setSavedMessage(page.items.length > 0 ? '已载入该地点的收藏照片' : '这个地点还没有收藏照片')
    } catch {
      setSavedMessage('收藏照片加载失败')
    } finally {
      setFavoritesLoading(false)
    }
  }

  return (
    <section
      className="place-story"
      style={theme ? { '--story-color': theme.color, '--story-accent': theme.accent } as React.CSSProperties : undefined}
      aria-label={place ? place.name + ' 的地点记忆' : '地点记忆'}
    >
      <header className="place-story-head">
        <span className="place-story-emoji" aria-hidden="true">{memory?.emoji || theme?.emoji || '📍'}</span>
        <div className="place-story-title">
          <p className="place-story-kicker">地点记忆 · {memory?.note ? '我的纪念品' : '当地素材'}</p>
          <h3>{place ? place.name : '正在读地点…'}</h3>
          <p>{place ? [hierarchy(place), place.photo_count + ' 张照片'].filter(Boolean).join(' · ') : ' '}</p>
        </div>
        <button type="button" className="detail-close" onClick={onClose}>关闭</button>
      </header>

      {theme && <p className="place-story-tagline">{theme.emoji} {theme.tagline}</p>}
      {place && (
        <div className="place-story-motifs" aria-label="当地元素">
          {getPlaceMotifs(place).map((motif) => <span key={motif}>{motif}</span>)}
          <small>当地元素 · 可在下方自定义你的纪念品</small>
        </div>
      )}

      {loading && <p className="settings-note" role="status">正在加载这个地点的照片…</p>}
      {error && <p className="inline-error" role="alert">{error}</p>}

      {!loading && !error && place && (
        <>
          <div className="place-story-body">
            <div className="place-story-souvenir" aria-label="我的地点纪念品">
              {memory?.custom_image_url ? (
                <img src={resolveApiUrl(memory.custom_image_url)} alt="" loading="lazy" />
              ) : coverPhoto && originalUrl(coverPhoto) ? (
                <img src={originalUrl(coverPhoto) as string} alt="" loading="lazy" />
              ) : (
                <span className="place-story-placeholder" aria-hidden="true">{memory?.emoji || theme?.emoji || '📍'}</span>
              )}
              <div className="place-story-souvenir-caption">
                <strong>{memory?.emoji || theme?.emoji} {memory?.note ? '我的纪念品' : '记忆封面'}</strong>
                <p>{memory?.note || '选一张照片作为地图拼图里的标志图，写下你记得的细节。'}</p>
              </div>
            </div>

            <div className="place-story-moments">
              <div className="place-story-moments-head">
                <h4>这里的代表照片</h4>
                <button type="button" className="button-secondary place-story-representative-trigger" onClick={openRepresentativePicker}>自定义代表照片</button>
              </div>
              <div className="place-story-photo-grid">
                {representativePhotos.map((item) => {
                  const url = originalUrl(item)
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className="place-story-photo"
                      onClick={() => onOpenPhoto(item.id)}
                      aria-label={'查看照片 ' + item.representative.file_name}
                    >
                      {url ? <img src={url} alt="" loading="lazy" /> : <span>无预览</span>}
                    </button>
                  )
                })}
                {representativePhotos.length === 0 && <p className="settings-note">这个地点还没有照片。</p>}
              </div>
            </div>
          </div>

          <div className="place-story-footer">
            <button type="button" className="button-primary" onClick={() => setCoverPickerOpen(true)}>选择地图标志图</button>
            <button type="button" className="button-secondary" onClick={startEditing}>
              {memory?.emoji || memory?.note ? '编辑我的纪念品' : '自定义地点素材'}
            </button>
            <a className="button-secondary" href={'#/places/' + place.id}>查看全部照片 →</a>
            <a className="button-secondary" href="#/favorites">去收藏夹 →</a>
            {savedMessage && <span className="settings-note" role="status">{savedMessage}</span>}
          </div>

          {editing && (
            <div className="place-story-editor">
              <div className="place-story-emoji-picker" role="group" aria-label="选择纪念品图标">
                {SOUVENIR_EMOJIS.map((emoji) => (
                  <button
                    key={emoji}
                    type="button"
                    className={draftEmoji === emoji ? 'place-story-emoji-choice place-story-emoji-choice-active' : 'place-story-emoji-choice'}
                    onClick={() => setDraftEmoji(emoji)}
                    aria-label={'选择 ' + emoji}
                  >
                    {emoji}
                  </button>
                ))}
              </div>
              <label className="place-story-field">
                我的纪念品 / 记忆
                <textarea
                  value={draftNote}
                  onChange={(event) => setDraftNote(event.target.value)}
                  rows={2}
                  maxLength={160}
                  placeholder="例如：在这里买了一只小陶杯，雨下得很大。"
                />
              </label>
              <button
                type="button"
                className="button-secondary place-story-cover-trigger"
                onClick={() => setCoverPickerOpen(true)}
              >
                选择地图标志图
              </button>

              {coverPickerOpen && (
                <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget) setCoverPickerOpen(false) }}>
                  <section className="modal modal-wide place-cover-modal" role="dialog" aria-modal="true" aria-label="选择地图标志图">
                    <header className="modal-header">
                      <h2>选择地图标志图</h2>
                      <button type="button" className="detail-close" onClick={() => setCoverPickerOpen(false)}>关闭</button>
                    </header>
                    <div className="modal-body">
                      <p className="settings-note">点击任意照片，立即成为地图标志图并保存。</p>
                      <div className="place-story-cover-picker" role="group" aria-label="选择地图标志图">
                        {[...allPhotos, ...favoritePhotos].map((item) => {
                          const url = thumbUrl(item)
                          return (
                            <button
                              key={'modal-cover-' + item.id}
                              type="button"
                              className={draftCover === item.id ? 'place-story-cover place-story-cover-active' : 'place-story-cover'}
                              onClick={() => void chooseCoverNow(item.id)}
                              aria-label={'设为地图标志图 ' + item.representative.file_name}
                            >
                              {url ? <img src={url} alt="" loading="lazy" /> : <span>无预览</span>}
                            </button>
                          )
                        })}
                      </div>
                    </div>
                  </section>
                </div>
              )}
              <div className="place-story-cover-picker" role="group" aria-label="选择封面照片">
                {allPhotos.map((item) => {
                  const url = thumbUrl(item)
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={draftCover === item.id ? 'place-story-cover place-story-cover-active' : 'place-story-cover'}
                      onClick={() => setDraftCover(draftCover === item.id ? null : item.id)}
                      aria-label={'选为地图标志图 ' + item.representative.file_name}
                    >
                      {url ? <img src={url} alt="" loading="lazy" /> : <span>无预览</span>}
                    </button>
                  )
                })}
              </div>
              <div className="place-story-favorites-row">
                <button type="button" className="button-secondary" onClick={() => void loadFavorites()} disabled={favoritesLoading}>
                  {favoritesLoading ? '正在读取收藏…' : '从收藏选择标志图'}
                </button>
                <span className="settings-note">收藏夹里的照片也可以成为地图标志图</span>
              </div>
              {favoritePhotos.length > 0 && (
                <div className="place-story-cover-picker" role="group" aria-label="从收藏选择标志图">
                  {favoritePhotos.map((item) => {
                    const url = thumbUrl(item)
                    return (
                      <button
                        key={'favorite-' + item.id}
                        type="button"
                        className={draftCover === item.id ? 'place-story-cover place-story-cover-active' : 'place-story-cover'}
                        onClick={() => setDraftCover(item.id)}
                        aria-label={'用收藏照片作为地图标志图 ' + item.representative.file_name}
                      >
                        {url ? <img src={url} alt="" loading="lazy" /> : <span>无预览</span>}
                      </button>
                    )
                  })}
                </div>
              )}
              {draftCover !== null && (
                <label className="place-story-favorite-link">
                  <input type="checkbox" checked={linkFavorite} onChange={(event) => setLinkFavorite(event.target.checked)} />
                  把这张地图标志图同时加入收藏
                </label>
              )}
              <div className="place-story-upload-row">
                <button type="button" className="button-secondary" onClick={() => fileInputRef.current?.click()} disabled={uploadBusy}>
                  {uploadBusy ? '正在上传…' : memory?.custom_image_url ? '更换纪念品图片' : '上传自己的纪念品图片'}
                </button>
                {memory?.custom_image_url && (
                  <button type="button" className="button-secondary" onClick={() => void removeSouvenir()} disabled={uploadBusy}>移除图片</button>
                )}
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  hidden
                  onChange={(event) => {
                    const file = event.target.files?.[0]
                    if (file) void uploadSouvenir(file)
                  }}
                />
              </div>
              <div className="place-story-editor-actions">
                <button type="button" className="button-secondary" onClick={() => setEditing(false)}>取消</button>
                <button type="button" className="button-primary" onClick={() => void save()}>保存记忆</button>
              </div>
            </div>
          )}
        </>
      )}
      {coverPickerOpen && !editing && (
        <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget) setCoverPickerOpen(false) }}>
          <section className="modal modal-wide place-cover-modal" role="dialog" aria-modal="true" aria-label="选择地图标志图">
            <header className="modal-header">
              <h2>选择地图标志图</h2>
              <button type="button" className="detail-close" onClick={() => setCoverPickerOpen(false)}>关闭</button>
            </header>
            <div className="modal-body">
              <p className="settings-note">点击任意照片，立即成为地图标志图并保存。</p>
              <div className="place-story-cover-picker">
                {[...allPhotos, ...favoritePhotos].map((item) => {
                  const url = thumbUrl(item)
                  return (
                    <button key={'footer-cover-' + item.id} type="button" className={draftCover === item.id ? 'place-story-cover place-story-cover-active' : 'place-story-cover'} onClick={() => void chooseCoverNow(item.id)} aria-label={'设为地图标志图 ' + item.representative.file_name}>
                      {url ? <img src={url} alt="" loading="lazy" /> : <span>无预览</span>}
                    </button>
                  )
                })}
              </div>
            </div>
          </section>
        </div>
      )}
      {representativePickerOpen && (
        <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget) setRepresentativePickerOpen(false) }}>
          <section className="modal modal-wide place-representative-modal" role="dialog" aria-modal="true" aria-label="选择地点代表照片">
            <header className="modal-header">
              <h2>选择地点代表照片</h2>
              <button type="button" className="detail-close" onClick={() => setRepresentativePickerOpen(false)}>关闭</button>
            </header>
            <div className="modal-body">
              <p className="settings-note">选择进入地点后展示的照片，最多 12 张，按点击顺序展示。{allPhotosLoading ? ' 正在加载全部照片…' : ' 共 ' + allPhotos.length + ' 张可选。'}</p>
              <div className="place-representative-picker">
                {allPhotos.map((item) => {
                  const url = thumbUrl(item)
                  const selected = draftRepresentatives.includes(item.id)
                  return (
                    <button key={'representative-' + item.id} type="button" className={selected ? 'place-representative-choice place-representative-choice-active' : 'place-representative-choice'} onClick={() => toggleRepresentative(item.id)} aria-label={(selected ? '取消代表照片 ' : '设为代表照片 ') + item.representative.file_name}>
                      {url ? <img src={url} alt="" loading="lazy" /> : <span>无预览</span>}
                      {selected && <b>{draftRepresentatives.indexOf(item.id) + 1}</b>}
                    </button>
                  )
                })}
              </div>
              <div className="place-representative-actions">
                <span className="settings-note">已选 {draftRepresentatives.length} 张</span>
                <button type="button" className="button-secondary" onClick={() => setRepresentativePickerOpen(false)}>取消</button>
                <button type="button" className="button-primary" onClick={() => void saveRepresentatives()} disabled={representativeSaving}>{representativeSaving ? '保存中…' : '保存代表照片'}</button>
              </div>
            </div>
          </section>
        </div>
      )}
    </section>
  )
}