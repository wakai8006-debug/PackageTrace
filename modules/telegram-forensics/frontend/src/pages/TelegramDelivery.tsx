import {useEffect,useRef,useState} from 'react'
import {useSearchParams} from 'react-router-dom'
import {api} from '../lib/api'

const size=(n:number)=>`${(n/1024/1024).toFixed(1)} MB`
export default function TelegramDelivery(){
  const [sp,setSp]=useSearchParams(),name=sp.get('name')||''
  const [accounts,setAccounts]=useState<any[]>([]),[dialog,setDialog]=useState(sp.get('dialog')||''),[ids,setIds]=useState(sp.get('messages')||'')
  const [from,setFrom]=useState(''),[to,setTo]=useState(''),[media,setMedia]=useState(true),[target,setTarget]=useState('')
  const [plan,setPlan]=useState<any>(null),[status,setStatus]=useState<any>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[verification,setVerification]=useState<any>(null)
  const alive=useRef(true),reading=useRef(false),running=['preparing','copying'].includes(status?.state)
  async function read(){if(!name||reading.current)return;reading.current=true;try{const r=await api.tgDelivery(name);if(alive.current)setStatus(r)}catch(e:any){if(alive.current)setError(e.message)}finally{reading.current=false}}
  useEffect(()=>{alive.current=true;api.tgAccounts().then(r=>{if(alive.current)setAccounts(r)}).catch(e=>{if(alive.current)setError(e.message)});void read();const t=window.setInterval(read,2000);return()=>{alive.current=false;window.clearInterval(t)}},[name])
  async function action(fn:()=>Promise<any>){setBusy(true);setError('');try{await fn();await read()}catch(e:any){if(alive.current)setError(e.message)}finally{if(alive.current)setBusy(false)}}
  function scope(){
    const did=dialog.trim()?Number(dialog):0
    if(dialog.trim()&&!Number.isSafeInteger(did))throw Error('请填写有效的会话 ID')
    const messages=ids.trim()?ids.trim().split(/[\s,，]+/).map(v=>{const n=Number(v);if(!did||!Number.isSafeInteger(n)||n<=0)throw Error('选定消息需要填写会话 ID 和正整数消息编号');return [did,n]}):[]
    return {dialog_ids:did?[did]:[],messages,date_from:from?new Date(from).toISOString():'',date_to:to?new Date(to).toISOString():'',media,target}
  }
  function change(fn:()=>void){fn();setPlan(null);setVerification(null)}
  const labels:Record<string,string>={idle:'尚未交付',preparing:'校验原始来源',copying:'正在生成文件夹',done:'交付完成',cancelled:'已取消',error:'交付未完成',interrupted:'上次交付中断'}
  return <section className="tg-delivery" aria-label="证据文件夹交付"><div className="tg-mode-heading"><div><span className="tg-mode-kicker">离线交付 · 保留原件</span><h2>导出证据文件夹</h2><p>选择范围 → 预览空间与缺口 → 生成文件夹。双击 index.html 可离线阅读，不生成 ZIP。</p></div></div>
    {!name&&<label className="tg-library-field">选择案件账号<select aria-label="交付账号" value={name} onChange={e=>setSp({name:e.target.value,view:'delivery'})}><option value="">请选择账号</option>{accounts.map(a=><option key={a.account_id} value={a.account_id}>{a.display_name||a.name} · {a.case_id}</option>)}</select></label>}
    {error&&<p className="tg-notice error" role="alert">{error}</p>}
    {name&&<><fieldset className="tg-task-card tg-delivery-form" disabled={busy||running}><legend>1 · 确定交付范围</legend><div className="tg-delivery-grid"><label>会话 ID<input aria-label="交付会话 ID" value={dialog} onChange={e=>change(()=>setDialog(e.target.value))} placeholder="留空：此账号全部已取得会话"/></label><label>选定消息编号<input aria-label="交付消息编号" value={ids} onChange={e=>change(()=>setIds(e.target.value))} placeholder="可选，用逗号分隔，例如 12,13,20"/></label><label>起始时间（本地）<input aria-label="交付起始时间" type="datetime-local" value={from} onChange={e=>change(()=>setFrom(e.target.value))}/></label><label>截止时间（本地）<input aria-label="交付截止时间" type="datetime-local" value={to} onChange={e=>change(()=>setTo(e.target.value))}/></label></div><p className="tg-footnote">时间筛选按已取得的消息发送时间；匹配消息的删除观察也会保留。单次最多 50000 条版本记录。</p><label><input type="checkbox" checked={media} onChange={e=>change(()=>setMedia(e.target.checked))}/>包含已下载且校验通过的附件</label><label className="tg-library-field">新文件夹完整路径<input aria-label="交付文件夹路径" value={target} onChange={e=>change(()=>setTarget(e.target.value))} placeholder="留空：在“文档”中自动创建唯一名称的文件夹"/></label><p className="tg-footnote">目标必须尚不存在，不覆盖已有目录。授权凭据、其他账号及范围外消息不会打包进入交付目录。</p><button className="tg-action tg-primary" onClick={()=>action(async()=>{const r=await api.tgDeliveryPreview(name,scope());if(alive.current)setPlan(r)})}>预览交付范围</button></fieldset>
      {plan&&<article className="tg-task-card"><h3>2 · 核对交付内容</h3><div className="tg-task-summary"><span>{plan.messages} 条消息</span><span>{plan.versions} 条版本</span><span>{plan.attachments} 个附件</span><span>{plan.gaps} 项待核对</span></div><p>预计占用 {size(plan.estimated_bytes)} · 磁盘可用 {size(plan.free_bytes)} · 另保留 128 MB</p><p className="tg-delivery-path">保存到：{plan.target}</p><p className="tg-footnote">{plan.note}</p>{!plan.enough_space&&<p className="tg-notice error">目标磁盘空间不足，请更换路径后重新预览。</p>}<button className="tg-action tg-primary" disabled={busy||running||!plan.enough_space} onClick={()=>action(async()=>{await api.tgDeliveryStart(name,plan.token);if(alive.current)setPlan(null)})}>确认生成文件夹</button></article>}
      {status?.state!=='idle'&&status&&<article className="tg-task-card" aria-label="交付进度"><h3>3 · {labels[status.state]||status.state}</h3><p>{status.message||'正在处理，切换页面不影响任务。'}</p>{running&&<p>已复制附件 {size(status.done_bytes||0)}</p>}<p className="tg-delivery-path">{status.target}</p><div className="tg-sync-actions">{running?<button className="tg-action" disabled={busy} onClick={()=>action(()=>api.tgDeliveryAction(name,'cancel'))}>取消本次交付</button>:<button className="tg-action" disabled={busy} onClick={()=>action(()=>api.tgDeliveryAction(name,'open'))}>打开交付文件夹</button>}{status.state==='done'&&<button className="tg-action" disabled={busy} onClick={()=>action(async()=>{const r=await api.tgDeliveryAction(name,'verify');if(alive.current)setVerification(r)})}>校验交付文件</button>}</div>{status.public_key_sha256&&<p className="tg-footnote tg-delivery-path">工具公钥指纹：{status.public_key_sha256}</p>}{verification&&<p role="status" className={'tg-notice'+(verification.valid?'':' error')}>{verification.valid?'校验通过：签名及清单内文件哈希一致。':verification.errors.join('；')}</p>}</article>}
    </>}
  </section>
}
