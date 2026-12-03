import {useEffect,useRef,useState} from 'react'
import {Link,useSearchParams} from 'react-router-dom'
import {api} from '../lib/api'

export const retentionActive=['queued','checking','listening','retrying','stopping']
export const retentionLabels:Record<string,string>={idle:'尚未开启',queued:'等待连接',checking:'正在检查',listening:'持续留存中',retrying:'等待重试',stopping:'正在暂停',paused:'已暂停',error:'需要处理'}
const date=(value:string)=>value?new Date(value).toLocaleString():'—'
export default function TelegramRetention(){
  const [sp,setSp]=useSearchParams(),name=sp.get('name')||''
  const [accounts,setAccounts]=useState<any[]>([]),[state,setState]=useState<any>({state:'idle'})
  const [dialogs,setDialogs]=useState<any[]>([]),[picked,setPicked]=useState<number[]>(sp.get('dialog')?[Number(sp.get('dialog'))]:[])
  const [interval,setIntervalValue]=useState(10),[query,setQuery]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('')
  const [reset,setReset]=useState(false),[batches,setBatches]=useState<any>({items:[]}),[cursor,setCursor]=useState(''),[history,setHistory]=useState<string[]>([])
  const alive=useRef(true),first=useRef(true),reading=useRef(false)
  const running=retentionActive.includes(state.state)
  async function read(){
    if(!name||reading.current)return;reading.current=true
    try{const r=await api.tgRetention(name);if(!alive.current)return;setState(r)
      if(first.current){first.current=false;if(r.dialog_ids?.length)setPicked(r.dialog_ids);setIntervalValue(r.interval||10)}
    }catch(e:any){if(alive.current)setError(e.message)}finally{reading.current=false}
  }
  useEffect(()=>{alive.current=true;api.tgAccounts().then(r=>{if(alive.current)setAccounts(r)}).catch(e=>{if(alive.current)setError(e.message)});void read();const timer=window.setInterval(read,3000);return()=>{alive.current=false;window.clearInterval(timer)}},[name])
  useEffect(()=>{let ok=true;if(name)api.tgEvents(name,cursor).then(r=>{if(ok)setBatches(r)}).catch(e=>{if(ok)setError(e.message)});return()=>{ok=false}},[name,cursor,state.last_batch_id])
  async function act(fn:()=>Promise<any>){setBusy(true);setError('');try{await fn();if(alive.current)await read()}catch(e:any){if(alive.current)setError(e.message)}finally{if(alive.current)setBusy(false)}}
  return <section className="tg-retention" aria-label="持续留存"><div className="tg-mode-heading"><div><span className="tg-mode-kicker">明确开启 · 按案件单独保存</span><h2>持续留存消息变化</h2><p>选择会话后，定期补取新增、编辑和可归属的删除事件。附件仅留存信息，文件按需另行下载。</p></div><Link className="tg-action" to={`/telegram/library${name?'?name='+encodeURIComponent(name):''}`}>检索本地记录 →</Link></div>
    {!name&&<div className="tg-task-toolbar"><label>1 · 选择案件账号<select aria-label="持续留存账号" value={name} onChange={e=>setSp({name:e.target.value})}><option value="">请选择账号</option>{accounts.map(a=><option key={a.account_id} value={a.account_id}>{a.display_name||a.name} · {a.case_id}</option>)}</select></label></div>}
    {error&&<p role="alert" className="tg-notice error">{error}</p>}
    {name&&<div className="tg-retention-grid"><div className="tg-task-card"><h3>1 · 选择要留存的会话</h3><p className="tg-footnote">最多 20 个会话；范围改变时从新的起点开始，已有事件文件保留。</p><button className="tg-action" disabled={busy||running} onClick={()=>act(async()=>{const r=await api.tgLiveDialogs(name,2000);if(alive.current)setDialogs(r.items)})}>读取会话列表</button><label className="tg-library-field">筛选会话<input aria-label="留存会话筛选" value={query} onChange={e=>setQuery(e.target.value)} placeholder="输入会话名称"/></label><div className="tg-retention-dialogs">{dialogs.filter(d=>d.name.toLowerCase().includes(query.toLowerCase())).map(d=><label key={d.id}><input type="checkbox" checked={picked.includes(d.id)} disabled={running||busy||(!picked.includes(d.id)&&picked.length>=20)} onChange={e=>setPicked(p=>e.target.checked?[...p,d.id]:p.filter(v=>v!==d.id))}/><span>{d.name}<small>{d.id} · {d.is_channel?'频道 / 超级群':d.is_group?'群组':'私聊'}</small></span></label>)}{!dialogs.length&&<p className="tg-footnote">点击上方按钮读取在线会话。读取列表不会开启留存。</p>}</div><p>已选 {picked.length} 个</p><div className="tg-retention-chips">{picked.map(id=><button key={id} className="tg-action" disabled={running||busy} onClick={()=>setPicked(p=>p.filter(v=>v!==id))}>{dialogs.find(d=>d.id===id)?.name||id} ×</button>)}</div></div>
      <div className="tg-task-card"><h3>2 · 开启与检查</h3><p><span className="tg-sync-state">{retentionLabels[state.state]||state.state}</span></p><p>{state.message||'开启后会先记录服务器当前位置，再留存后续变化。已有历史请使用范围采集。'}</p><label className="tg-library-field">检查间隔<select aria-label="留存检查间隔" value={interval} disabled={running||busy} onChange={e=>setIntervalValue(Number(e.target.value))}>{[5,10,30,60,300].map(n=><option key={n} value={n}>{n} 秒</option>)}</select></label><dl className="tg-retention-facts"><div><dt>最后成功检查</dt><dd>{date(state.last_checked_at)}</dd></div><div><dt>本轮已留存变化</dt><dd>{state.events||0} 项</dd></div><div><dt>当前范围</dt><dd>{state.dialog_ids?.length||0} 个会话</dd></div></dl>
        {state.error&&<p className="tg-notice error">{state.error}</p>}{state.index_error&&<p className="tg-notice error">事件已封存，检索索引需要更新：{state.index_error}</p>}
        {state.needs_reset&&<p className="tg-notice error">存在无法补齐的更新缺口。请查看事件批次，核对后重新建立起点；重新开始不能恢复缺失事件。</p>}
        {!running&&!!state.scope_id&&<label className="tg-reset-choice"><input type="checkbox" checked={reset} onChange={e=>setReset(e.target.checked)}/>从现在重新开始（保留旧批次，不再补取原位置）</label>}
        <div className="tg-sync-actions">{running?<button className="tg-action" disabled={busy||state.state==='stopping'} onClick={()=>act(()=>api.tgRetentionStop(name))}>暂停持续留存</button>:<button className="tg-action tg-primary" disabled={busy||!picked.length||(state.needs_reset&&!reset)} onClick={()=>act(()=>api.tgRetentionStart(name,{dialog_ids:picked,interval,reset}))}>{state.scope_id&&!reset?'继续持续留存':'开启持续留存'}</button>}<Link to={`/telegram/live?name=${encodeURIComponent(name)}`}>返回实时浏览 →</Link></div><p className="tg-footnote">同一登录身份与其他采集任务依次连接，繁忙时检查会延后。退出程序后暂停，重新打开需手动继续。无法保证获得服务端已丢弃的更新，也不能恢复未曾取得的删除内容。</p>
      </div></div>}
    {name&&<div className="tg-task-card tg-retention-history"><h3>3 · 核对事件批次</h3><p className="tg-footnote">每批记录包含读取位置、观察时间与内容哈希，并单独签名。点击后验证再展示。</p><div className="tg-event-batches">{batches.items.map((b:any)=><Link key={b.batch_id} to={`/telegram/events?name=${encodeURIComponent(name)}&batch=${b.batch_id}`}><strong>{date(b.observed_at)}</strong><span>批次 {b.batch_id.slice(0,12)} · 范围 {b.scope_id?.slice(0,8)} →</span></Link>)}</div>{!batches.items.length&&<p className="tg-empty">尚无事件批次</p>}<div className="tg-sync-actions"><button className="tg-action" disabled={!history.length} onClick={()=>{setCursor(history[history.length-1]);setHistory(h=>h.slice(0,-1))}}>上一页批次</button><button className="tg-action" disabled={!batches.has_more} onClick={()=>{setHistory(h=>[...h,cursor]);setCursor(batches.cursor)}}>下一页批次</button></div></div>}
  </section>
}
