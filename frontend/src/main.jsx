import React,{useEffect,useState} from 'react'
import {createRoot} from 'react-dom/client'
import {LayoutDashboard,ChartCandlestick,Filter,FlaskConical,Wallet,Bot,Database,CalendarClock,FileText,Radio,Settings,Leaf,Menu,X,ArrowUpRight,RefreshCw,ShieldCheck,Send} from 'lucide-react'
import {api,post,dateTime} from './api'
import {Button,Field,ErrorBox,useLoad} from './components'
import {Overview,Research,Backtests,Paper,Monitor} from './research-pages'
import {Strategies,StrategyScreener,StrategyScorecard} from './strategy-pages'
import {Sources,Models,Telegram} from './settings-pages'
import {Storage} from './storage-page'
import {Reports} from './reports-page'
import {AgentEvents} from './workflow-events'
import {EventSchedules} from './event-schedules'
import './styles.css'

const pages=[['overview','研究總覽',LayoutDashboard],['research','個股研究',ChartCandlestick],['strategies','策略管理',FlaskConical],['screener','條件選股',Filter],['scorecard','策略成績單',ChartCandlestick],['backtests','策略回測',FlaskConical],['paper','模擬帳戶',Wallet],['monitor','條件監控',Radio],['reports','研究報告',FileText],['agents','Agent 與事件',Bot],['sources','資料來源與網站',Database],['schedules','排程管理',CalendarClock],['models','模型與成本',Settings],['telegram','Telegram 通知',Send],['storage','資料庫與保存',Database]]
function App(){
 const [page,setPage]=useState(location.hash.slice(1)||'overview'),[refresh,setRefresh]=useState(0),[selected,setSelected]=useState(()=>sessionStorage.getItem('research_instrument')||''),[toast,setToast]=useState(''),[busy,setBusy]=useState(false),[auth,setAuth]=useState(false),[token,setToken]=useState(''),[mobile,setMobile]=useState(false)
 const {data:system}=useLoad('/system',refresh)
 const {data:instruments}=useLoad('/instruments?limit=3000',refresh)
 useEffect(()=>{const fn=()=>setPage(location.hash.slice(1)||'overview');const authfn=()=>setAuth(true);window.addEventListener('hashchange',fn);window.addEventListener('auth-required',authfn);return()=>{window.removeEventListener('hashchange',fn);window.removeEventListener('auth-required',authfn)}},[])
 useEffect(()=>{if(!selected&&instruments?.length)setSelected(instruments.find(x=>x.watched&&x.market!=='DEMO')?.id||instruments.find(x=>x.market==='TWSE'&&x.code==='2330')?.id||instruments.find(x=>x.market!=='DEMO'&&x.kind==='stock')?.id||instruments[0].id)},[instruments,selected])
 useEffect(()=>{if(toast){const timer=setTimeout(()=>setToast(''),6000);return()=>clearTimeout(timer)}},[toast])
 function go(id){location.hash=id;setMobile(false)}
 async function act(fn,message){setBusy(true);try{const result=await fn();setToast(message||'已完成');setRefresh(x=>x+1);return result}catch(e){setToast('操作失敗：'+e.message);throw e}finally{setBusy(false)}}
 useEffect(()=>{if(selected)sessionStorage.setItem('research_instrument',selected)},[selected])
 const props={refresh,act,busy,instruments:instruments||[],selected,setSelected,system,go}
 const Page={overview:Overview,research:Research,strategies:Strategies,screener:StrategyScreener,scorecard:StrategyScorecard,backtests:Backtests,paper:Paper,monitor:Monitor,reports:Reports,agents:AgentEvents,sources:Sources,schedules:EventSchedules,models:Models,telegram:Telegram,storage:Storage}[page]||Overview
 if(auth)return <main className="login"><div className="login-card"><Leaf size={28}/><h1>台股研究室</h1><p>輸入你在 .env 設定的 APP_TOKEN。</p><form onSubmit={async e=>{e.preventDefault();sessionStorage.setItem('app_token',token);try{await api('/system');setAuth(false);setRefresh(x=>x+1)}catch(e){setToast(e.message)}}}><Field label="應用存取密鑰"><input type="password" value={token} onChange={e=>setToken(e.target.value)} autoComplete="off" required/></Field><Button type="submit">開啟工作台</Button></form><p>{toast}</p></div></main>
 return <div className="app-shell"><aside className={'sidebar '+(mobile?'is-open':'')}><a className="brand" href="#overview"><span className="brand-icon"><ChartCandlestick size={23}/></span><div><strong>台股研究室</strong><small>RESEARCH TERMINAL</small></div></a><div className="nav-label">研究工作台</div><nav>{pages.map(([id,label,Icon],i)=><React.Fragment key={id}>{i===7&&<div className="nav-label separated">管理與設定</div>}<button title={label} aria-label={label} className={page===id?'nav-item active':'nav-item'} onClick={()=>go(id)}><Icon size={18}/><span>{label}</span>{id==='agents'&&<small>08</small>}</button></React.Fragment>)}</nav><div className="sidebar-bottom"><span className="connection-dot"/><div><strong>個人研究環境</strong><small>資料來源與模型由你管理</small></div></div></aside><div className="main-shell"><header className="topbar"><button className="icon-button mobile-toggle" onClick={()=>setMobile(x=>!x)} aria-label="開關導覽"><Menu size={21}/></button><span className="breadcrumb">工作台 <span>/</span> {pages.find(x=>x[0]===page)?.[1]}</span><div className="top-status"><span className="tiny-dot"/>{system?.llm_enabled?'LLM 已開啟':'全域推論關閉'}<span className="top-divider"/><span>台北時間</span><button className="icon-button" onClick={()=>setRefresh(x=>x+1)} aria-label="更新資料"><RefreshCw size={16}/></button></div></header><main className="content"><Page {...props}/></main><footer className="app-footer"><span>個人研究與模擬工具 · 資料日期以各來源為準</span><a href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">TradingView Lightweight Charts™ © 2025 TradingView, Inc. <ArrowUpRight size={12}/></a></footer></div>{toast&&<div className="toast" role="status">{toast}<button onClick={()=>setToast('')} aria-label="關閉提示"><X size={15}/></button></div>}</div>
}
createRoot(document.getElementById('root')).render(<App/> )
