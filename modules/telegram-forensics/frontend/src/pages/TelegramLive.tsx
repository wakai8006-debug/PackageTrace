import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Radio, RefreshCw, CloudDownload, Search } from 'lucide-react'
import { api } from '../lib/api'

const mediaNames: Record<string,string> = {photo:'图片', video:'视频', voice:'语音', audio:'音频', document:'文件', sticker:'贴纸'}
const savedLabels:Record<string,string> = {unsaved:'未保存',saved:'已有本地记录',sealed:'已有封存记录',media_pending:'文字已保存 · 附件待下载',changed:'线上与本地最新版本不同'}
export default function TelegramLive() {
  const [sp,setSp] = useSearchParams()
  const name = sp.get('name') || ''
  const [accounts,setAccounts] = useState<any[]>([]), [dialogs,setDialogs] = useState<any[]>([])
  const [selected,setSelected] = useState<any>(null), [messages,setMessages] = useState<any[]>([])
  const [busy,setBusy] = useState(false), [error,setError] = useState(''), [query,setQuery] = useState('')
  const [auto,setAuto] = useState(true), [updated,setUpdated] = useState(''), [before,setBefore] = useState(0)
  const [hasMore,setHasMore] = useState(false), [hasDialogs,setHasDialogs] = useState(false), [history,setHistory] = useState(false)
  const [picked,setPicked]=useState<number[]>([]),[contextCount,setContextCount]=useState(3),[saveMedia,setSaveMedia]=useState(false)
  const [preview,setPreview]=useState<any>(null),[saving,setSaving]=useState(false),[submitted,setSubmitted]=useState('')
  const generation = useRef(0), inflight = useRef(false)
  const reader=useRef<HTMLDivElement>(null), followLatest=useRef(true)
  useEffect(()=>{api.tgAccounts().then(setAccounts).catch(e=>setError(e.message))},[])
  useEffect(()=>{generation.current++; setDialogs([]);setSelected(null);setMessages([]);setUpdated('');setError('');setBusy(false);setHasDialogs(false)},[name])
  useEffect(()=>()=>{generation.current++},[])
  useEffect(()=>{if(reader.current&&followLatest.current)reader.current.scrollTop=reader.current.scrollHeight},[messages])

  async function loadDialogs(limit=500) {
    if(!name || inflight.current)return
    const gen=generation.current; inflight.current=true;setBusy(true);setError('')
    try {const r=await api.tgLiveDialogs(name,limit);if(gen!==generation.current)return;setDialogs(r.items);setHasDialogs(r.has_more)}
    catch(e:any){if(gen===generation.current)setError(e.message)}
    finally{inflight.current=false;if(gen===generation.current)setBusy(false)}
  }
  async function loadMessages(dialog:any, older=false) {
    if(!name||!dialog||inflight.current)return
    const gen=generation.current;inflight.current=true;setBusy(true);setError('')
    const pane=reader.current
    followLatest.current=!older&&(!selected||selected.id!==dialog.id||history||!pane||pane.scrollHeight-pane.scrollTop-pane.clientHeight<80)
    try{
      const r=await api.tgLiveMessages(name,dialog.id,older?before:0)
      if(gen!==generation.current)return
      if(older||selected?.id!==dialog.id||history){setPicked([]);setPreview(null);setSubmitted('')}
      setSelected(dialog);setMessages(r.items);setBefore(r.before);setHasMore(r.has_more);setUpdated(r.updated_at);setHistory(older)
    }catch(e:any){if(gen===generation.current){setError(e.message);setAuto(false)}}
    finally{inflight.current=false;if(gen===generation.current)setBusy(false)}
  }
  useEffect(()=>{
    if(!auto||!selected||history||picked.length||preview||saving)return
    const timer=window.setInterval(()=>{if(document.visibilityState==='visible')void loadMessages(selected)},5000)
    return()=>window.clearInterval(timer)
  },[auto,selected,name,history,picked.length,preview,saving])

  async function prepare(){
    const gen=generation.current;setSaving(true);setError('');setPreview(null)
    try{const r=await api.tgSelectionPreview(name,{dialog_id:selected.id,message_ids:picked,before:contextCount,after:contextCount,media:saveMedia});if(gen===generation.current)setPreview(r)}
    catch(e:any){if(gen===generation.current)setError(e.message)}finally{if(gen===generation.current)setSaving(false)}
  }
  async function save(){
    const gen=generation.current;setSaving(true);setError('')
    try{const job=await api.tgSaveSelection(name,preview.token);if(gen===generation.current){setSubmitted(job.job_id);setPreview(null);setPicked([])}}
    catch(e:any){if(gen===generation.current)setError(e.message)}finally{if(gen===generation.current)setSaving(false)}
  }

  return <section className="tg-live" aria-label="实时浏览">
    <div className="tg-mode-heading"><div><span className="tg-mode-kicker"><Radio size={15}/> 在线 · 浏览时不保存</span><h2>实时浏览</h2><p>消息仅在内存展示；保存状态只对照当前案件账号。勾选重点消息，可单独预览并保存上下文。</p></div><Link className="tg-action" to={`/telegram/data${name?'?name='+encodeURIComponent(name):''}`}><CloudDownload size={15}/>已下载数据</Link></div>
    <div className="tg-live-toolbar"><label>选择账号<select aria-label="实时浏览账号" value={name} onChange={e=>{generation.current++;setSp(e.target.value?{name:e.target.value}:{})}}><option value="">请选择已授权账号</option>{accounts.map(a=><option key={a.name} value={a.name}>{a.display_name||a.meta?.name||a.name} · {a.case_id}</option>)}</select></label><button className="tg-action tg-primary" disabled={!name||busy} onClick={()=>loadDialogs() }><RefreshCw size={15}/>{dialogs.length?'刷新会话':'开始实时浏览'}</button><Link to="/telegram">管理账号与授权 →</Link></div>
    {error&&<p role="alert" className="tg-notice error">{error}</p>}
    {submitted&&<p className="tg-notice" role="status">已提交保存任务，完成后请核对批次。<Link to={`/telegram/tasks?name=${encodeURIComponent(name)}&job=${submitted}`}>查看任务进度 →</Link><button className="tg-action" disabled={busy||saving} onClick={()=>loadMessages(selected)}>刷新保存状态</button></p>}
    <div className="tg-live-grid">
      <aside className="tg-live-dialogs"><label className="tg-live-search"><Search size={16}/><input aria-label="筛选在线会话" placeholder="筛选当前会话列表" value={query} onChange={e=>setQuery(e.target.value)}/></label>
        <div className="tg-live-list">{dialogs.filter(d=>d.name.toLowerCase().includes(query.toLowerCase())).map(d=><button key={d.id} className={selected?.id===d.id?'selected':''} disabled={busy||saving||!!preview} onClick={()=>{setHistory(false);setAuto(true);void loadMessages(d)}}><strong>{d.name}</strong><small>{d.is_channel?'频道 / 超级群':d.is_group?'群组':'私聊'} · {d.id}</small></button>)}{!dialogs.length&&<p className="tg-empty">选择账号后点击“开始实时浏览”。</p>}</div>
        {hasDialogs&&<button className="tg-action" disabled={busy} onClick={()=>loadDialogs(2000)}>扩大到最近 2000 个会话</button>}
      </aside>
      <div className="tg-live-reader"><div className="tg-live-reader-head"><div><h3>{selected?.name||'选择要查看的会话'}</h3><p>{updated?`最近获取：${new Date(updated).toLocaleTimeString()} · ${history?'历史页，自动刷新已暂停':'最新 100 条范围'}`:'尚未联网读取消息'}</p></div><label><input type="checkbox" checked={auto} disabled={!selected||history} onChange={e=>setAuto(e.target.checked)}/>每 5 秒刷新</label></div>
        <div ref={reader} className="tg-live-messages">{messages.map(m=><article key={m.id} className={m.out?'out':''} data-message-id={m.id}><div className="tg-message-meta"><label><input type="checkbox" aria-label={`选择消息 ${m.id}`} checked={picked.includes(m.id)} disabled={saving||!!preview||(!picked.includes(m.id)&&picked.length>=20)} onChange={e=>{setPicked(old=>e.target.checked?[...old,m.id]:old.filter(id=>id!==m.id));setPreview(null)}}/>#{m.id}</label><span className={`tg-save-state ${m.local?.state||'unsaved'}`}>{savedLabels[m.local?.state]||'状态待核对'}</span></div><small>{m.out?'此账号':`发送者 ${m.sender_id??'未知'}`} · {new Date(m.date).toLocaleString()}</small><p>{m.text||'（无文字内容）'}</p>{m.media&&<span className="tg-media-label">{mediaNames[m.media]||m.media} · {m.local?.media_state==='present_unverified'?'本地附件存在 · 尚未校验':'本地未保存当前附件'}</span>}{m.edit_date&&<small>已编辑 · {new Date(m.edit_date).toLocaleString()}</small>}{!!m.local?.sources?.length&&<details className="tg-message-sources"><summary>查看来源批次 · {m.local.sources.length}</summary>{m.local.sources.map((s:any)=><Link key={s.acquisition_id} to={`/telegram/evidence?name=${encodeURIComponent(name)}&dialog=${selected.id}&message=${m.id}&batch=${encodeURIComponent(s.acquisition_id)}`}>{s.finished_at?new Date(s.finished_at).toLocaleString():s.acquisition_id} · {s.sealed?'已封存':'旧格式'} →</Link>)}</details>}</article>)}{!messages.length&&<p className="tg-empty">{busy?'正在获取 Telegram 内容…':selected?'当前范围没有消息':'在线浏览与本地封存相互独立；需要留存时再开启下载。'}</p>}</div>
        {!!picked.length&&<div className="tg-selection-bar"><strong>已选 {picked.length} / 20 条 · 选取时暂停自动刷新</strong><div className="tg-sync-actions"><label>前后各取<select aria-label="上下文条数" disabled={saving||!!preview} value={contextCount} onChange={e=>setContextCount(Number(e.target.value))}>{[0,1,3,5,10].map(n=><option key={n} value={n}>{n} 条</option>)}</select></label><label><input type="checkbox" disabled={saving||!!preview} checked={saveMedia} onChange={e=>setSaveMedia(e.target.checked)}/>同时保存附件</label><button className="tg-action tg-primary" disabled={saving||busy||!!preview} onClick={prepare}>{saving?'处理中…':'预览保存范围'}</button><button className="tg-action" disabled={saving} onClick={()=>{setPicked([]);setPreview(null)}}>取消选取</button></div>
          {preview&&<div className="tg-selection-preview" role="region" aria-label="确认保存范围"><p>去重后共 {preview.count} 条，前后文按当前可访问的相邻消息选取。确认后重新读取并封存；实际取得内容以批次核对为准。</p>{!!preview.missing_ids.length&&<p className="tg-notice error">以下重点消息当前未返回：{preview.missing_ids.join('、')}</p>}<details><summary>查看预览内容</summary><div>{preview.items.map((m:any)=><p key={m.id}>#{m.id}{m.focus?' · 重点':''}：{m.text||'（无文字）'}</p>)}</div></details><button className="tg-action tg-primary" disabled={saving} onClick={save}>确认保存 {preview.count} 条</button><button className="tg-action" disabled={saving} onClick={()=>setPreview(null)}>返回调整</button></div>}
        </div>}
        <div className="tg-live-reader-foot"><button className="tg-action" disabled={!selected||busy||saving||!!picked.length||!hasMore} onClick={()=>loadMessages(selected,true)}>查看更早 100 条</button><button className="tg-action" disabled={!selected||busy||saving||!!picked.length} onClick={()=>loadMessages(selected)}>返回最新 / 刷新</button>{selected&&<Link className="tg-action tg-primary" to={`/telegram/data?name=${encodeURIComponent(name)}&dialog=${selected.id}`}>下载此会话 / 设置同步</Link>}{selected&&<Link className="tg-action" to={`/telegram/retention?name=${encodeURIComponent(name)}&dialog=${selected.id}`}>持续留存此会话变化 →</Link>}</div>
      </div>
    </div>
    <p className="tg-footnote">仅浏览、勾选和预览不写入采集库；确认保存才创建任务。封存状态表示清单存在，文件及签名需另行校验。未保存的实时内容不作为本地取证记录。</p>
  </section>
}
