import { useEffect, useRef, useState } from 'react'
import { getImportJob, startImport } from '../api/library'
import { getOrganizeJob, startOrganize, updateLibrarySettings } from '../api/libraryAdmin'

interface FirstRunDialogProps {
  onClose: () => void
  onDone: () => void
}

type Stage = 'form' | 'running' | 'done' | 'error'

export function FirstRunDialog({ onClose, onDone }: FirstRunDialogProps) {
  const [path, setPath] = useState('')
  const [stage, setStage] = useState<Stage>('form')
  const [message, setMessage] = useState('')
  const [summary, setSummary] = useState<string | null>(null)
  const [organizeOption, setOrganizeOption] = useState(false)
  const timer = useRef<number | null>(null)
  const organizeTimer = useRef<number | null>(null)

  useEffect(() => () => {
    if (timer.current !== null) window.clearInterval(timer.current)
    if (organizeTimer.current !== null) window.clearInterval(organizeTimer.current)
  }, [])

  const finishImport = async (
    counts: { new?: number; logical_photos?: number; thumbnail_generated?: number },
    root: string,
  ) => {
    const base =
      '索引完成：新增 ' + (counts.new ?? 0) + ' 张，逻辑照片 ' + (counts.logical_photos ?? 0) +
      '，预览图 ' + (counts.thumbnail_generated ?? 0) + ' 张'
    if (!organizeOption) {
      setStage('done')
      setSummary(base + '。')
      return
    }
    setMessage('正在按拍摄日期整理文件夹根目录中的照片…')
    try {
      const job = await startOrganize({ source_path: root, scope: 'loose', mode: 'move', library_root: root })
      const tick = async () => {
        try {
          const current = await getOrganizeJob(job.job_id)
          if (current.status === 'done') {
            if (organizeTimer.current !== null) window.clearInterval(organizeTimer.current)
            organizeTimer.current = null
            setStage('done')
            setSummary(base + '；按拍摄日期整理 ' + (current.result?.organized ?? 0) + ' 个文件。')
          } else if (current.status === 'failed') {
            if (organizeTimer.current !== null) window.clearInterval(organizeTimer.current)
            organizeTimer.current = null
            setStage('done')
            setSummary(base + '；按日期整理失败：' + (current.error ?? '未知错误'))
          } else {
            setMessage('正在整理文件并更新索引…')
          }
        } catch {
          // keep polling
        }
      }
      void tick()
      organizeTimer.current = window.setInterval(() => { void tick() }, 900)
    } catch (caught: unknown) {
      setStage('done')
      setSummary(base + '；按日期整理跳过：' + (caught instanceof Error ? caught.message : '未知错误'))
    }
  }

  const start = async () => {
    const root = path.trim()
    if (!root || stage === 'running') return
    setStage('running')
    setSummary(null)
    setMessage('正在绑定图库文件夹…')
    try {
      await updateLibrarySettings({ library_root: root })
      setMessage('正在扫描照片并建立索引…')
      const job = await startImport({ path: root, generate_thumbnails: true, group: true })
      const tick = async () => {
        try {
          const current = await getImportJob(job.job_id)
          if (current.status === 'done') {
            if (timer.current !== null) window.clearInterval(timer.current)
            timer.current = null
            await finishImport(current.counts, root)
          } else if (current.status === 'failed') {
            if (timer.current !== null) window.clearInterval(timer.current)
            timer.current = null
            setStage('error')
            setMessage(current.error ?? '导入失败，请检查文件夹后重试。')
          } else if (current.stage === 'thumbnails') {
            setMessage('正在生成预览图…')
          } else if (current.stage === 'grouping') {
            setMessage('正在归组 RAW/JPG…')
          } else {
            setMessage('正在扫描照片…')
          }
        } catch {
          // keep polling
        }
      }
      void tick()
      timer.current = window.setInterval(() => { void tick() }, 900)
    } catch (caught: unknown) {
      setStage('error')
      setMessage(caught instanceof Error ? caught.message : '未知接口错误')
    }
  }

  return (
    <div className="modal-backdrop" onClick={(event) => { if (event.target === event.currentTarget && stage !== 'running') onClose() }}>
      <section className="modal first-run-modal" role="dialog" aria-modal="true" aria-labelledby="first-run-title">
        <header className="modal-header">
          <div>
            <p className="modal-kicker">本地优先 · 原始照片只读</p>
            <h2 id="first-run-title">欢迎使用 PhotoLibrary</h2>
          </div>
          {stage !== 'running' && (
            <button type="button" className="detail-close" onClick={onClose}>稍后再说</button>
          )}
        </header>

        <div className="modal-body">
          <p className="first-run-lead">
            选择你的照片文件夹，PhotoLibrary 会建立索引、生成独立预览图，并按拍摄时间组织浏览；不会移动、复制或修改原始照片。
          </p>
          <label className="first-run-field">
            照片文件夹
            <input
              value={path}
              onChange={(event) => setPath(event.target.value)}
              placeholder="例如：D:\Photos\Library"
              autoComplete="off"
              disabled={stage === 'running'}
            />
          </label>
          <ul className="first-run-steps">
            <li>扫描文件夹并读取 EXIF 拍摄信息</li>
            <li>为没有预览的照片生成 WebP 缩略图</li>
            <li>自动归组同一张照片的 RAW 与 JPG</li>
          </ul>
          <label className="first-run-checkbox">
            <input
              type="checkbox"
              checked={organizeOption}
              onChange={(event) => setOrganizeOption(event.target.checked)}
              disabled={stage === 'running'}
            />
            <span>导入完成后，把文件夹根目录里的照片按拍摄日期整理到日期文件夹（移动；同名文件不会覆盖）</span>
          </label>

          {stage === 'running' && (
            <p className="first-run-status" role="status">
              {message}
              <span className="import-spinner" aria-hidden="true" />
            </p>
          )}
          {stage === 'done' && summary && <p className="import-done" role="status">{summary}</p>}
          {stage === 'error' && <p className="modal-error" role="alert">{message}</p>}
        </div>

        <footer className="modal-footer">
          {stage === 'done' ? (
            <button type="button" className="button-primary" onClick={onDone}>进入照片库</button>
          ) : stage === 'running' ? (
            <button type="button" className="button-secondary" disabled>正在建立索引（请稍候）</button>
          ) : (
            <>
              <button type="button" className="button-secondary" onClick={onClose}>取消</button>
              <button type="button" className="button-primary" onClick={() => void start()} disabled={!path.trim()}>
                {stage === 'error' ? '重试' : '开始使用'}
              </button>
            </>
          )}
        </footer>
      </section>
    </div>
  )
}