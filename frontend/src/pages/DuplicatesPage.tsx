import { useCallback, useEffect, useState } from 'react'
import { resolveApiUrl } from '../api/client'
import { getDuplicates } from '../api/duplicates'
import type { DuplicateGroup } from '../api/duplicates'
import { PhotoDetailDialog } from '../components/PhotoDetailDialog'

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

export function DuplicatesPage({ active }: { active: boolean }) {
  const [groups, setGroups] = useState<DuplicateGroup[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [threshold, setThreshold] = useState(0.96)
  const [detailState, setDetailState] = useState<{ ids: number[]; index: number } | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const result = await getDuplicates(threshold)
      setGroups(result.items)
    } catch (caught: unknown) {
      setError(errorMessage(caught))
    } finally {
      setLoading(false)
    }
  }, [threshold])

  useEffect(() => {
    if (active) void load()
    else setDetailState(null)
  }, [active, load])

  return (
    <main className="main-content duplicates-page" data-view="duplicates">
      <div className="library-heading">
        <div>
          <p className="eyebrow">PhotoLibrary</p>
          <h1>查重</h1>
          <p className="page-subtitle">按文件内容与画面相似度查找重复照片；原始照片不会被自动删除</p>
        </div>
        <p className="library-total">{groups.length.toLocaleString()} 组</p>
      </div>

      <div className="duplicates-toolbar">
        <label className="autotag-field">
          相似阈值
          <input
            type="range"
            min={0.90}
            max={0.99}
            step={0.01}
            value={threshold}
            onChange={(event) => setThreshold(Number(event.target.value))}
          />
        </label>
        <span className="settings-note">{threshold.toFixed(2)}（越高越严格）</span>
        <button type="button" className="button-secondary" onClick={() => void load()} disabled={loading}>重新扫描</button>
      </div>

      {loading && <p className="loading-state" role="status">正在分析重复照片…</p>}
      {error && <p className="inline-error" role="alert">{error}</p>}
      {!loading && !error && groups.length === 0 && (
        <p className="empty-state">没有发现重复照片。相似阈值调低可以看到更多“看起来相似”的分组。</p>
      )}

      {!loading && groups.length > 0 && (
        <div className="duplicate-groups">
          {groups.map((group, index) => (
            <section className="duplicate-group" key={group.group_id || index}>
              <header className="duplicate-group-head">
                <div>
                  <h2>{group.kind === 'exact' ? '完全重复' : '相似照片'}</h2>
                  <span className="settings-note">
                    {group.items.length} 张{group.kind === 'similar' ? ' · 相似度 ' + Math.round((group.score || 0) * 100) + '%' : ''}
                  </span>
                </div>
                <span className="duplicate-hint">保留哪张由你决定，程序不会删除原图</span>
              </header>
              <div className="duplicate-grid">
                {group.items.map((item, itemIdx) => (
                  <button
                    type="button"
                    className="duplicate-item duplicate-item-btn"
                    key={item.logical_photo_id}
                    onClick={() =>
                      setDetailState({
                        ids: group.items.map((entry) => entry.logical_photo_id),
                        index: itemIdx,
                      })
                    }
                    title={`点击查看 ${item.file_name} 详情与路径`}
                  >
                    {item.representative.thumbnail_url ? (
                      <img
                        src={resolveApiUrl(item.representative.thumbnail_url)}
                        alt={item.file_name}
                        loading="lazy"
                      />
                    ) : (
                      <div className="duplicate-thumb-empty">无预览</div>
                    )}
                    <span className="duplicate-name">{item.file_name}</span>
                    <span className="settings-note">{item.capture_time?.slice(0, 10) ?? '日期未知'}</span>
                  </button>
                ))}
              </div>
            </section>
          ))}
        </div>
      )}

      {detailState !== null && detailState.ids[detailState.index] !== undefined && (
        <PhotoDetailDialog
          logicalPhotoId={detailState.ids[detailState.index]}
          onClose={() => setDetailState(null)}
          onPrev={
            detailState.index > 0
              ? () => setDetailState((cur) => (cur ? { ...cur, index: cur.index - 1 } : null))
              : undefined
          }
          onNext={
            detailState.index + 1 < detailState.ids.length
              ? () => setDetailState((cur) => (cur ? { ...cur, index: cur.index + 1 } : null))
              : undefined
          }
          positionLabel={`组内 ${detailState.index + 1} / ${detailState.ids.length}`}
        />
      )}
    </main>
  )
}