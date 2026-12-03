import {useEffect, useRef, useState} from 'react'
import {useNavigate} from 'react-router-dom'
import {CheckCircle2, ChevronDown, FolderOpen, Loader2, Search, X} from 'lucide-react'
import {api} from './lib/api'

const running = (job: any) => ['queued', 'importing'].includes(job?.state)
const jobKey = 'tg-official-export-import-job'

export default function OfficialExportImport({compact = false}: {compact?: boolean}) {
  const navigate = useNavigate()
  const [expanded, setExpanded] = useState(!compact)
  const [directory, setDirectory] = useState(''), [format, setFormat] = useState('auto')
  const [preview, setPreview] = useState<any>(null), [job, setJob] = useState<any>(null)
  const [cases, setCases] = useState<any[]>([]), [caseId, setCaseId] = useState('unassigned')
  const [newCase, setNewCase] = useState(''), [label, setLabel] = useState(''), [copyMedia, setCopyMedia] = useState(false)
  const [busy, setBusy] = useState(''), [error, setError] = useState('')
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    api.tgCases().then(setCases).catch((e: any) => setError(e.message))
    const id = sessionStorage.getItem(jobKey)
    if (id) api.tgOfficialImportStatus(id).then(r => {if (alive.current) {setJob(r); setDirectory(r.directory); setExpanded(true); if (!running(r)) sessionStorage.removeItem(jobKey)}}).catch(() => sessionStorage.removeItem(jobKey))
    return () => {alive.current = false}
  }, [])
  useEffect(() => {
    if (!running(job) || !job?.job_id) return
    let stopped = false
    const timer = window.setInterval(async () => {
      try {
        const result = await api.tgOfficialImportStatus(job.job_id)
        if (stopped) return
        setJob(result)
        if (!running(result)) sessionStorage.removeItem(jobKey)
      } catch (e: any) {if (!stopped) setError(e.message)}
    }, 750)
    return () => {stopped = true; window.clearInterval(timer)}
  }, [job?.job_id, job?.state])
  async function action(kind: string, work: () => Promise<void>) {
    setBusy(kind); setError('')
    try {await work()} catch (e: any) {if (alive.current) setError(e.message)}
    finally {if (alive.current) setBusy('')}
  }
  const disabled = !!busy || running(job)
  function changeDirectory(value: string) {setDirectory(value); setPreview(null); setJob(null); setError('')}
  async function inspect() {
    const value = await api.tgOfficialPreview({directory: directory.trim(), format})
    if (!alive.current) return
    setPreview(value); setJob(null)
    if (!label.trim()) setLabel([value.profile?.first_name, value.profile?.last_name].filter(Boolean).join(' ') || directory.split(/[\\/]/).filter(Boolean).at(-1) || '官方导出资料')
  }
  async function start() {
    let selected = caseId
    if (caseId === '__new__') {
      const created = await api.tgCreateCase('import-' + crypto.randomUUID().replaceAll('-', ''), newCase.trim())
      selected = created.case_id
    }
    const value = await api.tgOfficialImport({preview_id: preview.preview_id, case_id: selected, label, copy_media: copyMedia})
    if (!alive.current) return
    setJob(value)
    if (value.job_id) sessionStorage.setItem(jobKey, value.job_id)
  }
  return <section className="rounded-2xl border border-violet-200/80 bg-white shadow-sm dark:border-border dark:bg-card" aria-label="导入 Telegram 官方导出">
    <div className="flex flex-wrap items-center justify-between gap-4 p-5">
      <div className="flex min-w-0 items-start gap-3"><span className="rounded-xl bg-violet-50 p-3 text-accent dark:bg-accent/10"><FolderOpen size={21}/></span><div><h2 className="text-base font-semibold">导入 Telegram 官方导出目录</h2><p className="mt-1 text-xs leading-5 text-muted-foreground">选择 HTML / JSON 文件夹，离线查看时间线、搜索内容、发现敏感标识与匹配本案资料。</p></div></div>
      <button className="tg-action" onClick={() => setExpanded(!expanded)} aria-expanded={expanded}>{expanded ? '收起导入' : '选择导出目录'}<ChevronDown size={14} className={expanded ? 'rotate-180' : ''}/></button>
    </div>
    {expanded && <div className="space-y-5 border-t border-border/70 px-5 py-5">
      <ol className="flex flex-wrap gap-x-8 gap-y-2 text-xs text-muted-foreground" aria-label="官方导出导入步骤"><li className={!preview && !job ? 'font-medium text-accent' : ''}>1 选择文件夹</li><li className={preview && !job ? 'font-medium text-accent' : ''}>2 确认资料与案件</li><li className={job ? 'font-medium text-accent' : ''}>3 建立本地资料</li></ol>
      <form className="flex flex-wrap items-end gap-3" onSubmit={e => {e.preventDefault(); if (!disabled && directory.trim()) void action('preview', inspect)}}>
        <label className="min-w-0 flex-1 basis-80 text-xs text-muted-foreground">官方导出文件夹完整路径<input aria-label="官方导出目录" className="mt-2 w-full rounded-lg border border-border bg-background px-3 py-3 text-sm text-foreground" placeholder="例如 D:\\Telegram Desktop\\ChatExport_2026-10-19" value={directory} disabled={disabled} onChange={e => changeDirectory(e.target.value)}/></label>
        <button type="button" className="tg-action" disabled={disabled} onClick={() => action('picker', async () => {const r = await api.tgOfficialPickDirectory(); if (r.directory) changeDirectory(r.directory)})}><FolderOpen size={15}/>{busy === 'picker' ? '等待选择…' : '浏览文件夹'}</button>
        <label className="text-xs text-muted-foreground">格式<select aria-label="官方导出格式" className="ml-2 rounded-lg border border-border bg-background p-3 text-foreground" value={format} disabled={disabled} onChange={e => {setFormat(e.target.value); setPreview(null); setJob(null)}}><option value="auto">自动识别</option><option value="json">JSON</option><option value="html">HTML</option></select></label>
        <button className="tg-action tg-primary" type="submit" disabled={disabled || !directory.trim()}>{busy === 'preview' ? <Loader2 size={15} className="animate-spin"/> : <Search size={15}/>}检查目录</button>
      </form>
      <p className="text-xs leading-5 text-muted-foreground">选择包含 result.json、messages.html 或 chats 子目录的完整文件夹。自动模式优先 JSON；HTML 会合并同一会话的所有分页。</p>
      {preview && !job && <div className="space-y-5 rounded-xl border border-border bg-muted/15 p-5">
        <div className="flex flex-wrap items-center gap-5"><span className="flex items-center gap-2 text-sm font-medium text-emerald-700"><CheckCircle2 size={17}/>已识别 {preview.format.toUpperCase()}</span><span className="text-sm">{preview.dialogs.toLocaleString()} 个会话 · {preview.messages.toLocaleString()} 条消息 · {preview.documents} 个文档</span></div>
        <div className="grid gap-4 md:grid-cols-2"><label className="text-xs text-muted-foreground">资料名称<input aria-label="官方导出资料名称" className="mt-2 w-full rounded-lg border border-border bg-background p-3 text-sm text-foreground" maxLength={80} value={label} onChange={e => setLabel(e.target.value)}/></label><label className="text-xs text-muted-foreground">归入案件<select aria-label="官方导出所属案件" className="mt-2 w-full rounded-lg border border-border bg-background p-3 text-sm text-foreground" value={caseId} onChange={e => setCaseId(e.target.value)}><option value="unassigned">未归档案件</option>{cases.filter(c => c.case_id !== 'unassigned').map(c => <option key={c.case_id} value={c.case_id}>{c.title || c.case_id}</option>)}<option value="__new__">＋ 新建案件</option></select></label></div>
        {caseId === '__new__' && <label className="block text-xs text-muted-foreground">新案件名称<input aria-label="官方导出新案件名称" className="mt-2 w-full rounded-lg border border-border bg-background p-3 text-sm text-foreground" maxLength={80} value={newCase} onChange={e => setNewCase(e.target.value)} placeholder="填写案件名称"/></label>}
        <details className="text-xs"><summary className="cursor-pointer text-accent">查看识别的会话</summary><div className="mt-3 max-h-48 space-y-2 overflow-auto">{preview.dialog_preview.map((d: any, i: number) => <div key={i} className="flex justify-between gap-4"><span className="truncate">{d.name}</span><span className="shrink-0 text-muted-foreground">{d.messages.toLocaleString()} 条</span></div>)}</div></details>
        <label className="flex items-start gap-3 text-sm"><input className="mt-1" type="checkbox" aria-label="复制官方导出附件" checked={copyMedia} onChange={e => setCopyMedia(e.target.checked)}/><span>同时复制附件到本地资料库<small className="mt-1 block text-xs leading-5 text-muted-foreground">默认引用原文件夹中的附件以节省空间，浏览时原目录需保持可访问。复制后可独立备份、校验和交付，所需空间取决于附件大小。</small></span></label>
        {preview.warnings.map((w: string, i: number) => <p className="text-xs leading-5 text-amber-700" key={i}>{w}</p>)}
        <div className="flex flex-wrap items-center gap-4"><button className="tg-action tg-primary" disabled={!!busy || !label.trim() || (caseId === '__new__' && !newCase.trim())} onClick={() => action('import', start)}>{busy === 'import' && <Loader2 size={15} className="animate-spin"/>}导入并建立检索</button><span className="text-xs text-muted-foreground">导入后作为独立离线资料，不需要登录 Telegram。</span></div>
      </div>}
      {job && <div role="status" className="space-y-3 rounded-xl border border-border bg-muted/15 p-5"><div className="flex flex-wrap items-center justify-between gap-3"><strong className="flex items-center gap-2 text-sm">{running(job) && <Loader2 size={16} className="animate-spin"/>}{job.message}</strong>{running(job) && <button className="tg-action" onClick={() => action('cancel', async () => {await api.tgOfficialImportCancel(job.job_id)})} disabled={!!busy}><X size={14}/>取消导入</button>}</div><p className="text-xs text-muted-foreground">已整理 {(job.messages_processed || 0).toLocaleString()} / {(job.total_messages || preview?.messages || job.messages_processed || 0).toLocaleString()} 条消息{job.attachments !== undefined ? ` · ${job.attachments} 个附件` : ''}</p>{job.state === 'done' && <button className="tg-action tg-primary" onClick={() => navigate(`/telegram/data?name=${encodeURIComponent(job.account_id)}`)}>进入分析与检索 →</button>}{(job.warnings || []).slice(0, 5).map((w: any, i: number) => <p className="break-all text-xs text-amber-700" key={i}>{typeof w === 'string' ? w : `${w.path || ''} ${w.message || w.kind}`}</p>)}{job.warnings_total > 5 && <p className="text-xs text-muted-foreground">共 {job.warnings_total} 项提示，完整内容保存在导入清单中。</p>}</div>}
      {error && <p role="alert" className="tg-notice error">{error}</p>}
    </div>}
  </section>
}
