import {Link,useSearchParams} from 'react-router-dom'
import TelegramData from './TelegramData'
import TelegramLibrary from './TelegramLibrary'
import TelegramDelivery from './TelegramDelivery'
export default function DataWorkspace({view:fixed}:{view?:string}){
  const [sp]=useSearchParams(),view=fixed||sp.get('view')||'browse',name=sp.get('name')||''
  const url=(next:string)=>{const p=new URLSearchParams();if(name)p.set('name',name);if(sp.get('dialog'))p.set('dialog',sp.get('dialog')!);p.set('view',next);return '/telegram/data?'+p}
  return <><nav className="tg-data-nav" aria-label="已下载数据功能"><Link className={view==='browse'?'selected':''} to={url('browse')}>会话与批次</Link><Link className={view==='search'?'selected':''} to={url('search')}>本地检索</Link><Link className={view==='delivery'?'selected':''} to={url('delivery')}>文件夹交付</Link></nav>{view==='search'?<TelegramLibrary/>:view==='delivery'?<TelegramDelivery/>:<TelegramData/>}</>
}
