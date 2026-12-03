import {useEffect,useState} from 'react'
import {Link,useSearchParams} from 'react-router-dom'
import {api} from './lib/api'
export default function AccountScope(){
  const [sp,setSp]=useSearchParams(),name=sp.get('name')||sp.get('account')||''
  const [rows,setRows]=useState<any[]>([])
  useEffect(()=>{let alive=true;api.tgAccounts().then(r=>{if(alive)setRows(r)}).catch(()=>{});return()=>{alive=false}},[name])
  if(!name)return null
  const account=rows.find(a=>a.account_id===name||a.reference_key===name)
  return <div className="tg-account-scope" aria-label="当前取证对象"><div><small>当前取证对象</small><strong>{account?.display_name||'正在读取账号…'}</strong><span>案件 {account?.case_id||'—'} · Telegram ID {account?.telegram_user_id||'未核验'}</span></div><label>切换账号<select aria-label="切换当前账号" value={account?.account_id||name} onChange={e=>setSp(sp.has('account')?{account:e.target.value,case:rows.find(a=>a.account_id===e.target.value)?.case_id||''}:{name:e.target.value})}>{!account&&<option value={name}>{name}</option>}{rows.map(a=><option key={a.account_id} value={a.account_id}>{a.display_name} · {a.case_id} · {a.account_id.slice(0,6)}</option>)}</select></label><Link to="/telegram/accounts">账号中心 →</Link></div>
}
