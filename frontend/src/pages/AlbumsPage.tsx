import { useCallback, useEffect, useState } from 'react'
import {
  createAlbum,
  deleteAlbum,
  getAlbum,
  getAlbumPhotos,
  getAlbums,
} from '../api/albums'
import { resolveApiUrl } from '../api/client'
import { PaginationFooter } from '../components/PaginationFooter'
import { PhotoCard } from '../components/PhotoCard'
import { PhotoDetailDialog } from '../components/PhotoDetailDialog'
import { useFavoriteToggle } from '../hooks/useFavoriteToggle'
import type { AlbumItem } from '../types/album'
import type { LogicalPhotoListItem } from '../types/logicalPhoto'

const ALBUM_PAGE_SIZE = 24
const ALBUM_PHOTO_PAGE_SIZE = 50

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

function coverUrl(album: AlbumItem): string | null {
  const path = album.cover?.representative.thumbnail_url
  if (!path) return null
  try {
    return resolveApiUrl(path)
  } catch {
    return null
  }
}

function AlbumCover({ album }: { album: AlbumItem }) {
  const url = coverUrl(album)
  if (!url) return <div className="collection-cover collection-cover-empty">暂无封面</div>
  return <img className="collection-cover" src={url} alt={`${album.name} 封面`} loading="lazy" />
}

interface AlbumDialogProps {
  onClose: () => void
  onCreated: (album: AlbumItem) => void
}

function CreateAlbumDialog({ onClose, onCreated }: AlbumDialogProps) {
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
          <h2 id="create-album-title">新建相册</h2>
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
          <div className="modal-actions">
            <button type="button" className="button-secondary" onClick={onClose}>取消</button>
            <button type="submit" disabled={saving || !name.trim()}>{saving ? '创建中…' : '创建相册'}</button>
          </div>
        </form>
      </section>
    </div>
  )
}

export function AlbumsPage({ active, albumId }: { active: boolean; albumId: number | null }) {
  const [albums, setAlbums] = useState<AlbumItem[]>([])
  const [listPage, setListPage] = useState(0)
  const [listPages, setListPages] = useState(0)
  const [listTotal, setListTotal] = useState<number | null>(null)
  const [listLoading, setListLoading] = useState(true)
  const [listError, setListError] = useState<string | null>(null)
  const [listLoadingMore, setListLoadingMore] = useState(false)
  const [listLoadMoreError, setListLoadMoreError] = useState<string | null>(null)
  const [showCreate, setShowCreate] = useState(false)

  const [album, setAlbum] = useState<AlbumItem | null>(null)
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
  }, [active])

  const loadAlbums = useCallback(async () => {
    setListLoading(true)
    setListError(null)
    try {
      const page = await getAlbums({ page: 1, pageSize: ALBUM_PAGE_SIZE })
      setAlbums(page.items)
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

  useEffect(() => {
    if (albumId !== null) void loadDetail(albumId)
  }, [albumId, loadDetail])

  const loadMorePhotos = async () => {
    if (albumId === null || photosPage >= photosPages) return
    setPhotosLoadingMore(true)
    setPhotosLoadMoreError(null)
    try {
      const page = await getAlbumPhotos(albumId, { page: photosPage + 1, pageSize: ALBUM_PHOTO_PAGE_SIZE })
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

  const favoriteFor = (item: LogicalPhotoListItem) =>
    favorites.favoriteFor(item.id, item.representative.favorite)

  const toggleFavorite = async (item: LogicalPhotoListItem) => {
    await favorites.toggle(item.id, favoriteFor(item))
  }

  const heading = albumId === null ? '相册' : album?.name ?? '相册'

  return (
    <main className="main-content albums-page" data-view="albums">
      <div className="library-heading">
        <div>
          <p className="eyebrow">PhotoLibrary</p>
          <h1>{heading}</h1>
        </div>
        {albumId === null
          ? listTotal !== null && (
              <p className="library-total">{listTotal.toLocaleString()} 个相册</p>
            )
          : photosTotal !== null && <p className="library-total">{photosTotal.toLocaleString()} 张照片</p>}
      </div>

      {albumId === null ? (
        <>
          <div className="page-toolbar">
            <button type="button" className="button-primary" onClick={() => setShowCreate(true)}>新建相册</button>
          </div>

          {listLoading && <p className="loading-state" role="status">正在加载相册…</p>}

          {!listLoading && listError && (
            <div className="error-state" role="alert">
              <h2>无法加载相册</h2>
              <p>{listError}</p>
              <button type="button" onClick={() => void loadAlbums()}>重试</button>
            </div>
          )}

          {!listLoading && !listError && (
            albums.length === 0 ? (
              <div className="places-empty">
                <h2>还没有相册</h2>
                <p>先新建相册，然后在照片库的选择工具栏中添加照片。</p>
              </div>
            ) : (
              <>
                <div className="collection-grid">
                  {albums.map((item) => (
                    <a key={item.id} className="collection-card" href={`#/albums/${item.id}`}>
                      <AlbumCover album={item} />
                      <div className="collection-body">
                        <span className="collection-name">{item.name}</span>
                        <span className="collection-meta">{item.photo_count} 张照片</span>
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
            )
          )}
        </>
      ) : (
        <>
          <a className="back-link" href="#/albums">← 全部相册</a>

          {detailLoading && <p className="loading-state" role="status">正在加载相册…</p>}

          {!detailLoading && detailError && (
            <div className="error-state" role="alert">
              <h2>无法加载这个相册</h2>
              <p>{detailError}</p>
              <button type="button" onClick={() => void loadDetail(albumId)}>重试</button>
            </div>
          )}

          {!detailLoading && !detailError && album && (
            <>
              <div className="collection-detail-head">
                <div>
                  {album.description && <p className="collection-description">{album.description}</p>}
                  <p className="collection-meta">
                    {album.photo_count} 张照片 · 创建于 {album.created_at.slice(0, 10)}
                  </p>
                </div>
                <div className="collection-actions">
                  <button type="button" className="button-secondary" onClick={() => void removeAlbum()}>删除相册</button>
                </div>
              </div>
              {actionError && <p className="inline-error" role="alert">{actionError}</p>}

              {photos.length === 0 ? (
                <div className="places-empty">
                  <h2>这个相册还没有照片</h2>
                  <p>在照片库中选择照片，然后使用“添加到相册”。</p>
                </div>
              ) : (
                <>
                  <div className="photo-grid" aria-label={`${album.name} 中的照片`}>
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

      {openLogicalPhotoId !== null && (
        <PhotoDetailDialog
          logicalPhotoId={openLogicalPhotoId}
          onClose={() => setOpenLogicalPhotoId(null)}
          onFavoriteChanged={(logicalPhotoId, favorite) => favorites.setFavoriteValue(logicalPhotoId, favorite)}
        />
      )}
    </main>
  )
}