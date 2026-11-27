import { useEffect, useRef, useState } from 'react'
import {
  getLibrarySettings,
  getOrganizeJob,
  previewOrganize,
  startOrganize,
} from '../api/libraryAdmin'
import type { LibrarySettings, OrganizeJob, OrganizePreview } from '../api/libraryAdmin'

const POLL_INTERVAL_MS = 900

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '未知接口错误'
}

interface OrganizePhotosDialogProps {
  onClose: () => void
  onDone: () => void
}

export function OrganizePhotosDialog({ onClose, onDone }: OrganizePhotosDialogProps) {
  const [librarySettings, setLibrarySettings] = useState<LibrarySettings | null>(null)
  const [loadingSettings, setLoadingSettings] = useState(true)
  const [source, setSource] = useState('')
  const [scope, setScope] = useState<'loose' | 'source'>('loose')
  const [mode, setMode] = useState<'copy' | 'move'>('move')
  const [preview, setPreview] = useState<OrganizePreview | null>(null)
  const [previewing, setPreviewing] = useState(false)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const [job, setJob] = useState<OrganizeJob | null>(null)
  const [jobError, setJobError] = useState<string | null>(null)
  const pollTimer = useRef<number | null>(null)

  const root = librarySettings?.library_root ?? null
  const running = job !== null && (job.status === 'queued' || job.status === 'running')
  const finished = job?.status === 'done'
  const failed = job?.status === 'failed'

  useEffect(() => {
    getLibrarySettings()
      .then((value) => {
        setLibrarySettings(value)
        if (value.library_root) setSource(value.library_root)
      })
      .catch(() => {})
      .finally(() => setLoadingSettings(false))
  }, [])

  useEffect(() => {
    if (!running || !job) return
    const tick = async () => {
      try {
        setJob(await getOrganizeJob(job.job_id))
      } catch {
        // retry on next tick
      }
    }
    pollTimer.current = window.setInterval(() => { void tick() }, POLL_INTERVAL_MS)
    return () => {
      if (pollTimer.current !== null) window.clearInterval(pollTimer.current)
      pollTimer.current = null
    }
  }, [running, job])

  const runPreview = async () => {
    if (!root || previewing) return
    setPreviewing(true)
    setPreviewError(null)
    try {
      setPreview(await previewOrganize({
        source_path: source.trim() || undefined,
        scope,
        library_root: root,
      }))
    } catch (caught: unknown) {
      setPreviewError(errorMessage(caught))
    } finally {
      setPreviewing(false)
    }
  }

  const start = async () => {
    if (!root || starting || running) return
    setStarting(true)
    setJobError(null)
    try {
      const created = await startOrganize({
        source_path: source.trim() || undefined,
        scope,
        mode,
        library_root: root,
      })
      const initial = await getOrganizeJob(created.job_id).catch(() => null)
      setJob(initial ?? {
        job_id: created.job_id,
        status: 'queued',
        stage: 'queued',
        source: source.trim() || root,
        target: root,
        mode,
        counts: {},
        result: null,
        error: null,
        created_at: new Date().toISOString(),
        finished_at: null,
      })
    } catch (caught: unknown) {
      setJobError(errorMessage(caught))
    } finally {
      setStarting(false)
    }
  }

  return (
    <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget && !running) onClose() }}>
      <section className="modal modal-wide organize-modal" role="dialog" aria-modal="true" aria-labelledby="organize-title">
        <header className="modal-header">
          <div>
            <p className="modal-kicker">按拍摄时间归档 · 原文件可追溯</p>
            <h2 id="organize-title">按拍摄日期整理</h2>
          </div>
          <button type="button" className="detail-close" onClick={onClose} disabled={running}>关闭</button>
        </header>

        <div className="modal-body">
          {loadingSettings ? (
            <p className="loading-state" role="status">正在读取图库设置…</p>
          ) : !root ? (
            <div className="organize-empty">
              <p>还没有绑定图库文件夹。请先在「设置」中绑定一个文件夹，再把照片放进去整理。</p>
              <button type="button" className="button-primary" onClick={() => { window.location.hash = '#/settings'; onClose() }}>
                去设置绑定图库
              </button>
            </div>
          ) : (
            <>
              <div className="organize-target">
                <span>图库文件夹</span>
                <strong>{root}</strong>
              </div>
              <p className="organize-note">
                读取照片的 EXIF 拍摄时间（不是文件修改时间），移动到 <code>YYYY/YYYY-MM-DD/</code> 子文件夹；没有拍摄时间信息的照片放入 <code>未识别日期/</code>。
                不会覆盖同名文件；每次操作会生成整理清单，移动模式可从清单追溯。
              </p>

              <div className="organize-form-row">
                <label>
                  要整理的位置
                  <input value={source} onChange={(event) => setSource(event.target.value)} placeholder={root} disabled={running} />
                </label>
                <label>
                  范围
                  <select value={scope} onChange={(event) => { setScope(event.target.value as 'loose' | 'source'); setPreview(null) }} disabled={running}>
                    <option value="loose">图库根目录里的散落照片</option>
                    <option value="source">整个文件夹（含子文件夹）</option>
                  </select>
                </label>
                <label>
                  方式
                  <select value={mode} onChange={(event) => setMode(event.target.value as 'copy' | 'move')} disabled={running}>
                    <option value="move">移动（整理到日期文件夹）</option>
                    <option value="copy">复制（源文件保留）</option>
                  </select>
                </label>
              </div>

              <div className="organize-actions">
                <button type="button" className="button-secondary" onClick={() => void runPreview()} disabled={previewing || running}>
                  {previewing ? '正在分析…' : '预览整理结果'}
                </button>
                <button type="button" className="button-primary" onClick={() => void start()} disabled={starting || running || !preview || preview.total === 0}>
                  {starting ? '正在开始…' : `开始整理${preview ? `（${preview.total - preview.conflicts} 张）` : ''}`}
                </button>
              </div>

              {previewError && <p className="modal-error" role="alert">{previewError}</p>}

              {preview && (
                <div className="organize-preview">
                  <div className="organize-preview-stats">
                    <span>共 <strong>{preview.total}</strong> 个文件</span>
                    <span>有拍摄日期 <strong>{preview.dated}</strong></span>
                    <span>无日期 <strong>{preview.undated}</strong></span>
                    {preview.conflicts > 0 && <span className="organize-warn">冲突 <strong>{preview.conflicts}</strong></span>}
                    {preview.already_in_place > 0 && <span>已在日期文件夹 <strong>{preview.already_in_place}</strong></span>}
                  </div>
                  {preview.by_date.length > 0 && (
                    <ul className="organize-date-list">
                      {preview.by_date.slice(0, 10).map((item) => (
                        <li key={item.date}>
                          <span>{item.date}</span>
                          <strong>{item.count} 张</strong>
                        </li>
                      ))}
                    </ul>
                  )}
                  <p className="settings-note">整理前会逐张核对；同名目标文件不会被覆盖。</p>
                </div>
              )}

              {job && (
                <div className="organize-progress">
                  <p className="organize-stage">
                    {running ? (job.stage === 'organizing' ? '正在整理文件…' : '正在更新索引 / 预览图…') : finished ? '整理完成' : '整理失败'}
                    {running && <span className="import-spinner" aria-hidden="true" />}
                  </p>
                  <div className="import-counts">
                    <span>已整理 <strong>{job.result?.organized ?? job.counts.organized ?? 0}</strong></span>
                    <span>移动 <strong>{job.result?.moved ?? 0}</strong></span>
                    <span>复制 <strong>{job.result?.copied ?? 0}</strong></span>
                    <span>无日期 <strong>{job.result?.undated ?? 0}</strong></span>
                    <span>跳过冲突 <strong>{job.result?.skipped_conflict ?? 0}</strong></span>
                  </div>
                  {finished && job.result && (
                    <p className="import-done" role="status">
                      整理完成：{job.result.organized} 个文件已按拍摄日期归档；操作清单：{job.result.manifest_path ?? '已生成'}。
                    </p>
                  )}
                  {failed && <p className="modal-error" role="alert">{job.error ?? '整理失败，请检查文件夹后重试。'}</p>}
                </div>
              )}

              {jobError && <p className="modal-error" role="alert">{jobError}</p>}
            </>
          )}
        </div>

        <footer className="modal-footer">
          {running ? (
            <button type="button" className="button-secondary" disabled>正在整理（请稍候）</button>
          ) : finished || failed ? (
            <>
              <button type="button" className="button-secondary" onClick={onClose}>关闭</button>
              {finished && <button type="button" className="button-primary" onClick={onDone}>完成，刷新照片库</button>}
            </>
          ) : (
            <button type="button" className="button-secondary" onClick={onClose}>取消</button>
          )}
        </footer>
      </section>
    </div>
  )
}
