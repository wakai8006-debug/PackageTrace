import {useEffect,useState} from 'react'
import {Link,useSearchParams} from 'react-router-dom'
import {api} from '../lib/api'
import QualityPanel from '../QualityPanel'

export default function TelegramEvidence(){
  const [sp]=useSearchParams(),name=sp.get('name')||'',batch=sp.get('batch')||'',dialog=Number(sp.get('dialog')),message=Number(sp.get('message'))
  const [data,setData]=useState<any>(null),[error,setError]=useState('')
  useEffect(()=>{let alive=true;setData(null);setError('');if(name&&batch&&dialog&&message)api.tgMessageContext(name,dialog,message,{before:5,after:5,acquisitionId:batch}).then(r=>{if(alive)setData(r)}).catch(e=>{if(alive)setError(e.message)});return()=>{alive=false}},[name,batch,dialog,message])
  return <section className="tg-evidence" aria-label="来源批次"><div className="tg-mode-heading"><div><span className="tg-mode-kicker">本地封存 · 原始观察</span><h2>来源批次</h2><p className="tg-wrap">{batch||'未选择批次'}</p><p>显示所选批次当时取得的内容；后续版本保存在其他批次。</p></div><Link className="tg-action" to={`/telegram/live?name=${encodeURIComponent(name)}`}>返回实时浏览</Link></div>{error&&<p role="alert" className="tg-notice error">{error}</p>}{data&&<div className="tg-evidence-context"><h3>{data.dialog?.name} · 消息 #{message}</h3>{data.dialog?.messages?.map((m:any)=><article key={m.id} className={m.id===message?'focused':''}><small>#{m.id} · {new Date(m.date).toLocaleString()}{m.id===message?' · 定位消息':''}</small><p>{m.text||'（无文字内容）'}</p>{m.media&&<p>附件类型：{m.media} · {m.media_file?'此批次有保存附件':'此批次未保存附件'}</p>}</article>)}</div>}{name&&batch&&<QualityPanel key={name+batch} name={name} initialBatch={batch}/>}<Link to={`/telegram/data?name=${encodeURIComponent(name)}`}>查看该账号全部已下载资料 →</Link></section>
}
