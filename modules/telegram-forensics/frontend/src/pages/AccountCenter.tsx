import {useEffect,useState} from 'react'
import {Link,useNavigate} from 'react-router-dom'
import {Users,Search,RefreshCw,Plus,ShieldCheck,Radio,FolderOpen} from 'lucide-react'
import {api} from '../lib/api'

const activeStates=['checking','downloading','waiting','stopping','retrying']
const stateNames:Record<string,string>={retrying:'等待重试',idle:'未开启同步',checking:'正在检查',downloading:'正在下载',waiting:'持续同步中',stopping:'正在暂停',paused:'同步已暂停',done:'本次更新完成',error:'同步需处理'}
export default function AccountCenter(){
  const navigate=useNavigate()
  const [data,setData]=useState<any>({accounts:[],cases:[]}),[caseId,setCaseId]=useState(''),[query,setQuery]=useState('')
  const [error,setError]=useState(''),[notice,setNotice]=useState(''),[loading,setLoading]=useState(true),[busy,setBusy]=useState(false)
  const [modal,setModal]=useState<{kind:string;account?:any}|null>(null),[label,setLabel]=useState(''),[proxy,setProxy]=useState(''),[draftCase,setDraftCase]=useState('')
  async function refresh(){const r=await api.tgAccountCenter();setData(r);return r}
  useEffect(()=>{let alive=true;let pending=false
    const read=async()=>{if(pending)return;pending=true;try{const r=await api.tgAccountCenter();if(alive){setData(r);setError('')}}catch(e:any){if(alive)setError(e.message)}finally{pending=false;if(alive)setLoading(false)}}
    void read();const timer=window.setInterval(read,5000);return()=>{alive=false;window.clearInterval(timer)}
  },[])
  function open(kind:string,account?:any){setError('');setNotice('');setModal({kind,account});setLabel(account?.display_name||'');setProxy('');setDraftCase(kind==='associate'?(data.cases.find((c:any)=>c.case_id!==account?.case_id)?.case_id||''):(caseId||data.cases[0]?.case_id||''))}
  async function submit(){if(!modal)return;setBusy(true);setError('');const a=modal.account
    try{
      if(modal.kind==='create'){const row=await api.tgCreateAccount(draftCase,label);setModal(null);navigate(`/telegram?account=${row.account_id}&case=${row.case_id}`);return}
      if(modal.kind==='associate'){await api.tgAssociate(a.account_id,draftCase);setNotice('已关联目标案件：复用登录授权，采集范围和文件独立保存。')}
      if(modal.kind==='unlink'){await api.tgSetAssociation(a.account_id,false);setNotice('已解除当前案件关联，已下载资料保留，其他案件继续可用。')}
      if(modal.kind==='restart'){await api.tgRestartProcess(a.account_id);setNotice('此账号进程已重启，任务保持暂停，请核对保存位置后继续。')}
      if(modal.kind==='rename')await api.tgRenameAccount(a.account_id,label)
      if(modal.kind==='remove'){await api.tgDeleteAccount(a.account_id);setNotice('本机登录凭据已移除。已下载资料和封存批次仍可查看；这不会远程注销 Telegram 会话。')}
      if(modal.kind==='proxy'){await api.tgSaveAccountConnection(a.account_id,proxy);setNotice('已保存此登录身份的连接设置，关联此身份的案件共用该设置。')}
      setModal(null);await refresh()
    }catch(e:any){setError(e.message)}finally{setBusy(false)}
  }
  async function action(fn:()=>Promise<any>,message:string){setBusy(true);setError('');try{await fn();setNotice(message);await refresh()}catch(e:any){setError(e.message)}finally{setBusy(false)}}
  const filtered=data.accounts.filter((a:any)=>(!caseId||a.case_id===caseId)&&[a.display_name,a.telegram_user_id,a.masked_phone,a.account_id].join(' ').toLowerCase().includes(query.toLowerCase()))
  return <section className="tg-accounts" aria-label="账号中心">
    <div className="tg-mode-heading"><div><span className="tg-mode-kicker"><Users size={15}/> 账号与案件</span><h2>账号中心</h2><p>先选取证对象，再进入在线浏览或本地资料。切换账号不会改变后台任务的归属。</p></div><div className="tg-sync-actions"><button className="tg-action" onClick={()=>action(refresh,'账号状态已刷新')} disabled={busy}><RefreshCw size={15}/>刷新</button><button className="tg-action tg-primary" onClick={()=>open('create')}><Plus size={15}/>添加账号</button></div></div>
    <div className="tg-account-summary"><span>{data.accounts.length} 个账号档案</span><span>{data.accounts.filter((a:any)=>activeStates.includes(a.sync?.state)).length} 个持续任务</span><span><ShieldCheck size={15}/>身份复用授权 · 案件资料独立</span></div>
    <div className="tg-account-filter"><label>所属案件<select aria-label="筛选案件" value={caseId} onChange={e=>setCaseId(e.target.value)}><option value="">全部案件</option>{data.cases.map((c:any)=><option key={c.case_id} value={c.case_id}>{c.title||c.case_id}</option>)}</select></label><label className="tg-account-search"><Search size={16}/><input aria-label="搜索账号" value={query} onChange={e=>setQuery(e.target.value)} placeholder="搜索备注、Telegram ID 或账号编号"/></label></div>
    {error&&!modal&&<p role="alert" className="tg-notice error">{error}</p>}{notice&&<p role="status" className="tg-notice">{notice}</p>}
    <div className="tg-account-grid">{filtered.map((a:any)=>{const running=activeStates.includes(a.sync?.state)||!!a.job;const linked=a.association_status!=='unlinked';const authorized=a.verified&&a.status!=='revoked'&&linked
      return <article className="tg-account-card" key={a.account_id} data-account-id={a.account_id}>
        <div className="tg-account-card-head"><span className="tg-account-avatar">{(a.display_name||'TG').slice(0,2)}</span><div><h3>{a.display_name}</h3><p>{a.case_title}</p></div><span className={`tg-sync-state ${a.status==='revoked'?'error':''}`}>{!linked?'案件关联已解除':a.status==='revoked'?'凭据已移除':authorized?'身份已核验':'待授权 / 核验'}</span></div>
        <dl className="tg-account-facts"><div><dt>Telegram ID</dt><dd>{a.telegram_user_id||'尚未核验'}</dd></div><div><dt>手机号</dt><dd>{a.masked_phone||'未记录'}</dd></div><div><dt>封存批次</dt><dd>{a.acquisitions?.length||0} 批</dd></div><div><dt>后台状态</dt><dd>{a.job?'采集中':stateNames[a.sync?.state]||'空闲'}</dd></div></dl>
        <p className="tg-account-links">关联案件：{(a.linked_cases||[]).map((c:any)=>c.title+(c.status==='unlinked'?'（已解除）':'')).join('、')}</p><p className="tg-account-id">账号编号 {a.account_id}</p>{a.runtime?.isolated&&<p className="tg-account-runtime">独立进程 · {a.runtime.state==='running'?`运行中 · PID ${a.runtime.pid}`:a.runtime.state==='crashed'?'异常退出 · 已保存位置保留':'尚未启动 / 已停止'} <button className="tg-action" disabled={busy} onClick={()=>open('restart',a)}>重启此账号进程</button></p>}
        {a.credential_error&&<p className="tg-notice error">{a.credential_error}</p>}
        {a.sync?.state==='error'&&<p className="tg-notice error">{a.sync.message}</p>}
        <div className="tg-account-primary-actions">{linked&&<Link className="tg-action tg-primary" to={`/telegram/live?name=${a.account_id}`}><Radio size={15}/>实时浏览</Link>}<Link className="tg-action" to={`/telegram/data?name=${a.account_id}`}><FolderOpen size={15}/>本地资料</Link></div>
        <div className="tg-account-secondary-actions"><button onClick={()=>open('rename',a)}>重命名</button>{linked&&<Link to={`/telegram?account=${authorized?a.account_id:(a.credential_owner_id||a.account_id)}`}>{authorized?'采集设置':'授权账号'}</Link>}<button disabled={busy||running||!linked||a.status==='revoked'} onClick={()=>action(()=>api.tgVerifyAccount(a.account_id),'账号身份核验通过')}>核验身份</button>{activeStates.includes(a.sync?.state)&&<button disabled={busy} onClick={()=>action(()=>api.tgSyncStop(a.account_id),'正在暂停所选账号，其他账号继续运行')}>暂停同步</button>}</div>
        <div className="tg-account-secondary-actions"><button disabled={busy||!authorized} onClick={()=>open('associate',a)}>关联其他案件</button>{linked?<button disabled={busy||running} onClick={()=>open('unlink',a)}>解除此案件关联</button>:<button disabled={busy} onClick={()=>action(()=>api.tgSetAssociation(a.account_id,true),'案件关联已恢复')}>恢复案件关联</button>}<Link to={`/telegram/storage?case=${a.case_id}`}>存储与下载设置</Link></div><details><summary>连接与凭据</summary><p>凭据由当前 Windows 用户加密保护。同一身份的关联案件共用授权和代理；移除凭据会影响这些案件的后续联网，已有资料保留。</p><div className="tg-account-secondary-actions"><button disabled={running||busy||a.connection_busy} onClick={()=>open('proxy',a)}>设置此账号代理</button><button disabled={running||busy||a.connection_busy||a.status==='revoked'} onClick={()=>open('remove',a)}>移除本机凭据</button></div></details>
      </article>
    })}</div>
    {!filtered.length&&<div className="tg-account-empty">{loading?'正在读取账号档案…':data.accounts.length?'当前筛选下没有账号':'尚未添加账号。先创建案件，再添加需要授权的账号。'}<Link to="/telegram">进入案件与授权引导 →</Link></div>}
    {modal&&<div className="tg-account-modal-backdrop"><section role="dialog" aria-modal="true" aria-label={modal.kind==='associate'?'关联其他案件':modal.kind==='unlink'?'解除此案件关联':modal.kind==='create'?'添加账号':modal.kind==='rename'?'重命名账号':modal.kind==='remove'?'移除本机凭据':modal.kind==='restart'?'重启账号进程':'账号连接设置'} className="tg-account-modal">
      <h3>{modal.kind==='associate'?'关联其他案件':modal.kind==='unlink'?'解除此案件关联':modal.kind==='create'?'添加账号':modal.kind==='rename'?'重命名账号':modal.kind==='remove'?'移除本机凭据':modal.kind==='restart'?'重启账号进程':'账号连接设置'}</h3>
      {modal.account&&<p>{modal.account.display_name} · {modal.account.case_title}<small className="tg-account-id">{modal.account.account_id}</small></p>}
      {modal.kind==='create'&&<label>所属案件<select aria-label="新账号所属案件" value={draftCase} onChange={e=>setDraftCase(e.target.value)}>{data.cases.map((c:any)=><option key={c.case_id} value={c.case_id}>{c.title||c.case_id}</option>)}</select></label>}
      {(modal.kind==='create'||modal.kind==='rename')&&<label>账号备注<input autoFocus aria-label="账号备注" maxLength={80} value={label} onChange={e=>setLabel(e.target.value)} placeholder="例如：案件一 · 涉案账号 A"/><small>备注可以相同，固定编号用于区分；重命名不会移动或修改封存文件。</small></label>}
      {modal.kind==='associate'&&<label>目标案件<select aria-label="关联目标案件" value={draftCase} onChange={e=>setDraftCase(e.target.value)}><option value="">请选择案件</option>{data.cases.filter((c:any)=>c.case_id!==modal.account.case_id).map((c:any)=><option key={c.case_id} value={c.case_id}>{c.title||c.case_id}</option>)}</select><small>复用当前身份的授权，不复制已有聊天。新案件自行选择会话、下载范围和同步位置；相同身份联网连接串行使用。</small></label>}
      {modal.kind==='unlink'&&<p>仅解除当前案件与登录身份的关联，不删除文件、不撤销授权；其他关联案件保持可用。之后可恢复关联。</p>}
      {modal.kind==='restart'&&<p>只停止并重启此账号进程。正在执行的任务会暂停，已封存资料保留；其他账号继续运行。重启后需手动继续任务。</p>}
      {modal.kind==='remove'&&<p>移除此登录身份在本机保存的凭据，将影响其所有关联案件：{(modal.account.linked_cases||[]).map((c:any)=>c.title).join('、')}。原始资料、封存批次和同步位置保留；再次联网需要重新授权。</p>}
      {modal.kind==='proxy'&&<label>此账号的代理<input autoFocus aria-label="账号代理地址" value={proxy} onChange={e=>setProxy(e.target.value)} placeholder="socks5://127.0.0.1:1080"/><small>输入新地址；留空并保存表示改为直连。关联此身份的所有案件共用该代理；其他身份和新账号默认设置保持独立。</small></label>}
      {error&&<p role="alert" className="tg-notice error">{error}</p>}
      <div className="tg-sync-actions"><button className="tg-action" disabled={busy} onClick={()=>{setModal(null);setError('')}}>取消</button><button className="tg-action tg-primary" disabled={busy||((modal.kind==='create'||modal.kind==='rename')&&!label.trim())||(['create','associate'].includes(modal.kind)&&(!draftCase||(modal.kind==='associate'&&draftCase===modal.account.case_id)))} onClick={submit}>{busy?'正在保存…':modal.kind==='associate'?'确认关联':modal.kind==='unlink'?'确认解除关联':modal.kind==='create'?'保存并授权':modal.kind==='remove'?'确认移除本机凭据':modal.kind==='restart'?'确认重启':'保存'}</button></div>
    </section></div>}
  </section>
}
