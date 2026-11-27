import { useEffect, useRef, useState } from 'react'
import { getImportJob, previewImport, startImport } from '../api/library'
import { getLibrarySettings } from '../api/libraryAdmin'
import type { ImportJob, ImportPreview } from '../api/library'

const RECENT_PATHS_KEY = 'photolibrary.importPaths'
const POLL_INTERVAL_MS = 900

type Stage = ImportJob['stage']

const STAGE_LABELS: Record<Stage, string> = {
  queued: '排队中',
  scanning: '扫描照片',
  thumbnails: '生成预览图',
  grouping: '归组 RAW/JPG',
  done: '完成',
  failed: '失败',
}

function readRecentPaths(): string[] {
  try {
    const raw = window.localStorage.getItem(RECENT_PATHS_KEY)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === 'string').slice(0, 5) : []
  } catch {
    return []
  }
}

function rememberPath(path: string): string[] {
  const next = [path, ...readRecentPaths().filter((item) => item !== path)].slice(0, 5)
  try {
    window.localStorage.setItem(RECENT_PATHS_KEY, JSON.stringify(next))
  } catch {
    // ignore storage failures
  }
  return next
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

interface ImportPhotosDialogProps {
  onClose: () => void
  onDone: () => void
}

export function ImportPhotosDialog({ onClose, onDone }: ImportPhotosDialogProps) {
  const [path, setPath] = useState('')
  const [recentPaths, setRecentPaths] = useState<string[]>(() => readRecentPaths())
  const [boundRoot, setBoundRoot] = useState<string | null>(null)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [checking, setChecking] = useState(false)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [generateThumbnails, setGenerateThumbnails] = useState(true)
  const [groupPhotos, setGroupPhotos] = useState(true)
  const [job, setJob] = useState<ImportJob | null>(null)
  const [jobError, setJobError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const pollTimer = useRef<number | null>(null)

  useEffect(() => {
    getLibrarySettings()
      .then((value) => {
        setBoundRoot(value.library_root)
        setPath((current) => current || value.library_root || '')
      })
      .catch(() => {})
  }, [])

  const running = job !== null && (job.status === 'queued' || job.status === 'running')
  const finished = job !== null && job.status === 'done'
  const failed = job !== null && job.status === 'failed'

  useEffect(() => {
    if (!running || !job) return
    const tick = async () => {
      try {
        const next = await getImportJob(job.job_id)
        setJob(next)
      } catch {
        // transient polling errors are ignored; the next tick retries
      }
    }
    pollTimer.current = window.setInterval(() => { void tick() }, POLL_INTERVAL_MS)
    return () => {
      if (pollTimer.current !== null) window.clearInterval(pollTimer.current)
      pollTimer.current = null
    }
  }, [running, job])

  const checkFolder = async () => {
    const trimmed = path.trim()
    if (!trimmed || checking) return
    setChecking(true)
    setPreviewError(null)
    setPreview(null)
    try {
      const result = await previewImport(trimmed)
      setPreview(result)
      if (result.exists && result.is_directory) {
        setRecentPaths(rememberPath(result.path))
      }
    } catch (caught: unknown) {
      setPreviewError(errorMessage(caught))
    } finally {
      setChecking(false)
    }
  }

  const start = async () => {
    const trimmed = path.trim()
    if (!trimmed || starting || running) return
    setStarting(true)
    setJobError(null)
    try {
      const created = await startImport({
        path: trimmed,
        generate_thumbnails: generateThumbnails,
        group: groupPhotos,
      })
      const initial = await getImportJob(created.job_id).catch(() => null)
      setJob(initial ?? {
        job_id: created.job_id,
        path: trimmed,
        status: 'queued',
        stage: 'queued',
        created_at: new Date().toISOString(),
        finished_at: null,
        counts: {},
        error: null,
      })
      setRecentPaths(rememberPath(trimmed))
    } catch (caught: unknown) {
      setJobError(errorMessage(caught))
    } finally {
      setStarting(false)
    }
  }

  const stageIndex = (stage: Stage | undefined): number => {
    if (stage === 'scanning' || stage === 'queued') return 1
    if (stage === 'thumbnails') return 2
    if (stage === 'grouping') return 3
    if (stage === 'done') return 4
    return 1
  }
  const currentStage = stageIndex(job?.stage)
  const previewReady = preview?.exists && preview.is_directory && preview.media_files > 0

  return (
    <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget && !running) onClose() }}>
      <section className="modal modal-wide import-modal" role="dialog" aria-modal="true" aria-labelledby="import-title">
        <header className="modal-header">
          <div>
            <p className="modal-kicker">本地文件夹 · 原文件只读</p>
            <h2 id="import-title">导入照片</h2>
          </div>
          <button type="button" className="detail-close" onClick={onClose} disabled={running}>关闭</button>
        </header>

        <div className="modal-body">
          <p className="import-intro">
            填入本机的照片文件夹路径，PhotoLibrary 会增量索引这里的照片并生成独立预览图；不会移动、复制或修改原始照片。
          </p>

          <div className="import-path-row">
            <label className="import-path-label">
              照片文件夹
              <input
                value={path}
                onChange={(event) => {
                  setPath(event.target.value)
                  setPreview(null)
                  setPreviewError(null)
                }}
                placeholder="例如：D:\\Photos\\2026-日本旅行"
                disabled={running}
                autoFocus
              />
            </label>
            <button type="button" className="button-secondary" onClick={() => void checkFolder()} disabled={checking || running || !path.trim()}>
              {checking ? '检查中…' : '检查文件夹'}
            </button>
          </div>

          {boundRoot && (
            <p className="settings-note">当前绑定的图库：{boundRoot}</p>
          )}

          {recentPaths.length > 0 && !running && (
            <div className="import-recent">
              <span>最近导入：</span>
              {recentPaths.map((item) => (
                <button key={item} type="button" className="import-recent-chip" onClick={() => setPath(item)} title={item}>
                  {item}
                </button>
              ))}
            </div>
          )}

          {previewError && <p className="modal-error" role="alert">{previewError}</p>}

          {preview && !preview.exists && (
            <p className="modal-error">路径不存在，请确认文件夹路径。</p>
          )}
          {preview && preview.exists && !preview.is_directory && (
            <p className="modal-error">这个路径不是文件夹。</p>
          )}
          {preview && preview.exists && preview.is_directory && (
            <div className="import-preview">
              <div className="import-preview-head">
                <strong>{preview.path}</strong>
                <span className={preview.media_files > 0 ? 'import-preview-ok' : 'import-preview-empty'}>
                  {preview.media_files > 0 ? `找到 ${preview.media_files.toLocaleString()} 个照片文件` : '没有找到支持的照片'}
                </span>
              </div>
              <div className="import-preview-stats">
                <span>标准图片 <strong>{preview.standard_images}</strong></span>
                <span>RAW <strong>{preview.raw_images}</strong></span>
                <span>编辑媒体 <strong>{preview.edited_media}</strong></span>
                <span>侧车文件 <strong>{preview.sidecars}</strong></span>
              </div>
            </div>
          )}

          {!job && (
            <div className="import-options">
              <label className="import-option">
                <input type="checkbox" checked={generateThumbnails} onChange={(event) => setGenerateThumbnails(event.target.checked)} />
                <span>
                  <strong>生成预览图</strong>
                  <small>为没有预览的照片生成 WebP 缩略图，照片墙才能显示。</small>
                </span>
              </label>
              <label className="import-option">
                <input type="checkbox" checked={groupPhotos} onChange={(event) => setGroupPhotos(event.target.checked)} />
                <span>
                  <strong>归组 RAW/JPG</strong>
                  <small>把同一张照片的 RAW 与 JPG 合并成一张逻辑照片。</small>
                </span>
              </label>
            </div>
          )}

          {job && (
            <div className="import-progress">
              <ol className="import-steps">
                {['扫描照片', '生成预览图', '归组', '完成'].map((label, index) => (
                  <li key={label} className={currentStage > index + 1 ? 'import-step import-step-done' : currentStage === index + 1 ? 'import-step import-step-active' : 'import-step'}>
                    <span>{index + 1}</span>
                    {label}
                  </li>
                ))}
              </ol>
              <p className="import-stage-text">
                {running ? `正在${STAGE_LABELS[job.stage] ?? '处理'}…` : STAGE_LABELS[job.stage] ?? ''}
                {running && <span className="import-spinner" aria-hidden="true" />}
              </p>
              <div className="import-counts">
                <span>扫描文件 <strong>{job.counts.scanned_files ?? 0}</strong></span>
                <span>新增 <strong>{job.counts.new ?? 0}</strong></span>
                <span>已更新 <strong>{job.counts.updated ?? 0}</strong></span>
                <span>预览图 <strong>{job.counts.thumbnail_generated ?? 0}</strong></span>
                <span>逻辑照片 <strong>{job.counts.logical_photos ?? 0}</strong></span>
              </div>
              {finished && (
                <p className="import-done" role="status">
                  导入完成：新增 {job.counts.new ?? 0} 张照片，{job.counts.thumbnail_generated ?? 0} 张预览图，归组 {job.counts.logical_photos ?? 0} 张逻辑照片。
                </p>
              )}
              {failed && <p className="modal-error" role="alert">{job.error ?? '导入失败，请检查路径后重试。'}</p>}
            </div>
          )}

          {jobError && <p className="modal-error" role="alert">{jobError}</p>}
        </div>

        <footer className="modal-footer">
          {!job && (
            <>
              <button type="button" className="button-secondary" onClick={onClose}>取消</button>
              <button type="button" className="button-primary" onClick={() => void start()} disabled={starting || running || !path.trim()}>
                {starting ? '正在开始…' : '开始导入'}
              </button>
            </>
          )}
          {job && running && (
            <button type="button" className="button-secondary" disabled>
              正在导入（请稍候）
            </button>
          )}
          {job && (finished || failed) && (
            <>
              <button type="button" className="button-secondary" onClick={onClose}>关闭</button>
              {finished && (
                <button type="button" className="button-primary" onClick={onDone}>完成，刷新照片库</button>
              )}
            </>
          )}
        </footer>
      </section>
    </div>
  )
}