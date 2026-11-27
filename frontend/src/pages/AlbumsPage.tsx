import { useCallback, useEffect, useState } from 'react'
import {
  createAlbum,
  createSmartAlbum,
  deleteAlbum,
  deleteSmartAlbum,
  getAlbum,
  getAlbumPhotos,
  getAlbums,
  getSmartAlbum,
  getSmartAlbumPhotos,
  getSmartAlbums,
  previewSmartAlbum,
  updateSmartAlbum,
} from '../api/albums'
import { resolveApiUrl } from '../api/client'
import { getPlaces } from '../api/places'
import { getTags } from '../api/tags'
import type { TagItem } from '../api/tags'
import { PaginationFooter } from '../components/PaginationFooter'
import { PhotoCard } from '../components/PhotoCard'
import { PhotoDetailDialog } from '../components/PhotoDetailDialog'
import { useFavoriteToggle } from '../hooks/useFavoriteToggle'
import type {
  AlbumItem,
  MediaKindRule,
  SmartAlbumItem,
  SmartAlbumPreview,
  SmartAlbumRules,
} from '../types/album'
import type { LogicalPhotoListItem } from '../types/logicalPhoto'
import type { Place } from '../types/place'

const ALBUM_PAGE_SIZE = 24
const ALBUM_PHOTO_PAGE_SIZE = 48

const SMART_PRESETS: { label: string; name: string; description: string; rules: SmartAlbumRules }[] = [
  {
    label: '★ 四星以上精选',
    name: '高分精选（4★+）',
    description: '自动收录所有评分在 4 星及以上的照片',
    rules: { min_rating: 4 },
  },
  {
    label: '♥ 我的收藏',
    name: '全部收藏照片',
    description: '实时聚合所有标记为收藏的照片',
    rules: { favorite: true },
  },
  {
    label: 'RAW 摄影原片',
    name: 'RAW 摄影原片库',
    description: '自动归集包含 RAW 原件（ARW/NEF/CR2/DNG 等）的照片',
    rules: { media_kind: 'raw' },
  },
  {
    label: 'Live 实况瞬间',
    name: 'Live 动态照片',
    description: '自动归集所有同目录配对的 Live Photo 动态影像',
    rules: { media_kind: 'live' },
  },
  {
    label: '2026 年度影像',
    name: '2026 年度足迹',
    description: '自动收录 2026 年拍摄的所有照片',
    rules: { year: 2026 },
  },
]

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

function coverUrl(cover: LogicalPhotoListItem | null): string | null {
  const path = cover?.representative.thumbnail_url
  if (!path) return null
  try {
    return resolveApiUrl(path)
  } catch {
    return null
  }
}

function CollectionCover({ cover, name }: { cover: LogicalPhotoListItem | null; name: string }) {
  const url = coverUrl(cover)
  if (!url) return <div className="collection-cover collection-cover-empty">暂无封面</div>
  return <img className="collection-cover" src={url} alt={`${name} 封面`} loading="lazy" />
}

function describeSmartRules(rules: SmartAlbumRules, places: Place[], tags: TagItem[]): string[] {
  const badges: string[] = []
  if (rules.favorite) badges.push('♥ 仅收藏')
  if (rules.min_rating) badges.push(`★ ≥ ${rules.min_rating} 星`)
  if (rules.media_kind === 'raw') badges.push('RAW 原片')
  if (rules.media_kind === 'live') badges.push('Live 实况')
  if (rules.media_kind === 'video') badges.push('视频')
  if (rules.media_kind === 'image') badges.push('标准图片')
  if (rules.place_id) {
    const found = places.find((p) => p.id === rules.place_id)
    badges.push(`地点：${found?.name ?? `#${rules.place_id}`}`)
  }
  if (rules.country) badges.push(`国家：${rules.country}`)
  if (rules.region) badges.push(`省州：${rules.region}`)
  if (rules.city) badges.push(`城市：${rules.city}`)
  if (rules.tag_id) {
    const found = tags.find((t) => t.id === rules.tag_id)
    badges.push(`# ${found?.name ?? `标签${rules.tag_id}`}`)
  }
  if (rules.year && rules.month) badges.push(`${rules.year}年${rules.month}月`)
  else if (rules.year) badges.push(`${rules.year}年`)
  else if (rules.month) badges.push(`每年 ${rules.month} 月`)
  if (rules.date_from || rules.date_to) {
    badges.push(`${rules.date_from ?? '不限'} ~ ${rules.date_to ?? '不限'}`)
  }
  if (rules.camera_model) badges.push(`相机：${rules.camera_model}`)
  if (rules.q) badges.push(`关键词：${rules.q}`)
  if (rules.location === 'located') badges.push('已定位')
  if (rules.location === 'missing') badges.push('未识别地点')
  return badges
}

function readSmartIdFromHash(): number | null {
  const query = window.location.hash.split('?')[1] ?? ''
  const raw = Number(new URLSearchParams(query).get('smart'))
  return Number.isInteger(raw) && raw > 0 ? raw : null
}

function CreateAlbumDialog({
  onClose,
  onCreated,
}: {
  onClose: () => void
  onCreated: (album: AlbumItem) => void
}) {
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!name.trim() || saving) return
    setSaving(true)
    setError(null)
    try {
      const album = await createAlbum({
        name: name.trim(),
        description: description.trim() || null,
      })
      onCreated(album)
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <section className="modal" role="dialog" aria-modal="true" aria-labelledby="create-album-title">
        <header className="modal-header">
          <h2 id="create-album-title">新建手动相册</h2>
          <button type="button" className="detail-close" onClick={onClose}>关闭</button>
        </header>
        <form className="modal-form" onSubmit={submit}>
          <label>
            名称
            <input value={name} onChange={(event) => setName(event.target.value)} maxLength={200} autoFocus />
          </label>
          <label>
            描述<span className="field-hint">（可选）</span>
            <textarea value={description} onChange={(event) => setDescription(event.target.value)} rows={3} />
          </label>
          {error && <p className="modal-error" role="alert">{error}</p>}
          <div className="modal-footer">
            <button type="button" className="button-secondary" onClick={onClose}>取消</button>
            <button type="submit" className="button-primary" disabled={saving || !name.trim()}>
              {saving ? '创建中…' : '创建相册'}
            </button>
          </div>
        </form>
      </section>
    </div>
  )
}

function SmartAlbumDialog({
  initial,
  places,
  tags,
  onClose,
  onSaved,
}: {
  initial?: SmartAlbumItem | null
  places: Place[]
  tags: TagItem[]
  onClose: () => void
  onSaved: (item: SmartAlbumItem) => void
}) {
  const [name, setName] = useState(initial?.name ?? '')
  const [description, setDescription] = useState(initial?.description ?? '')
  const [favoriteOnly, setFavoriteOnly] = useState(Boolean(initial?.rules.favorite))
  const [minRating, setMinRating] = useState<string>(initial?.rules.min_rating ? String(initial.rules.min_rating) : '')
  const [mediaKind, setMediaKind] = useState<string>(initial?.rules.media_kind ?? '')
  const [placeId, setPlaceId] = useState<string>(initial?.rules.place_id ? String(initial.rules.place_id) : '')
  const [region, setRegion] = useState(initial?.rules.region ?? '')
  const [city, setCity] = useState(initial?.rules.city ?? '')
  const [tagId, setTagId] = useState<string>(initial?.rules.tag_id ? String(initial.rules.tag_id) : '')
  const [year, setYear] = useState<string>(initial?.rules.year ? String(initial.rules.year) : '')
  const [month, setMonth] = useState<string>(initial?.rules.month ? String(initial.rules.month) : '')
  const [dateFrom, setDateFrom] = useState(initial?.rules.date_from ?? '')
  const [dateTo, setDateTo] = useState(initial?.rules.date_to ?? '')
  const [cameraModel, setCameraModel] = useState(initial?.rules.camera_model ?? '')
  const [keyword, setKeyword] = useState(initial?.rules.q ?? '')
  const [preview, setPreview] = useState<SmartAlbumPreview | null>(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const currentRules = useCallback((): SmartAlbumRules => {
    const rules: SmartAlbumRules = {}
    if (favoriteOnly) rules.favorite = true
    if (minRating) rules.min_rating = Number(minRating)
    if (mediaKind) rules.media_kind = mediaKind as MediaKindRule
    if (placeId) rules.place_id = Number(placeId)
    if (region.trim()) rules.region = region.trim()
    if (city.trim()) rules.city = city.trim()
    if (tagId) rules.tag_id = Number(tagId)
    if (year) rules.year = Number(year)
    if (month) rules.month = Number(month)
    if (dateFrom) rules.date_from = dateFrom
    if (dateTo) rules.date_to = dateTo
    if (cameraModel.trim()) rules.camera_model = cameraModel.trim()
    if (keyword.trim()) rules.q = keyword.trim()
    return rules
  }, [favoriteOnly, minRating, mediaKind, placeId, region, city, tagId, year, month, dateFrom, dateTo, cameraModel, keyword])

  const hasAnyRule = Object.keys(currentRules()).length > 0

  useEffect(() => {
    if (!hasAnyRule) {
      setPreview(null)
      return
    }
    let cancelled = false
    const timer = window.setTimeout(() => {
      setPreviewLoading(true)
      previewSmartAlbum(currentRules())
        .then((res) => {
          if (!cancelled) setPreview(res)
        })
        .catch(() => {
          if (!cancelled) setPreview(null)
        })
        .finally(() => {
          if (!cancelled) setPreviewLoading(false)
        })
    }, 260)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [currentRules, hasAnyRule])

  const applyPreset = (preset: (typeof SMART_PRESETS)[number]) => {
    setName(preset.name)
    setDescription(preset.description)
    setFavoriteOnly(Boolean(preset.rules.favorite))
    setMinRating(preset.rules.min_rating ? String(preset.rules.min_rating) : '')
    setMediaKind(preset.rules.media_kind ?? '')
    setPlaceId(preset.rules.place_id ? String(preset.rules.place_id) : '')
    setRegion(preset.rules.region ?? '')
    setCity(preset.rules.city ?? '')
    setTagId(preset.rules.tag_id ? String(preset.rules.tag_id) : '')
    setYear(preset.rules.year ? String(preset.rules.year) : '')
    setMonth(preset.rules.month ? String(preset.rules.month) : '')
    setDateFrom(preset.rules.date_from ?? '')
    setDateTo(preset.rules.date_to ?? '')
    setCameraModel(preset.rules.camera_model ?? '')
    setKeyword(preset.rules.q ?? '')
  }

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!name.trim() || !hasAnyRule || saving) return
    setSaving(true)
    setError(null)
    try {
      const payload = {
        name: name.trim(),
        description: description.trim() || null,
        rules: currentRules(),
      }
      const saved = initial
        ? await updateSmartAlbum(initial.id, payload)
        : await createSmartAlbum(payload)
      onSaved(saved)
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <section className="modal modal-wide smart-album-modal" role="dialog" aria-modal="true" aria-labelledby="smart-album-title">
        <header className="modal-header">
          <div>
            <p className="modal-kicker">SMART ALBUM · 条件自动聚合</p>
            <h2 id="smart-album-title">{initial ? '编辑智能相册规则' : '新建条件智能相册'}</h2>
          </div>
          <button type="button" className="detail-close" onClick={onClose}>关闭</button>
        </header>

        <form className="modal-form" onSubmit={submit}>
          {!initial && (
            <div className="smart-preset-bar">
              <span>快捷模板：</span>
              {SMART_PRESETS.map((preset) => (
                <button
                  key={preset.label}
                  type="button"
                  className="time-chip"
                  onClick={() => applyPreset(preset)}
                >
                  {preset.label}
                </button>
              ))}
            </div>
          )}

          <div className="modal-row">
            <label>
              相册名称
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：杭州秋日精选" maxLength={200} required />
            </label>
            <label>
              描述<span className="field-hint">（可选）</span>
              <input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="新导入符合条件的照片会自动加入" maxLength={300} />
            </label>
          </div>

          <div className="smart-rules-grid">
            <label>
              最低星级评分
              <select value={minRating} onChange={(e) => setMinRating(e.target.value)}>
                <option value="">不限评分</option>
                <option value="5">★★★★★ 仅 5 星</option>
                <option value="4">★★★★ 4 星及以上</option>
                <option value="3">★★★ 3 星及以上</option>
                <option value="2">★★ 2 星及以上</option>
                <option value="1">★ 1 星及以上</option>
              </select>
            </label>

            <label>
              媒体类型
              <select value={mediaKind} onChange={(e) => setMediaKind(e.target.value)}>
                <option value="">全部媒体</option>
                <option value="raw">RAW 摄影原片</option>
                <option value="live">Live 实况照片</option>
                <option value="video">视频短片</option>
                <option value="image">标准图像 (JPG/PNG/HEIC)</option>
              </select>
            </label>

            <label>
              指定地点
              <select value={placeId} onChange={(e) => setPlaceId(e.target.value)}>
                <option value="">不限具体地点</option>
                {places.map((p) => (
                  <option key={p.id} value={p.id}>{p.name}（{p.photo_count}）</option>
                ))}
              </select>
            </label>

            <label>
              包含标签
              <select value={tagId} onChange={(e) => setTagId(e.target.value)}>
                <option value="">不限标签</option>
                {tags.map((t) => (
                  <option key={t.id} value={t.id}># {t.name}（{t.photo_count}）</option>
                ))}
              </select>
            </label>

            <label>
              省份 / 地区
              <input value={region} onChange={(e) => setRegion(e.target.value)} placeholder="如：浙江省 / Kyoto" />
            </label>

            <label>
              城市
              <input value={city} onChange={(e) => setCity(e.target.value)} placeholder="如：杭州市 / 上海市" />
            </label>

            <label>
              拍摄年份
              <input type="number" min={1900} max={2200} value={year} onChange={(e) => setYear(e.target.value)} placeholder="如：2026" />
            </label>

            <label>
              拍摄月份<span className="field-hint">（可单独填，匹配历年同月）</span>
              <select value={month} onChange={(e) => setMonth(e.target.value)}>
                <option value="">不限月份</option>
                {Array.from({ length: 12 }, (_, idx) => idx + 1).map((m) => (
                  <option key={m} value={m}>{m} 月</option>
                ))}
              </select>
            </label>

            <label>
              起始日期
              <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
            </label>

            <label>
              截止日期
              <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
            </label>

            <label>
              相机型号片段
              <input value={cameraModel} onChange={(e) => setCameraModel(e.target.value)} placeholder="如：ILCE-6000 / iPhone" />
            </label>

            <label>
              关键词匹配
              <input value={keyword} onChange={(e) => setKeyword(e.target.value)} placeholder="文件名 / 地点 / 旅行 / 标签" />
            </label>
          </div>

          <label className="smart-fav-check">
            <input type="checkbox" checked={favoriteOnly} onChange={(e) => setFavoriteOnly(e.target.checked)} />
            <span>仅包含已标记「♥ 收藏」的照片</span>
          </label>

          <div className="smart-preview-box" aria-live="polite">
            {!hasAnyRule ? (
              <span className="settings-note">请至少设置上方任意一项筛选条件，系统将实时预览匹配数量。</span>
            ) : previewLoading ? (
              <span className="settings-note">正在计算匹配照片…</span>
            ) : preview ? (
              <div className="smart-preview-result">
                <strong>当前图库实时匹配 {preview.photo_count.toLocaleString()} 张照片</strong>
                {preview.sample.length > 0 && (
                  <div className="smart-preview-strip">
                    {preview.sample.map((item) => {
                      const url = coverUrl(item)
                      return url ? <img key={item.id} src={url} alt="" loading="lazy" /> : null
                    })}
                  </div>
                )}
              </div>
            ) : null}
          </div>

          {error && <p className="modal-error" role="alert">{error}</p>}

          <div className="modal-footer">
            <button type="button" className="button-secondary" onClick={onClose}>取消</button>
            <button type="submit" className="button-primary" disabled={saving || !name.trim() || !hasAnyRule}>
              {saving ? '保存中…' : initial ? '保存智能规则' : '创建智能相册'}
            </button>
          </div>
        </form>
      </section>
    </div>
  )
}

export function AlbumsPage({ active, albumId }: { active: boolean; albumId: number | null }) {
  const [albums, setAlbums] = useState<AlbumItem[]>([])
  const [smartAlbums, setSmartAlbums] = useState<SmartAlbumItem[]>([])
  const [places, setPlaces] = useState<Place[]>([])
  const [tags, setTags] = useState<TagItem[]>([])
  const [listPage, setListPage] = useState(0)
  const [listPages, setListPages] = useState(0)
  const [listTotal, setListTotal] = useState<number | null>(null)
  const [listLoading, setListLoading] = useState(true)
  const [listError, setListError] = useState<string | null>(null)
  const [listLoadingMore, setListLoadingMore] = useState(false)
  const [listLoadMoreError, setListLoadMoreError] = useState<string | null>(null)
  const [showCreate, setShowCreate] = useState(false)
  const [showSmartDialog, setShowSmartDialog] = useState(false)
  const [editingSmart, setEditingSmart] = useState<SmartAlbumItem | null>(null)
  const [smartId, setSmartId] = useState<number | null>(() => readSmartIdFromHash())

  const [album, setAlbum] = useState<AlbumItem | null>(null)
  const [activeSmart, setActiveSmart] = useState<SmartAlbumItem | null>(null)
  const [photos, setPhotos] = useState<LogicalPhotoListItem[]>([])
  const [photosPage, setPhotosPage] = useState(0)
  const [photosPages, setPhotosPages] = useState(0)
  const [photosTotal, setPhotosTotal] = useState<number | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState<string | null>(null)
  const [photosLoadingMore, setPhotosLoadingMore] = useState(false)
  const [photosLoadMoreError, setPhotosLoadMoreError] = useState<string | null>(null)
  const [openLogicalPhotoId, setOpenLogicalPhotoId] = useState<number | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const favorites = useFavoriteToggle()

  useEffect(() => {
    if (!active) setOpenLogicalPhotoId(null)
    else setSmartId(readSmartIdFromHash())
  }, [active])

  useEffect(() => {
    const syncSmart = () => {
      if (window.location.hash.startsWith('#/albums')) {
        setSmartId(readSmartIdFromHash())
      }
    }
    window.addEventListener('hashchange', syncSmart)
    window.addEventListener('popstate', syncSmart)
    return () => {
      window.removeEventListener('hashchange', syncSmart)
      window.removeEventListener('popstate', syncSmart)
    }
  }, [])

  useEffect(() => {
    getPlaces({ pageSize: 200 }).then((r) => setPlaces(r.items)).catch(() => {})
    getTags({ sort: 'count' }).then((r) => setTags(r.items)).catch(() => {})
  }, [])

  const loadAlbums = useCallback(async () => {
    setListLoading(true)
    setListError(null)
    try {
      const [page, smartRes] = await Promise.all([
        getAlbums({ page: 1, pageSize: ALBUM_PAGE_SIZE }),
        getSmartAlbums(),
      ])
      setAlbums(page.items)
      setSmartAlbums(smartRes.items)
      setListPage(page.page)
      setListPages(page.pages)
      setListTotal(page.total)
    } catch (caught: unknown) {
      setListError(errorMessage(caught))
    } finally {
      setListLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadAlbums()
  }, [loadAlbums])

  const loadMoreAlbums = async () => {
    if (listPage >= listPages) return
    setListLoadingMore(true)
    setListLoadMoreError(null)
    try {
      const page = await getAlbums({ page: listPage + 1, pageSize: ALBUM_PAGE_SIZE })
      setAlbums((existing) => {
        const seen = new Set(existing.map((item) => item.id))
        return [...existing, ...page.items.filter((item) => !seen.has(item.id))]
      })
      setListPage(page.page)
      setListPages(page.pages)
      setListTotal(page.total)
    } catch (caught: unknown) {
      setListLoadMoreError(errorMessage(caught))
    } finally {
      setListLoadingMore(false)
    }
  }

  const loadDetail = useCallback(async (targetAlbumId: number) => {
    setDetailLoading(true)
    setDetailError(null)
    setAlbum(null)
    setActiveSmart(null)
    setPhotos([])
    setPhotosTotal(null)
    setOpenLogicalPhotoId(null)
    try {
      const [loadedAlbum, firstPage] = await Promise.all([
        getAlbum(targetAlbumId),
        getAlbumPhotos(targetAlbumId, { page: 1, pageSize: ALBUM_PHOTO_PAGE_SIZE }),
      ])
      setAlbum(loadedAlbum)
      setPhotos(firstPage.items)
      setPhotosPage(firstPage.page)
      setPhotosPages(firstPage.pages)
      setPhotosTotal(firstPage.total)
    } catch (caught: unknown) {
      setDetailError(errorMessage(caught))
    } finally {
      setDetailLoading(false)
    }
  }, [])

  const loadSmartDetail = useCallback(async (targetSmartId: number) => {
    setDetailLoading(true)
    setDetailError(null)
    setAlbum(null)
    setActiveSmart(null)
    setPhotos([])
    setPhotosTotal(null)
    setOpenLogicalPhotoId(null)
    try {
      const [loadedSmart, firstPage] = await Promise.all([
        getSmartAlbum(targetSmartId),
        getSmartAlbumPhotos(targetSmartId, { page: 1, pageSize: ALBUM_PHOTO_PAGE_SIZE }),
      ])
      setActiveSmart(loadedSmart)
      setPhotos(firstPage.items)
      setPhotosPage(firstPage.page)
      setPhotosPages(firstPage.pages)
      setPhotosTotal(firstPage.total)
    } catch (caught: unknown) {
      setDetailError(errorMessage(caught))
    } finally {
      setDetailLoading(false)
    }
  }, [])

  useEffect(() => {
    if (albumId !== null) void loadDetail(albumId)
    else if (smartId !== null) void loadSmartDetail(smartId)
    else {
      setAlbum(null)
      setActiveSmart(null)
      setDetailError(null)
      setOpenLogicalPhotoId(null)
    }
  }, [albumId, smartId, loadDetail, loadSmartDetail])

  const loadMorePhotos = async () => {
    if (photosPage >= photosPages) return
    if (albumId === null && smartId === null) return
    setPhotosLoadingMore(true)
    setPhotosLoadMoreError(null)
    try {
      const page =
        albumId !== null
          ? await getAlbumPhotos(albumId, { page: photosPage + 1, pageSize: ALBUM_PHOTO_PAGE_SIZE })
          : await getSmartAlbumPhotos(smartId as number, { page: photosPage + 1, pageSize: ALBUM_PHOTO_PAGE_SIZE })
      setPhotos((existing) => {
        const seen = new Set(existing.map((item) => item.id))
        return [...existing, ...page.items.filter((item) => !seen.has(item.id))]
      })
      setPhotosPage(page.page)
      setPhotosPages(page.pages)
      setPhotosTotal(page.total)
    } catch (caught: unknown) {
      setPhotosLoadMoreError(errorMessage(caught))
    } finally {
      setPhotosLoadingMore(false)
    }
  }

  const removeAlbum = async () => {
    if (albumId === null) return
    if (!window.confirm('确定删除这个相册吗？照片不会被删除。')) return
    setActionError(null)
    try {
      await deleteAlbum(albumId)
      window.location.hash = '#/albums'
      await loadAlbums()
    } catch (caught: unknown) {
      setActionError(errorMessage(caught))
    }
  }

  const removeSmart = async () => {
    if (smartId === null) return
    if (!window.confirm('确定删除这个智能相册吗？原始照片与标签不会受到任何影响。')) return
    setActionError(null)
    try {
      await deleteSmartAlbum(smartId)
      window.location.hash = '#/albums'
      await loadAlbums()
    } catch (caught: unknown) {
      setActionError(errorMessage(caught))
    }
  }

  const favoriteFor = (item: LogicalPhotoListItem) =>
    favorites.favoriteFor(item.id, item.representative.favorite)

  const toggleFavorite = async (item: LogicalPhotoListItem) => {
    await favorites.toggle(item.id, favoriteFor(item))
  }

  const inDetail = albumId !== null || smartId !== null
  const heading = albumId !== null ? album?.name ?? '相册' : smartId !== null ? activeSmart?.name ?? '智能相册' : '相册'
  const openIndex = openLogicalPhotoId !== null ? photos.findIndex((p) => p.id === openLogicalPhotoId) : -1

  return (
    <main className="main-content albums-page" data-view="albums">
      <div className="library-heading">
        <div>
          <p className="eyebrow">{smartId !== null ? 'SMART ALBUM · 动态相册' : 'PhotoLibrary · 精选合集'}</p>
          <h1>{heading}</h1>
          {!inDetail && (
            <p className="page-subtitle">支持按地点、标签、评分、媒体格式自动归集的「条件智能相册」，以及自由编排的「手动相册」。</p>
          )}
        </div>
        {!inDetail ? (
          <div className="heading-actions">
            <button type="button" className="button-secondary" onClick={() => setShowCreate(true)}>新建手动相册</button>
            <button type="button" className="button-primary" onClick={() => { setEditingSmart(null); setShowSmartDialog(true) }}>
              ＋ 新建智能相册
            </button>
          </div>
        ) : (
          photosTotal !== null && <p className="library-total">{photosTotal.toLocaleString()} 张照片</p>
        )}
      </div>

      {!inDetail ? (
        <>
          {listLoading && <p className="loading-state" role="status">正在加载相册…</p>}

          {!listLoading && listError && (
            <div className="error-state" role="alert">
              <h2>无法加载相册</h2>
              <p>{listError}</p>
              <button type="button" onClick={() => void loadAlbums()}>重试</button>
            </div>
          )}

          {!listLoading && !listError && (
            <>
              <section className="albums-section" aria-labelledby="smart-albums-heading">
                <div className="albums-section-head">
                  <div>
                    <h2 id="smart-albums-heading">条件智能相册</h2>
                    <span>根据规则实时动态聚合，新导入的照片若符合条件将自动归入</span>
                  </div>
                  <span className="library-total">{smartAlbums.length} 个</span>
                </div>

                {smartAlbums.length === 0 ? (
                  <div className="smart-empty-card">
                    <div>
                      <strong>还没有条件智能相册</strong>
                      <p>试试一键创建「★ 四星以上精选」「RAW 摄影原片」或指定地点/月份的自动合集。</p>
                    </div>
                    <button
                      type="button"
                      className="button-primary"
                      onClick={() => { setEditingSmart(null); setShowSmartDialog(true) }}
                    >
                      立即创建智能相册
                    </button>
                  </div>
                ) : (
                  <div className="collection-grid">
                    {smartAlbums.map((item) => {
                      const badges = describeSmartRules(item.rules, places, tags)
                      return (
                        <a key={item.id} className="collection-card smart-collection-card" href={`#/albums?smart=${item.id}`}>
                          <div className="collection-cover-wrap">
                            <CollectionCover cover={item.cover} name={item.name} />
                            <span className="smart-badge">智能规则</span>
                          </div>
                          <div className="collection-body">
                            <span className="collection-name">{item.name}</span>
                            <span className="collection-meta">{item.photo_count.toLocaleString()} 张匹配照片</span>
                            {badges.length > 0 && (
                              <div className="smart-rule-chips">
                                {badges.slice(0, 3).map((badge) => (
                                  <span key={badge}>{badge}</span>
                                ))}
                                {badges.length > 3 && <span>+{badges.length - 3}</span>}
                              </div>
                            )}
                            {item.description && <p className="collection-description">{item.description}</p>}
                          </div>
                        </a>
                      )
                    })}
                  </div>
                )}
              </section>

              <section className="albums-section" aria-labelledby="manual-albums-heading">
                <div className="albums-section-head">
                  <div>
                    <h2 id="manual-albums-heading">手动精选相册</h2>
                    <span>从照片库多选照片后自由加入的主题相册</span>
                  </div>
                  {listTotal !== null && <span className="library-total">{listTotal.toLocaleString()} 个</span>}
                </div>

                {albums.length === 0 ? (
                  <div className="places-empty">
                    <h2>还没有手动相册</h2>
                    <p>点击右上角「新建手动相册」，然后在照片库选择照片后加入相册。</p>
                  </div>
                ) : (
                  <>
                    <div className="collection-grid">
                      {albums.map((item) => (
                        <a key={item.id} className="collection-card" href={`#/albums/${item.id}`}>
                          <CollectionCover cover={item.cover} name={item.name} />
                          <div className="collection-body">
                            <span className="collection-name">{item.name}</span>
                            <span className="collection-meta">{item.photo_count.toLocaleString()} 张照片</span>
                            {item.description && <p className="collection-description">{item.description}</p>}
                          </div>
                        </a>
                      ))}
                    </div>
                    <PaginationFooter
                      shown={albums.length}
                      total={listTotal}
                      currentPage={listPage}
                      totalPages={listPages}
                      loadingMore={listLoadingMore}
                      loadMoreError={listLoadMoreError}
                      onLoadMore={() => void loadMoreAlbums()}
                      noun="albums"
                    />
                  </>
                )}
              </section>
            </>
          )}
        </>
      ) : (
        <>
          <a className="back-link" href="#/albums">← 返回全部相册</a>

          {detailLoading && <p className="loading-state" role="status">正在加载相册…</p>}

          {!detailLoading && detailError && (
            <div className="error-state" role="alert">
              <h2>无法加载这个相册</h2>
              <p>{detailError}</p>
              <button
                type="button"
                onClick={() => {
                  if (albumId !== null) void loadDetail(albumId)
                  else if (smartId !== null) void loadSmartDetail(smartId)
                }}
              >
                重试
              </button>
            </div>
          )}

          {!detailLoading && !detailError && (album || activeSmart) && (
            <>
              <div className="collection-detail-head">
                <div>
                  {(album?.description || activeSmart?.description) && (
                    <p className="collection-description">{album?.description ?? activeSmart?.description}</p>
                  )}
                  {activeSmart && (
                    <div className="smart-rule-chips smart-rule-chips-detail">
                      {describeSmartRules(activeSmart.rules, places, tags).map((badge) => (
                        <span key={badge}>{badge}</span>
                      ))}
                    </div>
                  )}
                  <p className="collection-meta">
                    {(album?.photo_count ?? activeSmart?.photo_count ?? 0).toLocaleString()} 张照片 · 创建于{' '}
                    {(album?.created_at ?? activeSmart?.created_at ?? '').slice(0, 10)}
                  </p>
                </div>
                <div className="collection-actions">
                  {activeSmart && (
                    <button
                      type="button"
                      className="button-secondary"
                      onClick={() => {
                        setEditingSmart(activeSmart)
                        setShowSmartDialog(true)
                      }}
                    >
                      修改规则
                    </button>
                  )}
                  <button
                    type="button"
                    className="button-secondary"
                    onClick={() => void (activeSmart ? removeSmart() : removeAlbum())}
                  >
                    {activeSmart ? '删除智能相册' : '删除相册'}
                  </button>
                </div>
              </div>
              {actionError && <p className="inline-error" role="alert">{actionError}</p>}

              {photos.length === 0 ? (
                <div className="places-empty">
                  <h2>{activeSmart ? '当前没有照片符合该智能规则' : '这个相册还没有照片'}</h2>
                  <p>{activeSmart ? '您可以点击「修改规则」调整筛选条件。' : '在照片库中选择照片，然后使用“加入相册”。'}</p>
                </div>
              ) : (
                <>
                  <div className="photo-grid" aria-label={`${heading} 中的照片`}>
                    {photos.map((item, index) => (
                      <PhotoCard
                        key={item.id}
                        logicalPhotoId={item.id}
                        photo={item.representative}
                        memberCount={item.member_count}
                        eager={index < 8}
                        favorite={favoriteFor(item)}
                        onToggleFavorite={() => void toggleFavorite(item)}
                        onOpen={() => setOpenLogicalPhotoId(item.id)}
                      />
                    ))}
                  </div>
                  <PaginationFooter
                    shown={photos.length}
                    total={photosTotal}
                    currentPage={photosPage}
                    totalPages={photosPages}
                    loadingMore={photosLoadingMore}
                    loadMoreError={photosLoadMoreError}
                    onLoadMore={() => void loadMorePhotos()}
                  />
                </>
              )}
            </>
          )}
        </>
      )}

      {showCreate && (
        <CreateAlbumDialog
          onClose={() => setShowCreate(false)}
          onCreated={(created) => {
            setShowCreate(false)
            window.location.hash = `#/albums/${created.id}`
            void loadAlbums()
          }}
        />
      )}

      {showSmartDialog && (
        <SmartAlbumDialog
          initial={editingSmart}
          places={places}
          tags={tags}
          onClose={() => { setShowSmartDialog(false); setEditingSmart(null) }}
          onSaved={(saved) => {
            setShowSmartDialog(false)
            setEditingSmart(null)
            window.location.hash = `#/albums?smart=${saved.id}`
            void loadAlbums()
            if (smartId === saved.id) void loadSmartDetail(saved.id)
          }}
        />
      )}

      {openLogicalPhotoId !== null && (
        <PhotoDetailDialog
          logicalPhotoId={openLogicalPhotoId}
          onClose={() => setOpenLogicalPhotoId(null)}
          onFavoriteChanged={(logicalPhotoId, favorite) => favorites.setFavoriteValue(logicalPhotoId, favorite)}
          onPrev={openIndex > 0 ? () => setOpenLogicalPhotoId(photos[openIndex - 1].id) : undefined}
          onNext={openIndex >= 0 && openIndex + 1 < photos.length ? () => setOpenLogicalPhotoId(photos[openIndex + 1].id) : undefined}
          positionLabel={openIndex >= 0 ? `${openIndex + 1} / ${photos.length}` : undefined}
        />
      )}
    </main>
  )
}
