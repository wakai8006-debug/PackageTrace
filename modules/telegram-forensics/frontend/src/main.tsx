import React from 'react'
import {createRoot} from 'react-dom/client'
import {HashRouter, Routes, Route, Navigate, NavLink,useLocation} from 'react-router-dom'
import TelegramManager from './pages/TelegramManager'
import DataWorkspace from './pages/DataWorkspace'
import TelegramLive from './pages/TelegramLive'
import './style.css'
import Connection from './Connection'
import AccountCenter from './pages/AccountCenter'
import TelegramStorage from './pages/TelegramStorage'
import TelegramTasks from './pages/TelegramTasks'
import TelegramEvidence from './pages/TelegramEvidence'
import AccountScope from './AccountScope'
import TelegramRetention from './pages/TelegramRetention'
import TelegramEvents from './pages/TelegramEvents'

class Boundary extends React.Component<React.PropsWithChildren, {error: string}> {
  state = {error: ''}
  static getDerivedStateFromError(error: Error) { return {error: error.message} }
  render() {return this.state.error ? <div className="m-8 rounded-xl border p-8">界面遇到错误：{this.state.error}。重新打开模块可重试，已保存的案件不受影响。</div> : this.props.children}
}
// Exports are handed to the native host and saved with a file dialog. Never
// navigate this trusted application into acquired HTML or remote content.
document.addEventListener('click', event => {
  const link = (event.target as Element)?.closest?.('a')
  if (!link) return
  const url = new URL(link.href, location.href)
  if (url.origin === location.origin && url.pathname.startsWith('/api/')) {
    event.preventDefault()
    ;(window as any).chrome?.webview?.postMessage({type:'module.download',url:url.href})
  }
})
function ScopedPages(){
  const location=useLocation(),params=new URLSearchParams(location.search),scope=params.get('name')||params.get('account')||''
  // Remount account-bound views so late responses cannot repaint a new account.
  return <React.Fragment key={`${location.pathname}:${scope}`}><AccountScope/><Routes><Route path="/telegram/retention" element={<TelegramRetention/>}/><Route path="/telegram/library" element={<DataWorkspace view="search"/>}/><Route path="/telegram/events" element={<TelegramEvents/>}/><Route path="/telegram/tasks" element={<TelegramTasks/>}/><Route path="/telegram/evidence" element={<TelegramEvidence/>}/><Route path="/telegram/storage" element={<TelegramStorage/>}/><Route path="/telegram/accounts" element={<AccountCenter/>}/><Route path="/telegram" element={<TelegramManager/>}/><Route path="/telegram/live" element={<TelegramLive/>}/><Route path="/telegram/data" element={<DataWorkspace/>}/><Route path="*" element={<Navigate to="/telegram/accounts" replace/>}/></Routes></React.Fragment>
}
function Header(){
  const location=useLocation(),p=new URLSearchParams(location.search),name=p.get('name')||p.get('account')||''
  const items=[['/telegram/accounts','账号中心'],['/telegram','账号与采集'],['/telegram/live','实时浏览'],['/telegram/data','已下载数据'],['/telegram/tasks','任务中心'],['/telegram/storage','存储管理']]
  return <header className="module-header"><div><span className="eyebrow">TELEGRAM FORENSICS</span><h1>TG 云取证</h1><p>在线浏览 · 本地留存 · 增量更新</p></div><nav>{items.map(([path,label])=><NavLink key={path} to={path+(name&&path!='/telegram/accounts'?'?name='+encodeURIComponent(name):'')} end={path==='/telegram'}>{label}</NavLink>)}</nav></header>
}
createRoot(document.getElementById('root')!).render(<Boundary><HashRouter><Header/><main className="module-body"><Connection/><ScopedPages/></main></HashRouter></Boundary>)
