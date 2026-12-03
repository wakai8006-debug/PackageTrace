import {useEffect,useState} from 'react'
import {api} from './lib/api'

const labels:Record<string,string>={requested_scope_finished:'本次请求范围已遍历',limited:'达到数量上限 · 范围有限',needs_review:'存在未取得项目',legacy_unassessed:'旧批次 · 未评估范围'}
const kinds:Record<string,string>={edited:'内容版本变化',newly_observed:'本地首次取得',not_returned:'本次未返回',media_recovered:'附件已补齐'}
export default function QualityPanel({name,revision,initialBatch}:{name:string;revision?:string;initialBatch?:string}){
  const [batches,setBatches]=useState<any[]>([]),[id,setId]=useState(''),[report,setReport]=useState<any>(null),[check,setCheck]=useState<any>(null)
  const [error,setError]=useState(''),[busy,setBusy]=useState(false),[page,setPage]=useState(0)
  const [incomplete,setIncomplete]=useState<any[]>([])
  useEffect(()=>{let alive=true;api.tgIncompleteBatches(name).then(r=>{if(alive)setIncomplete(r)}).catch(e=>{if(alive)setError(e.message)});return()=>{alive=false}},[name,revision])
  useEffect(()=>{let alive=true;api.tgAccountAcquisitions(name).then(rows=>{if(alive){setBatches(rows);if(initialBatch&&!rows.some((r:any)=>r.acquisition_id===initialBatch)){setError('当前账号未找到指定批次');return}setId(old=>initialBatch|| (revision&&rows.some((r:any)=>r.acquisition_id===revision)?revision:old||rows[0]?.acquisition_id||''))}}).catch(e=>{if(alive)setError(e.message)});return()=>{alive=false}},[name,revision,initialBatch])
  useEffect(()=>{let alive=true;setReport(null);setCheck(null);setError('');setPage(0)
    if(id)api.tgQuality(name,id).then(r=>{if(alive)setReport(r)}).catch(e=>{if(alive)setError(e.message)})
    return()=>{alive=false}
  },[name,id])
  async function verify(){setBusy(true);setError('');try{setCheck(await api.tgVerifyBatch(name,id))}catch(e:any){setError(e.message)}finally{setBusy(false)}}
  function download(){const url=URL.createObjectURL(new Blob([JSON.stringify({acquisition_id:id,report,verification:check},null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download=`TG-核对-${id}.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
  const observations=report?.observations||[]
  return <details className="tg-quality-panel" open={initialBatch?true:undefined}><summary>采集范围与文件核对 <span>{batches.length} 个封存批次</span></summary>
    <p>任务结束不等于历史完整。按批次检查实际取得内容、失败项目和文件一致性；旧批次不被改写。</p>
    <div className="tg-quality-toolbar"><label>核对批次<select aria-label="核对批次" value={id} disabled={busy||!!initialBatch} onChange={e=>setId(e.target.value)}>{batches.map(b=><option key={b.acquisition_id} value={b.acquisition_id}>{new Date(b.finished_at||b.created_at).toLocaleString()} · {b.messages||0} 条 · {b.acquisition_id.slice(0,8)}</option>)}</select></label><button className="tg-action" disabled={!id||busy} onClick={verify}>{busy?'校验中…':'离线校验文件'}</button><button className="tg-action" disabled={!report||busy} onClick={download}>导出核对报告</button></div>
    {error&&<p role="alert" className="tg-notice error">{error}</p>}
    {incomplete.map(row=><p className="tg-notice error" key={row.acquisition_id}>未封存目录 {row.acquisition_id}：{row.note}</p>)}
    {check&&<div className={`tg-notice ${check.valid?'':'error'}`} role="status"><strong>{check.valid?'签名与文件校验通过':'校验未通过'}</strong> · 已检查 {check.checked_files} 个文件<p>{check.note}</p>{check.errors?.map((e:string,i:number)=><p key={i}>{e}</p>)}</div>}
    {report&&<><p className="tg-quality-assessment">{labels[report.assessment]||report.assessment}</p><p className="tg-footnote">{report.note}</p>
      {!!report.unreturned_dialog_ids?.length&&<p className="tg-notice error">未返回的指定会话：{report.unreturned_dialog_ids.join('、')}</p>}
      <div className="tg-quality-dialogs">{report.dialogs?.map((d:any)=><article key={d.dialog_id}><strong>{d.name} · {d.messages} 条</strong><p>消息 ID 范围：{d.first_id??'—'} 至 {d.last_id??'—'} · 已保存附件 {d.media_saved} · 未保存附件 {d.media_not_saved}{d.media_policy_excluded?` · 按下载设置排除 ${d.media_policy_excluded}`:''}{d.limited?' · 达到本批数量上限':''}</p>{d.media_failures?.map((f:any)=><p className="tg-notice error" key={f.message_id}>消息 {f.message_id}：{f.reason}</p>)}</article>)}</div>
      {report.errors?.map((e:any,i:number)=><p className="tg-notice error" key={i}>{e.stage}：{e.error}</p>)}
      {!!observations.length&&<div className="tg-quality-observations"><h3>复查观察 · {observations.length} 项</h3>{observations.slice(page*50,(page+1)*50).map((o:any,i:number)=><details key={i}><summary>{kinds[o.kind]||o.kind} · 会话 {o.dialog_id} / 消息 {o.message_id}</summary>{o.before_text!==undefined&&o.before_text!==null&&<p>原记录：{o.before_text||'（无文字）'}</p>}{o.after_text!==undefined&&<p>本次取得：{o.after_text||'（无文字）'}</p>}<p>{o.note||'每次观察保存在独立批次中。'}</p>{o.previous_sources?.map((s:any)=><small key={s.acquisition_id}>原批次 {s.acquisition_id} </small>)}</details>)}<div className="tg-sync-actions"><button className="tg-action" disabled={!page} onClick={()=>setPage(p=>p-1)}>上一页观察</button><span>第 {page+1} / {Math.ceil(observations.length/50)} 页</span><button className="tg-action" disabled={(page+1)*50>=observations.length} onClick={()=>setPage(p=>p+1)}>下一页观察</button></div></div>}
    </>}
    {!id&&<p>还没有封存批次，采集后可在这里核对。</p>}
  </details>
}
