import {useEffect,useState} from 'react'
import {useSearchParams} from 'react-router-dom'
import {FolderOpen,HardDrive,RefreshCw} from 'lucide-react'
import {api} from '../lib/api'

const size=(n:number)=>n>=1024**3?`${(n/1024**3).toFixed(2)} GB`:n>=1024**2?`${(n/1024**2).toFixed(1)} MB`:n>=1024?`${(n/1024).toFixed(1)} KB`:`${n} B`
const types:Record<string,string>={photo:'图片',video:'视频',voice:'语音',audio:'音频',document:'文件',sticker:'贴纸'}
export default function TelegramStorage(){
  const [params]=useSearchParams()
  const [data,setData]=useState<any>({cases:[],migrations:[]}),[caseId,setCaseId]=useState(params.get('case')||'')
  const [error,setError]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false),[loaded,setLoaded]=useState(false)
  const [modal,setModal]=useState<any>(null),[policy,setPolicy]=useState<any>({}),[target,setTarget]=useState(''),[plan,setPlan]=useState<any>(null),[op,setOp]=useState<any>({state:'idle'})
  async function refresh(){const d=await api.tgStorage();setData(d);setLoaded(true);setCaseId(v=>v||d.cases[0]?.case_id||'')}
  useEffect(()=>{let alive=true;Promise.all([api.tgStorage(),api.tgStorageOperation()]).then(([d,o])=>{if(alive){setData(d);setOp(o);setLoaded(true);setCaseId(v=>v||d.cases[0]?.case_id||'')}}).catch(e=>{if(alive)setError(e.message)});return()=>{alive=false}},[])
  const moving=['starting','copying'].includes(op.state)
  useEffect(()=>{if(!moving)return;let alive=true
    const timer=window.setInterval(()=>{api.tgStorageOperation().then(v=>{if(!alive)return;setOp(v);if(v.state==='done'){setNotice('迁移校验完成，已切换到新目录。旧副本仍保留。');void refresh()}if(v.state==='error')setError(v.message)}).catch(e=>{if(alive)setError(e.message)})},1000)
    return()=>{alive=false;window.clearInterval(timer)}
  },[moving])
  async function action(fn:()=>Promise<any>,message=''){setBusy(true);setError('');try{await fn();if(message)setNotice(message)}catch(e:any){setError(e.message)}finally{setBusy(false)}}
  const current=data.cases.find((c:any)=>c.case_id===caseId)
  function open(kind:string,account?:any,receipt?:any){setError('');setPlan(null);setTarget('');setModal({kind,account,receipt});if(account)setPolicy({...account.policy})}
  async function confirm(){
    if(modal.kind==='policy'){await api.tgStorageAction('policy/'+modal.account.account_id,policy,'PUT');setNotice('仅当前案件账号的后续附件下载使用此设置；已有封存文件保持不变。')}
    if(modal.kind==='migrate'){await api.tgStorageAction('migrate',{case_id:caseId,target:plan.target,confirm:true});setOp({state:'starting',done:0,total:0})}
    if(modal.kind==='clean'){await api.tgStorageAction('clean-previous/'+modal.receipt.id,{confirm:true});setNotice('已校验并清理旧目录副本。')}
    if(modal.kind==='cache'){await api.tgStorageAction('clean-cache',{confirm:true});setNotice('已清理模块临时缓存，案件资料保持不变。')}
    const kind=modal.kind;setModal(null);if(kind!=='migrate')await refresh()
  }
  return <section className="tg-storage" aria-label="存储管理">
    <div className="tg-mode-heading"><div><span className="tg-mode-kicker"><HardDrive size={16}/>本地存储</span><h2>存储与下载</h2><p>查看占用、控制附件大小，并安全迁移案件目录。</p></div><button className="tg-action" disabled={busy||moving} onClick={()=>action(refresh)}><RefreshCw size={15}/>重新统计</button></div>
    {error&&<p role="alert" className="tg-notice error">{error}</p>}{notice&&<p role="status" className="tg-notice">{notice}</p>}
    {moving&&<div className="tg-notice" role="status">正在复制并逐文件校验 {op.done||0} / {op.total||'…'}。完成前请保持工具打开。<progress max={op.total||1} value={op.done||0}/></div>}
    <label className="tg-storage-case">选择案件<select aria-label="存储案件" disabled={moving} value={caseId} onChange={e=>{setCaseId(e.target.value);setModal(null)}}>{data.cases.map((c:any)=><option key={c.case_id} value={c.case_id}>{c.title}</option>)}</select></label>
    {!loaded&&!error&&<p>正在统计文件占用…</p>}
    {current&&<>
      <article className="tg-storage-card"><div className="tg-storage-heading"><div><h3>{current.title}</h3><p className="tg-storage-path">{current.root}</p></div><div className="tg-sync-actions"><button className="tg-action" disabled={busy||moving} onClick={()=>action(()=>api.tgStorageAction('open',{case_id:caseId}))}><FolderOpen size={15}/>打开案件文件夹</button><button className="tg-action" disabled={busy||moving} onClick={()=>open('migrate')}>迁移案件目录</button></div></div><div className="tg-storage-metrics"><div>案件文件占用<strong>{size(current.bytes)}</strong></div><div>文件数量<strong>{current.files.toLocaleString()}</strong></div><div>所在磁盘可用<strong>{size(current.free_bytes)}</strong></div></div><p>{data.note}</p></article>
      <h3>案件内的账号</h3><div className="tg-storage-accounts">{current.accounts.map((a:any)=><article className="tg-storage-card" key={a.account_id}><div className="tg-storage-heading"><div><h3>{a.display_name}</h3><p>{size(a.bytes)} · {a.files.toLocaleString()} 个文件</p></div><button className="tg-action" disabled={busy||moving} onClick={()=>action(()=>api.tgStorageAction('open',{account_id:a.account_id}))}>打开文件夹</button></div><p>单附件 {a.policy.file_mb?size(a.policy.file_mb*1024**2):'不限'} · 每批附件 {a.policy.batch_mb?size(a.policy.batch_mb*1024**2):'不限'} · 保留空间 {size(a.policy.reserve_mb*1024**2)}</p><p>允许下载：{a.policy.media_types.map((t:string)=>types[t]).join('、')||'不下载附件'}</p><button className="tg-action" disabled={busy||moving} onClick={()=>open('policy',a)}>设置附件下载预算</button><small className="tg-account-id">{a.account_id}</small></article>)}</div>
    </>}
    <details className="tg-storage-card"><summary>临时缓存与迁移旧副本</summary><p>模块临时缓存：{size(data.cache_bytes||0)}。采集原件、登录凭据、OCR 结果和未封存采集目录均不在清理范围内。</p><button className="tg-action" disabled={busy||moving||!data.cache_files} onClick={()=>open('cache')}>清理临时缓存</button>{data.migrations.filter((r:any)=>!r.cleaned).map((r:any)=><div className="tg-storage-receipt" key={r.id}><strong>{r.case_id} · 已校验迁移</strong><p className="tg-storage-path">旧副本：{r.source}</p><p className="tg-storage-path">迁移目标：{r.target}</p><button className="tg-action" disabled={busy||moving} onClick={()=>open('clean',undefined,r)}>校验并清理旧副本</button></div>)}</details>
    {modal&&<div className="tg-account-modal-backdrop"><section className="tg-account-modal tg-storage-modal" role="dialog" aria-modal="true" aria-label={modal.kind==='policy'?'附件下载预算':modal.kind==='migrate'?'迁移案件目录':'确认清理'}>
      <h3>{modal.kind==='policy'?'附件下载预算':modal.kind==='migrate'?'迁移案件目录':'确认清理'}</h3>
      {modal.kind==='policy'&&<><p>{current?.title} · {modal.account.display_name}</p><div className="tg-storage-types">{Object.entries(types).map(([key,label])=><label key={key}><input type="checkbox" checked={policy.media_types.includes(key)} onChange={e=>setPolicy({...policy,media_types:e.target.checked?[...policy.media_types,key]:policy.media_types.filter((t:string)=>t!==key)})}/>{label}</label>)}</div>{[['file_mb','单个附件上限（MB）'],['batch_mb','每批附件总预算（MB）'],['reserve_mb','磁盘至少保留（MB）']].map(([key,label])=><label key={key}>{label}<input aria-label={label} type="number" min={0} max={1048576} step={1} value={policy[key]} onChange={e=>setPolicy({...policy,[key]:Number(e.target.value)})}/></label>)}<p>未勾选类型只保留消息和附件说明，不下载文件。大小/预算填 0 表示不限。每批预算在下一封存批次重新计算，持续同步可能累积占用。达到限制的附件会记录原因并暂停本轮同步；调整设置后手动补采。保存前需暂停所有采集任务。</p></>}
      {modal.kind==='migrate'&&<><p>1. 选择新目录 → 2. 检查空间 → 3. 复制校验并切换</p><p>请先暂停所有采集和同步。新目录必须尚未创建；原目录保留，之后可单独校验清理。</p><label>新案件目录<input aria-label="新案件目录" value={target} placeholder="例如 D:\\取证资料\\案件一" onChange={e=>{setTarget(e.target.value);setPlan(null)}}/></label><button className="tg-action" disabled={busy||!target.trim()} onClick={()=>action(async()=>setPlan(await api.tgStorageAction('migrate/preview',{case_id:caseId,target})))}>检查目标与空间</button>{plan&&<div className="tg-notice"><p>{plan.files} 个文件 · {size(plan.bytes)}</p><p>目标可用 {size(plan.free_bytes)} · 需要 {size(plan.required_bytes)}</p><p>{plan.enough_space?'空间足够，可以开始迁移。':'空间不足，请更换目标磁盘。'}</p></div>}</>}
      {modal.kind==='clean'&&<><p className="tg-storage-path">即将清理：{modal.receipt.source}</p><p>再次检查旧副本未变化，且当前目录的原始附件与封存文件完整。校验失败会保留旧副本；通过后删除旧目录，释放空间。</p></>}
      {modal.kind==='cache'&&<p>仅清理本模块 temporary-cache 内的临时文件，共 {size(data.cache_bytes||0)}。案件资料保持不变。</p>}
      {error&&<p role="alert" className="tg-notice error">{error}</p>}<div className="tg-sync-actions"><button className="tg-action" disabled={busy} onClick={()=>{setModal(null);setError('')}}>取消</button><button className="tg-action tg-primary" disabled={busy||(modal.kind==='migrate'&&!plan?.enough_space)} onClick={()=>action(confirm)}>{busy?'正在处理…':modal.kind==='migrate'?'确认开始迁移':modal.kind==='policy'?'保存设置':'确认清理'}</button></div>
    </section></div>}
  </section>
}
