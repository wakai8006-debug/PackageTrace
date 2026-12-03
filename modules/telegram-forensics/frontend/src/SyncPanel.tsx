import {useEffect,useRef,useState} from 'react'
import {useSearchParams,Link} from 'react-router-dom'
import {CloudDownload,RefreshCw,Pause} from 'lucide-react'
import {api} from './lib/api'
import QualityPanel from './QualityPanel'

const running = ['checking','downloading','waiting','stopping','retrying']
const emptyDialogs:any[]=[]
const labels:Record<string,string> = {idle:'尚未同步',checking:'检查范围',downloading:'正在下载',waiting:'等待下一轮',retrying:'等待重试',stopping:'正在停止',paused:'已暂停',done:'本轮结束 · 请核对',error:'同步暂停 · 需处理'}
export default function SyncPanel({name,dialogs=emptyDialogs,onSaved}:{name:string;dialogs?:any[];onSaved:()=>void}) {
  const [sp]=useSearchParams(), requested=Number(sp.get('dialog')||0)
  const [state,setState]=useState<any>({state:'idle'}),[options,setOptions]=useState<any[]>(dialogs)
  const [ids,setIds]=useState<number[]>(requested?[requested]:[]),[media,setMedia]=useState(false),[interval,setIntervalValue]=useState(30)
  const [expanded,setExpanded]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('')
  const refresh=useRef(onSaved), last=useRef(''), initialized=useRef(false)
  refresh.current=onSaved
  useEffect(()=>{setOptions(prev=>{const map=new Map(prev.map(d=>[d.id,d]));dialogs.forEach(d=>map.set(d.id,d));return [...map.values()]})},[dialogs])
  useEffect(()=>{
    let alive=true; initialized.current=false;last.current=''
    setIds(requested?[requested]:[]);setOptions(dialogs);setError('')
    const read=async()=>{try{const r=await api.tgSyncStatus(name);if(!alive)return;setState(r)
      if(!initialized.current){initialized.current=true;if(!requested)setIds(r.dialog_ids||[]);setMedia(!!r.media);setIntervalValue(r.interval||30);last.current=r.last_acquisition_id||''}
      else if(r.last_acquisition_id&&r.last_acquisition_id!==last.current){last.current=r.last_acquisition_id;refresh.current()}
    }catch(e:any){if(alive)setError(e.message)}}
    void read();const timer=window.setInterval(read,2000);return()=>{alive=false;window.clearInterval(timer)}
  },[name,requested])
  const active=running.includes(state.state)
  async function load(){setBusy(true);setError('');try{const r=await api.tgLiveDialogs(name,2000);setOptions(r.items);setExpanded(true);if(r.has_more)setError('当前显示最近 2000 个会话；更早的会话请通过原账号采集流程选择')}catch(e:any){setError(e.message)}finally{setBusy(false)}}
  async function start(continuous:boolean,mode='new'){setBusy(true);setError('');try{setState(await api.tgSyncStart(name,{dialog_ids:ids,media,interval,continuous,mode}));setExpanded(false)}catch(e:any){setError(e.message)}finally{setBusy(false)}}
  async function stop(){setBusy(true);try{setState(await api.tgSyncStop(name))}catch(e:any){setError(e.message)}finally{setBusy(false)}}
  const rows=[...options];ids.forEach(id=>{if(!rows.some(d=>d.id===id))rows.push({id,name:`会话 ${id}`})})
  return <section className="tg-sync-panel" aria-label="增量下载">
    <div className="tg-sync-heading"><div><span className="tg-mode-kicker"><CloudDownload size={15}/> 本地资料库</span><h2>已下载数据 · 增量更新</h2><p>离线查看已有记录；新消息保存为新的封存批次，原批次保留。</p></div><span className={`tg-sync-state ${state.state==='error'?'error':''}`} role="status">{labels[state.state]||state.state}</span></div>
    <div className="tg-sync-actions"><button className="tg-action" disabled={active||busy} onClick={()=>setExpanded(!expanded)}>同步范围 · {ids.length} 个会话</button><button className="tg-action" disabled={!ids.length||active||busy} onClick={()=>start(false)}><RefreshCw size={14}/>立即增量更新</button><button className="tg-action tg-primary" disabled={!ids.length||active||busy} onClick={()=>start(true)}>开启持续同步</button><button className="tg-action" disabled={!active||busy||state.state==='stopping'} onClick={stop}><Pause size={14}/>暂停同步</button><Link to={`/telegram/live?name=${encodeURIComponent(name)}`}>实时浏览 →</Link></div>
    {expanded&&<div className="tg-sync-settings"><div className="tg-sync-options"><button className="tg-action" disabled={busy} onClick={load}>联网读取可选会话</button><label>检查间隔<select aria-label="同步检查间隔" value={interval} onChange={e=>setIntervalValue(Number(e.target.value))}><option value={10}>10 秒</option><option value={30}>30 秒</option><option value={60}>1 分钟</option><option value={300}>5 分钟</option></select></label><label><input type="checkbox" checked={media} onChange={e=>setMedia(e.target.checked)}/>同时下载新增消息的附件</label></div><p>不勾选附件时只保存文字和媒体信息。首次下载从可访问的历史开始；已有数据从最后保存的消息之后补充。此处仅同步新增消息；旧附件和内容变化请使用下方“历史复查与附件补齐”。</p><div className="tg-sync-dialogs">{rows.map(d=><label key={d.id}><input type="checkbox" checked={ids.includes(d.id)} disabled={!ids.includes(d.id)&&ids.length>=20} onChange={e=>setIds(old=>e.target.checked?[...old,d.id]:old.filter(n=>n!==d.id))}/><span>{d.name}<small>{d.id}</small></span></label>)}{!rows.length&&<p>暂无已下载会话，请点击“联网读取可选会话”。</p>}</div></div>}
    <p className="tg-sync-detail">{state.message||'选择同步范围后，可单次更新或持续检查新消息。'}{state.progress?.label&&state.state==='downloading'?` · ${state.progress.label}`:''}{state.last_saved_at?` · 最近保存 ${new Date(state.last_saved_at).toLocaleString()}`:''}{state.next_at&&state.state==='waiting'?` · 下次检查 ${new Date(state.next_at*1000).toLocaleTimeString()}`:''}</p>
    {error&&<p role="alert" className="tg-notice error">{error}</p>}
    <details className="tg-review-actions"><summary>历史复查与附件补齐</summary><p>使用上面选中的会话。历史复查从最早可访问记录开始，分批检查至本轮开始时的上界，保存新发现和编辑版本；消息本次未返回时只记录观察，不删除旧证据。大型会话可能耗时较长。</p><div className="tg-sync-actions"><button className="tg-action" disabled={!ids.length||active||busy} onClick={()=>start(false,'history')}>复查所选会话历史</button><button className="tg-action" disabled={!ids.length||active||busy} onClick={()=>start(false,'media_retry')}>补下载缺失附件</button></div><p className="tg-footnote">补下载仅检查本地已知但没有保存附件的消息；历史复查是否下载附件由同步范围中的附件选项决定。有效附件校验后复用，失败批次保留。暂停或异常后以相同会话范围再次启动，可继续复查位置。</p></details>
    <p className="tg-footnote">切换页面不停止后台任务；退出或账号进程中断后暂停。临时网络失败自动重试最多 3 次，限流按服务端等待时间执行；授权和保存问题暂停处理。原批次始终保留。</p>
    <QualityPanel name={name} revision={state.last_acquisition_id||state.last_failed_acquisition_id}/>
  </section>
}
