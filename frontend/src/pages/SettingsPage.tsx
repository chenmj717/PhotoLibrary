import { useCallback, useEffect, useRef, useState } from 'react'
import { getImportJob, startImport } from '../api/library'
import { createBackup, getBackups, getLibrarySettings, getMissingSummary, purgeMissingPhotos, restoreBackup, updateLibrarySettings } from '../api/libraryAdmin'
import type { MissingSummary } from '../api/libraryAdmin'
import { buildEmbeddings, getEmbeddingJob } from '../api/search'
import type { EmbeddingJob } from '../api/search'
import {
  getAutoTagRunJob,
  getAutoTagStatus,
  getModelDownloadJob,
  startAutoTagRun,
  startModelDownload,
} from '../api/autoTagging'
import type { AutoTagRunJob, AutoTagStatus, ModelDownloadJob } from '../api/autoTagging'
import type { BackupItem } from '../api/libraryAdmin'
import type { LibrarySettings } from '../api/libraryAdmin'
import { getSettings } from '../api/settings'
import { OrganizePhotosDialog } from '../components/OrganizePhotosDialog'
import type { SettingsInfo } from '../types/settings'

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '未知'
  const units = ['bytes', 'KB', 'MB', 'GB']
  let value = bytes
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit += 1
  }
  return unit === 0 ? `${value} 字节` : `${value.toFixed(1)} ${units[unit]}`
}

const MAINTENANCE_COMMANDS: { label: string; command: string }[] = [
  { label: '同步照片目录', command: String.raw`.\.venv\Scripts\python.exe scripts\sync_library.py "照片根目录"` },
  { label: '生成预览图', command: String.raw`.\.venv\Scripts\python.exe scripts\generate_thumbnails.py` },
  { label: '归组 RAW/JPG', command: String.raw`.\.venv\Scripts\python.exe scripts\group_logical_photos.py --apply` },
  { label: '逆地理编码（需手动开启）', command: String.raw`$env:PHOTOLIBRARY_GEOCODING_ENABLED="1"; .\.venv\Scripts\python.exe scripts\geocode_locations.py --apply` },
  { label: '时间上下文地点建议', command: String.raw`.\.venv\Scripts\python.exe scripts\suggest_time_context_locations.py --apply` },
]

export function SettingsPage({ active }: { active: boolean }) {
  const [settings, setSettings] = useState<SettingsInfo | null>(null)
  const [librarySettings, setLibrarySettings] = useState<LibrarySettings | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [rootInput, setRootInput] = useState('')
  const [remapExisting, setRemapExisting] = useState(false)
  const [savingRoot, setSavingRoot] = useState(false)
  const [rootMessage, setRootMessage] = useState<string | null>(null)
  const [rootError, setRootError] = useState<string | null>(null)
  const [scanning, setScanning] = useState(false)
  const [scanMessage, setScanMessage] = useState<string | null>(null)
  const [organizeOpen, setOrganizeOpen] = useState(false)
  const autoTagTimer = useRef<number | null>(null)
  const runTimer = useRef<number | null>(null)
  const [autoTag, setAutoTag] = useState<AutoTagStatus | null>(null)
  const [modelJob, setModelJob] = useState<ModelDownloadJob | null>(null)
  const [runJob, setRunJob] = useState<AutoTagRunJob | null>(null)
  const [autoTagScope, setAutoTagScope] = useState<'unprocessed' | 'all'>('unprocessed')
  const [autoTagThreshold, setAutoTagThreshold] = useState(0.25)
  const [autoTagError, setAutoTagError] = useState<string | null>(null)
  const [missing, setMissing] = useState<MissingSummary | null>(null)
  const [missingBusy, setMissingBusy] = useState(false)
  const [missingMessage, setMissingMessage] = useState<string | null>(null)
  const [embedJob, setEmbedJob] = useState<EmbeddingJob | null>(null)
  const embedTimer = useRef<number | null>(null)
  const [backups, setBackups] = useState<BackupItem[]>([])
  const [backupBusy, setBackupBusy] = useState(false)
  const [backupMessage, setBackupMessage] = useState<string | null>(null)
  const [backupError, setBackupError] = useState<string | null>(null)
  const pollTimer = useRef<number | null>(null)

  const loadAutoTag = useCallback(async () => {
    try {
      setAutoTag(await getAutoTagStatus())
    } catch {
      // status is optional; keep the card hidden on failure
    }
  }, [])

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [info, library, backupList, missingSummary] = await Promise.all([
        getSettings(),
        getLibrarySettings(),
        getBackups(8).catch(() => ({ items: [] as BackupItem[] })),
        getMissingSummary().catch(() => null),
      ])
      setSettings(info)
      setLibrarySettings(library)
      setBackups(backupList.items)
      if (missingSummary) setMissing(missingSummary)
      setRootInput(library.library_root ?? '')
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : '未知接口错误')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    if (active) void loadAutoTag()
  }, [active, loadAutoTag])

  useEffect(() => () => {
    if (pollTimer.current !== null) window.clearInterval(pollTimer.current)
    if (autoTagTimer.current !== null) window.clearInterval(autoTagTimer.current)
    if (runTimer.current !== null) window.clearInterval(runTimer.current)
    if (embedTimer.current !== null) window.clearInterval(embedTimer.current)
  }, [])

  const purgeMissing = async () => {
    if (missingBusy) return
    if (!window.confirm('确定清理所有已缺失文件的数据库记录吗？不会删除任何照片文件；建议先确认这些照片确实不再需要。')) return
    setMissingBusy(true)
    setMissingMessage(null)
    try {
      const result = await purgeMissingPhotos()
      setMissingMessage('已清理 ' + result.purged_photos + ' 张缺失照片记录（' + result.purged_logical_photos + ' 个逻辑照片）')
      setMissing(await getMissingSummary())
      await load()
    } catch (caught: unknown) {
      setMissingMessage(caught instanceof Error ? caught.message : '清理失败')
    } finally {
      setMissingBusy(false)
    }
  }

  const downloadModel = async () => {
    setAutoTagError(null)
    try {
      const created = await startModelDownload()
      const poll = async () => {
        try {
          const current = await getModelDownloadJob(created.job_id)
          setModelJob(current)
          if (current.status === 'done') {
            if (autoTagTimer.current !== null) window.clearInterval(autoTagTimer.current)
            autoTagTimer.current = null
            await loadAutoTag()
          } else if (current.status === 'failed') {
            if (autoTagTimer.current !== null) window.clearInterval(autoTagTimer.current)
            autoTagTimer.current = null
            setAutoTagError(current.error ?? '模型下载失败')
          }
        } catch {
          // keep polling
        }
      }
      void poll()
      autoTagTimer.current = window.setInterval(() => { void poll() }, 900)
    } catch (caught: unknown) {
      setAutoTagError(caught instanceof Error ? caught.message : '未知接口错误')
    }
  }

  const buildIndex = async () => {
    setAutoTagError(null)
    try {
      const created = await buildEmbeddings({ scope: 'missing' })
      const poll = async () => {
        try {
          const current = await getEmbeddingJob(created.job_id)
          setEmbedJob(current)
          if (current.status === 'done' || current.status === 'failed') {
            if (embedTimer.current !== null) window.clearInterval(embedTimer.current)
            embedTimer.current = null
            if (current.status === 'failed') setAutoTagError(current.error ?? '视觉索引失败')
          }
        } catch {
          // keep polling
        }
      }
      void poll()
      embedTimer.current = window.setInterval(() => { void poll() }, 900)
    } catch (caught: unknown) {
      setAutoTagError(caught instanceof Error ? caught.message : '未知接口错误')
    }
  }

  const runAutoTag = async () => {
    setAutoTagError(null)
    try {
      const created = await startAutoTagRun({ scope: autoTagScope, threshold: autoTagThreshold })
      const poll = async () => {
        try {
          const current = await getAutoTagRunJob(created.job_id)
          setRunJob(current)
          if (current.status === 'done' || current.status === 'failed') {
            if (runTimer.current !== null) window.clearInterval(runTimer.current)
            runTimer.current = null
            if (current.status === 'failed') setAutoTagError(current.error ?? '识别失败')
            await loadAutoTag()
          }
        } catch {
          // keep polling
        }
      }
      void poll()
      runTimer.current = window.setInterval(() => { void poll() }, 900)
    } catch (caught: unknown) {
      setAutoTagError(caught instanceof Error ? caught.message : '未知接口错误')
    }
  }

  const saveRoot = async () => {
    if (savingRoot || !rootInput.trim()) return
    setSavingRoot(true)
    setRootError(null)
    setRootMessage(null)
    try {
      const updated = await updateLibrarySettings({
        library_root: rootInput.trim(),
        remap_existing: remapExisting,
      })
      setLibrarySettings(updated)
      setRootInput(updated.library_root ?? '')
      setRootMessage(
        remapExisting
          ? `图库已切换到 ${updated.library_root ?? ''}，迁移了 ${updated.remapped ?? 0} 条照片索引。`
          : `图库已切换到 ${updated.library_root ?? ''}。`,
      )
      setRemapExisting(false)
      const info = await getSettings()
      setSettings(info)
      void loadAutoTag()
      getMissingSummary().then(setMissing).catch(() => {})
    } catch (caught: unknown) {
      setRootError(caught instanceof Error ? caught.message : '未知接口错误')
    } finally {
      setSavingRoot(false)
    }
  }

  const backupNow = async () => {
    if (backupBusy) return
    setBackupBusy(true)
    setBackupError(null)
    setBackupMessage(null)
    try {
      const created = await createBackup('manual')
      setBackupMessage(`已创建备份：${created.name}`)
      const list = await getBackups(8)
      setBackups(list.items)
    } catch (caught: unknown) {
      setBackupError(caught instanceof Error ? caught.message : '未知接口错误')
    } finally {
      setBackupBusy(false)
    }
  }

  const restore = async (name: string) => {
    if (backupBusy) return
    if (!window.confirm(`确定恢复备份 ${name} 吗？恢复前会先自动备份当前数据库。`)) return
    setBackupBusy(true)
    setBackupError(null)
    setBackupMessage(null)
    try {
      const result = await restoreBackup(name)
      setBackupMessage(`已恢复备份 ${name}（恢复前安全备份：${result.safety_backup ?? '无'}），即将刷新页面。`)
      window.setTimeout(() => window.location.reload(), 1200)
    } catch (caught: unknown) {
      setBackupError(caught instanceof Error ? caught.message : '未知接口错误')
      setBackupBusy(false)
    }
  }

  const formatBackupTime = (value: string): string => {
    const date = new Date(value)
    if (Number.isNaN(date.getTime())) return value
    return date.toLocaleString('zh-CN')
  }

  const rescan = async () => {
    if (!librarySettings?.library_root || scanning) return
    setScanning(true)
    setScanMessage('正在扫描图库…')
    setRootError(null)
    try {
      const created = await startImport({
        path: librarySettings.library_root,
        generate_thumbnails: true,
        group: true,
      })
      const poll = async () => {
        try {
          const job = await getImportJob(created.job_id)
          if (job.status === 'done') {
            if (pollTimer.current !== null) window.clearInterval(pollTimer.current)
            pollTimer.current = null
            setScanning(false)
            setScanMessage(
              `扫描完成：新增 ${job.counts.new ?? 0}，更新 ${job.counts.updated ?? 0}，逻辑照片 ${job.counts.logical_photos ?? 0}。`,
            )
            await load()
          } else if (job.status === 'failed') {
            if (pollTimer.current !== null) window.clearInterval(pollTimer.current)
            pollTimer.current = null
            setScanning(false)
            setScanMessage(`扫描失败：${job.error ?? '未知错误'}`)
          } else if (job.stage === 'thumbnails') {
            setScanMessage('正在生成预览图…')
          } else if (job.stage === 'grouping') {
            setScanMessage('正在归组 RAW/JPG…')
          }
        } catch {
          // retry on next tick
        }
      }
      void poll()
      pollTimer.current = window.setInterval(() => { void poll() }, 900)
    } catch (caught: unknown) {
      setScanning(false)
      setScanMessage(null)
      setRootError(caught instanceof Error ? caught.message : '未知接口错误')
    }
  }

  return (
    <main className="main-content settings-page" data-view="settings">
      <div className="library-heading">
        <div>
          <p className="eyebrow">PhotoLibrary</p>
          <h1>设置</h1>
          <p className="page-subtitle">图库文件夹、索引状态与维护</p>
        </div>
        {settings && <p className="library-total">v{settings.version}</p>}
      </div>

      {loading && <p className="loading-state" role="status">正在加载设置…</p>}

      {!loading && error && (
        <div className="error-state" role="alert">
          <h2>无法加载设置</h2>
          <p>{error}</p>
          <button type="button" onClick={() => void load()}>重试</button>
        </div>
      )}

      {!loading && !error && settings && (
        <div className="settings-grid">
          <section className="settings-card settings-root-card">
            <h2>图库文件夹</h2>
            <p className="settings-note">
              绑定一个文件夹作为照片图库。导入、按日期整理、重新扫描都默认使用这个位置；可以随时修改路径。
            </p>
            <div className="settings-root-current">
              <span>当前图库</span>
              <strong>{librarySettings?.library_root ?? '未绑定'}</strong>
            </div>
            <label className="settings-root-input">
              文件夹路径
              <input
                value={rootInput}
                onChange={(event) => setRootInput(event.target.value)}
                placeholder="例如：D:\Photos\Library"
                autoComplete="off"
              />
            </label>
            <label className="settings-checkbox">
              <input
                type="checkbox"
                checked={remapExisting}
                onChange={(event) => setRemapExisting(event.target.checked)}
              />
              <span>文件夹已经移动到新路径，迁移现有照片索引（保留收藏、地点、相册等）</span>
            </label>
            <div className="settings-root-actions">
              <button type="button" className="button-primary" onClick={() => void saveRoot()} disabled={savingRoot || !rootInput.trim()}>
                {savingRoot ? '正在保存…' : '保存图库路径'}
              </button>
              <button
                type="button"
                className="button-secondary"
                onClick={() => setOrganizeOpen(true)}
                disabled={!librarySettings?.library_root}
              >
                按拍摄日期整理
              </button>
              <button
                type="button"
                className="button-secondary"
                onClick={() => void rescan()}
                disabled={!librarySettings?.library_root || scanning}
              >
                {scanning ? '扫描中…' : '重新扫描图库'}
              </button>
            </div>
            {rootMessage && <p className="batch-message" role="status">{rootMessage}</p>}
            {scanMessage && <p className="settings-note" role="status">{scanMessage}</p>}
            {rootError && <p className="inline-error" role="alert">{rootError}</p>}
            {librarySettings?.library_root && (
              <p className="settings-note">图库内已索引 {librarySettings.photo_count.toLocaleString()} 张照片。</p>
            )}
          </section>

          <section className="settings-card">
            <h2>缺失照片</h2>
            <p className="settings-note">
              在系统文件管理器里删除照片后，重新扫描会把这些记录标记为「缺失」。清理只删除数据库记录，不会动任何文件。
            </p>
            <dl className="settings-list">
              <div><dt>缺失照片</dt><dd>{missing ? missing.missing_photos.toLocaleString() : "—"}</dd></div>
              <div><dt>涉及逻辑照片</dt><dd>{missing ? missing.missing_logical_photos.toLocaleString() : "—"}</dd></div>
            </dl>
            <div className="settings-root-actions">
              <button type="button" className="button-secondary" onClick={() => void purgeMissing()} disabled={missingBusy || !missing || missing.missing_photos === 0}>
                {missingBusy ? "正在清理…" : "清理缺失记录"}
              </button>
            </div>
            {missingMessage && <p className="settings-note" role="status">{missingMessage}</p>}
          </section>

          <section className="settings-card">
            <h2>照片库</h2>
            <dl className="settings-list">
              <div><dt>数据库</dt><dd>{settings.database_path}</dd></div>
              <div><dt>数据库大小</dt><dd>{formatBytes(settings.database_size_bytes)}</dd></div>
              <div><dt>预览目录</dt><dd>{settings.thumbnail_dir}</dd></div>
            </dl>
          </section>

          <section className="settings-card settings-backup-card">
            <h2>数据与备份</h2>
            <p className="settings-note">
              分类、收藏、地点、相册、旅行等数据全部保存在本地数据库，关闭或重启应用不会丢失；建议定期备份。
            </p>
            <div className="settings-backup-actions">
              <button type="button" className="button-primary" onClick={() => void backupNow()} disabled={backupBusy}>
                {backupBusy ? '正在处理…' : '立即备份数据库'}
              </button>
            </div>
            {backupMessage && <p className="batch-message" role="status">{backupMessage}</p>}
            {backupError && <p className="inline-error" role="alert">{backupError}</p>}
            {backups.length === 0 ? (
              <p className="settings-note">还没有备份。</p>
            ) : (
              <ul className="backup-list">
                {backups.map((item) => (
                  <li key={item.name}>
                    <span className="backup-name" title={item.name}>{item.name}</span>
                    <span className="backup-meta">{formatBackupTime(item.created_at)} · {(item.size_bytes / 1024).toFixed(0)} KB</span>
                    <button type="button" className="button-secondary backup-restore" onClick={() => void restore(item.name)} disabled={backupBusy}>
                      恢复
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <p className="settings-note">每天首次启动会自动做一次轻量备份；导入 / 按日期整理前也会自动备份，最多保留最近 20 份。</p>
          </section>

          <section className="settings-card">
            <h2>索引</h2>
            <dl className="settings-list">
              <div><dt>物理照片</dt><dd>{settings.counts.photos.toLocaleString()}</dd></div>
              <div><dt>逻辑照片</dt><dd>{settings.counts.logical_photos.toLocaleString()}</dd></div>
              <div><dt>版本</dt><dd>{settings.counts.logical_photo_members.toLocaleString()}</dd></div>
              <div><dt>地点</dt><dd>{settings.counts.places.toLocaleString()}</dd></div>
              <div><dt>地点分配</dt><dd>{settings.counts.logical_photo_locations.toLocaleString()}</dd></div>
              <div><dt>已清除的地点</dt><dd>{settings.counts.logical_photo_location_clears.toLocaleString()}</dd></div>
              <div><dt>相册</dt><dd>{settings.counts.albums.toLocaleString()}</dd></div>
              <div><dt>智能相册</dt><dd>{(settings.counts.smart_albums ?? 0).toLocaleString()}</dd></div>
              <div><dt>旅行</dt><dd>{settings.counts.trips.toLocaleString()}</dd></div>
            </dl>
          </section>

          <section className="settings-card">
            <h2>逆地理编码</h2>
            <dl className="settings-list">
              <div><dt>启用状态</dt><dd>{settings.geocoding.enabled ? '已启用' : '未启用（本地优先默认）'}</dd></div>
              <div><dt>接口地址</dt><dd>{settings.geocoding.endpoint}</dd></div>
              <div><dt>请求间隔</dt><dd>{settings.geocoding.min_interval_seconds} 秒 / 次</dd></div>
            </dl>
            <p className="settings-note">仅在明确启用后，才会将坐标发送到本机之外。</p>
          </section>

          <section className="settings-card settings-autotag-card">
            <h2>智能标签（本地模型）</h2>
            <p className="settings-note">
              本地 CLIP 模型识别照片内容，只生成「待确认建议」；到标签页确认后才会成为正式标签。全程本地运行，不上传照片。
            </p>
            {!autoTag && <p className="settings-note">正在读取模型状态…</p>}
            {autoTag && (
              <dl className="settings-list">
                <div><dt>推理依赖</dt><dd>{autoTag.runtime_available ? 'onnxruntime 可用' : '未安装（无法识别）'}</dd></div>
                <div><dt>模型</dt><dd>{autoTag.model_installed ? '已安装 · ' + (autoTag.model_size_bytes / 1024 / 1024).toFixed(0) + ' MB' : '未安装'}</dd></div>
                <div><dt>标签集</dt><dd>{autoTag.labels.length} 个标签</dd></div>
                <div><dt>待确认建议</dt><dd>{autoTag.pending_suggestions.toLocaleString()}</dd></div>
                <div><dt>已识别照片</dt><dd>{autoTag.processed_photos.toLocaleString()}</dd></div>
              </dl>
            )}
            {autoTag && !autoTag.model_installed && (
              <div className="settings-root-actions">
                <button
                  type="button"
                  className="button-primary"
                  onClick={() => void downloadModel()}
                  disabled={modelJob?.status === 'running' || modelJob?.status === 'queued' || !autoTag.runtime_available}
                >
                  {modelJob && (modelJob.status === 'running' || modelJob.status === 'queued') ? '正在下载…' : '下载模型（约 150MB）'}
                </button>
              </div>
            )}
            {modelJob && (modelJob.status === 'running' || modelJob.status === 'queued') && (
              <p className="settings-note" role="status">
                正在下载 {modelJob.file ?? ''}：{(modelJob.downloaded_bytes / 1024 / 1024).toFixed(1)} / {(modelJob.total_bytes / 1024 / 1024).toFixed(1)} MB
              </p>
            )}
            {autoTag?.model_installed && (
              <>
                <div className="settings-root-actions autotag-actions">
                  <label className="autotag-field">
                    范围
                    <select value={autoTagScope} onChange={(event) => setAutoTagScope(event.target.value as 'unprocessed' | 'all')}>
                      <option value="unprocessed">只处理未识别过的照片</option>
                      <option value="all">全部照片（重新识别）</option>
                    </select>
                  </label>
                  <label className="autotag-field">
                    阈值
                    <input
                      type="number"
                      min={0.05}
                      max={0.9}
                      step={0.05}
                      value={autoTagThreshold}
                      onChange={(event) => setAutoTagThreshold(Number(event.target.value))}
                    />
                  </label>
                  <button
                    type="button"
                    className="button-primary"
                    onClick={() => void runAutoTag()}
                    disabled={runJob?.status === 'running' || runJob?.status === 'queued'}
                  >
                    {runJob?.status === 'running' || runJob?.status === 'queued' ? '正在识别…' : '开始识别'}
                  </button>
                  <button type="button" className="button-secondary" onClick={() => { window.location.hash = '#/tags' }}>
                    去确认建议
                  </button>
                </div>
                {runJob && (
                  <p className="settings-note" role="status">
                    {runJob.status === 'running' || runJob.status === 'queued'
                      ? '正在识别：' + runJob.processed + '/' + runJob.total + '，已产生 ' + runJob.suggestions + ' 条建议'
                      : runJob.status === 'done'
                        ? '识别完成：处理 ' + runJob.processed + ' 张，产生 ' + runJob.suggestions + ' 条建议，错误 ' + runJob.errors + ' 张。'
                        : '识别失败：' + (runJob.error ?? '未知错误')}
                  </p>
                )}
                <p className="settings-note">标签集可在 data/models/clip-vit-base-patch32/labels.json 中编辑，保存后下次识别生效。</p>
                <div className="settings-root-actions">
                  <button
                    type="button"
                    className="button-secondary"
                    onClick={() => void buildIndex()}
                    disabled={embedJob?.status === 'running' || embedJob?.status === 'queued'}
                  >
                    {embedJob?.status === 'running' || embedJob?.status === 'queued' ? '正在建立视觉索引…' : '建立视觉索引（语义搜索/查重）'}
                  </button>
                </div>
                {embedJob && (
                  <p className="settings-note" role="status">
                    {embedJob.status === 'running' || embedJob.status === 'queued'
                      ? '视觉索引：' + embedJob.processed + '/' + embedJob.total
                      : embedJob.status === 'done'
                        ? '视觉索引完成：' + embedJob.processed + ' 张照片'
                        : '视觉索引失败：' + (embedJob.error ?? '未知错误')}
                  </p>
                )}
              </>
            )}
            {autoTagError && <p className="inline-error" role="alert">{autoTagError}</p>}
          </section>

          <section className="settings-card settings-commands">
            <h2>维护命令（可选）</h2>
            <p className="settings-note">应用内导入/整理已覆盖日常操作；以下命令用于高级维护。原始照片始终保持只读。</p>
            {MAINTENANCE_COMMANDS.map((item) => (
              <div className="command-row" key={item.label}>
                <span>{item.label}</span>
                <code>{item.command}</code>
              </div>
            ))}
          </section>
        </div>
      )}

      {organizeOpen && (
        <OrganizePhotosDialog
          onClose={() => setOrganizeOpen(false)}
          onDone={() => window.location.reload()}
        />
      )}
    </main>
  )
}