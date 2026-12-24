import React,{useEffect,useState} from 'react'
import {createRoot} from 'react-dom/client'
import {LayoutDashboard,ChartCandlestick,Filter,FlaskConical,Wallet,Bot,Database,CalendarClock,FileText,Radio,Settings,Leaf,Menu,X,ArrowUpRight,RefreshCw,ShieldCheck,Send,PiggyBank,Receipt,ListChecks,FileSpreadsheet,Sparkles,SlidersHorizontal,UserCog,Users as UsersIcon,Plug,Plus,WifiOff} from 'lucide-react'
import {api,post,dateTime} from './api'
import {Button,Notice,Rights,useLoad} from './components'
import {Overview,Research,Backtests,Paper,Monitor} from './research-pages'
import {Strategies,StrategyScreener,StrategyScorecard} from './strategy-pages'
import {Sources,Models} from './settings-pages'
import {Telegram} from './telegram-page'
import {ExternalMcp} from './mcp-page'
import {Storage} from './storage-page'
import {Reports} from './reports-page'
import {AgentEvents} from './workflow-events'
import {EventSchedules} from './event-schedules'
import {WealthOverview,Ledger,Review,Imports,Advisor,LedgerSettings,AddTransaction} from './wealth-pages'
import {LoginPage,ForcedPassword,Account,Users,UserBadge} from './account-pages'
import {TelegramBots} from './telegram-bots-page'
import {registerApp} from './install-app'
import './styles.css'

const pages=[['wealth','總資產總覽',PiggyBank],['ledger','記帳總覽',Receipt],['review','待審核',ListChecks],['imports','帳單對帳',FileSpreadsheet],['advisor','AI 財務顧問',Sparkles],['ledger-settings','記帳設定',SlidersHorizontal],['overview','研究總覽',LayoutDashboard],['research','個股研究',ChartCandlestick],['strategies','策略管理',FlaskConical],['screener','條件選股',Filter],['scorecard','策略成績單',ChartCandlestick],['backtests','策略回測',FlaskConical],['paper','模擬帳戶',Wallet],['monitor','條件監控',Radio],['reports','研究報告',FileText],['agents','Agent 與事件',Bot],['sources','資料來源與網站',Database],['schedules','排程管理',CalendarClock],['models','模型與成本',Settings],['mcp','外部 MCP',Plug],['telegram-bots','Telegram 機器人',Send],['storage','資料庫與保存',Database],['users','使用者管理',UsersIcon],['account','帳號與登入',UserCog],['telegram','我的 Telegram',Send]]
const sections={wealth:'財務總覽',overview:'研究工作台',agents:'系統管理',account:'我的帳號'}
const sectionOf={};let section='';for(const [id] of pages)sectionOf[id]=section=sections[id]||section
// Shared system pages. The API refuses members on these (backend app/core/policy.py); hiding them is only tidiness.
const ADMIN_PAGES=['agents','sources','schedules','models','mcp','telegram-bots','storage','users']
// What a page needs to be useful, and what it needs to change anything.
const NEEDS={wealth:'wealth:read',ledger:'ledger:read',review:'ledger:write',imports:'ledger:write',advisor:'ai:use','ledger-settings':'ledger:read',...Object.fromEntries(['overview','research','strategies','screener','scorecard','backtests','paper','monitor','reports'].map(x=>[x,'research:read'])),...Object.fromEntries(ADMIN_PAGES.map(x=>[x,'admin']))}
const CHANGES={'ledger-settings':'ledger:write',...Object.fromEntries(['research','strategies','screener','backtests','paper','monitor'].map(x=>[x,'research:write']))}

function App(){
 const [status,setStatus]=useState(null)
 const load=()=>api('/auth/status').then(setStatus).catch(()=>setStatus({unreachable:true}))   // this path answers without signing in, so an error means no server
 useEffect(()=>{load();const fn=()=>load();window.addEventListener('auth-required',fn);window.addEventListener('password-change-required',fn);window.addEventListener('online',fn);return()=>{window.removeEventListener('auth-required',fn);window.removeEventListener('online',fn);window.removeEventListener('password-change-required',fn)}},[])
 async function logout(){try{await post('/auth/logout')}catch{}sessionStorage.removeItem('research_instrument');setStatus({authenticated:false,setup_required:false})}
 if(!status)return <main className="login"><div className="login-card"><Leaf size={28}/><p>載入中…</p></div></main>
 if(status.unreachable)return <main className="login"><div className="login-card"><WifiOff size={28}/><h1>連不上 Wealth OS</h1><p>請確認手機有網路，而且和主機連得上（例如 Tailscale 已開啟）。恢復後會自動重試。</p><Button onClick={load}>重試</Button></div></main>
 if(!status.authenticated)return <LoginPage status={status} onDone={load}/>
 if(status.user?.must_change_password)return <ForcedPassword user={status.user} onDone={load} onLogout={logout}/>
 // Remount the workspace per user so nothing from a previous account stays in memory.
 return <Workspace key={status.user.id} me={status.user} onLogout={logout} reloadMe={load}/>
}
function Workspace({me,onLogout,reloadMe}){
 const [page,setPage]=useState(location.hash.slice(1)||'wealth'),[refresh,setRefresh]=useState(0),[selected,setSelected]=useState(()=>sessionStorage.getItem('research_instrument')||''),[toast,setToast]=useState(''),[busy,setBusy]=useState(false),[mobile,setMobile]=useState(false),[adding,setAdding]=useState(false)
 const {data:system}=useLoad('/system',refresh)
 const {data:instruments}=useLoad(me.scopes.includes('research:read')?'/instruments?limit=3000':null,refresh)
 // #add is the shortcut of the installed app: the ledger with an empty form.
 useEffect(()=>{if(page==='add'){setAdding(true);history.replaceState(null,'','#ledger');setPage('ledger')}},[page])
 useEffect(()=>{const fn=()=>setPage(location.hash.slice(1)||'wealth');window.addEventListener('hashchange',fn);return()=>window.removeEventListener('hashchange',fn)},[])
 useEffect(()=>{if(!selected&&instruments?.length)setSelected(instruments.find(x=>x.watched&&x.market!=='DEMO')?.id||instruments.find(x=>x.market==='TWSE'&&x.code==='2330')?.id||instruments.find(x=>x.market!=='DEMO'&&x.kind==='stock')?.id||instruments[0].id)},[instruments,selected])
 useEffect(()=>{if(toast){const timer=setTimeout(()=>setToast(''),6000);return()=>clearTimeout(timer)}},[toast])
 function go(id){location.hash=id;setMobile(false)}
 async function act(fn,message){setBusy(true);try{const result=await fn();setToast(message||'已完成');setRefresh(x=>x+1);return result}catch(e){setToast('操作失敗：'+e.message);throw e}finally{setBusy(false)}}
 useEffect(()=>{if(selected)sessionStorage.setItem('research_instrument',selected)},[selected])
 const props={refresh,act,busy,instruments:instruments||[],selected,setSelected,system,go,me,add:()=>setAdding(true)}
 const can=x=>me.scopes.includes(x),visible=pages.filter(([id])=>!NEEDS[id]||can(NEEDS[id])),shown=id=>visible.some(x=>x[0]===id)
 const current=shown(page)?page:visible[0][0]
 const Page={wealth:WealthOverview,ledger:Ledger,review:Review,imports:Imports,advisor:Advisor,'ledger-settings':LedgerSettings,overview:Overview,research:Research,strategies:Strategies,screener:StrategyScreener,scorecard:StrategyScorecard,backtests:Backtests,paper:Paper,monitor:Monitor,reports:Reports,agents:AgentEvents,sources:Sources,schedules:EventSchedules,models:Models,mcp:ExternalMcp,telegram:Telegram,'telegram-bots':TelegramBots,storage:Storage,account:Account,users:Users}[current]||WealthOverview
 const tab=(id,label,Icon)=><button key={id} aria-current={current===id?'page':undefined} onClick={()=>go(id)}><Icon size={21}/><span>{label}</span></button>
 return <Rights.Provider value={can}><div className="app-shell">{mobile&&<div className="drawer-shade" onClick={()=>setMobile(false)}/>}<aside className={'sidebar '+(mobile?'is-open':'')}><a className="brand" href="#wealth"><span className="brand-icon"><PiggyBank size={23}/></span><div><strong>Wealth OS</strong><small>台股研究 × AI 記帳</small></div></a><nav>{visible.map(([id,label,Icon],i)=><React.Fragment key={id}>{sectionOf[id]!==sectionOf[visible[i-1]?.[0]]&&<div className={'nav-label'+(i?' separated':'')}>{sectionOf[id]}</div>}<button title={label} aria-label={label} className={current===id?'nav-item active':'nav-item'} onClick={()=>go(id)}><Icon size={18}/><span>{label}</span>{id==='agents'&&<small>10</small>}</button></React.Fragment>)}</nav><div className="sidebar-bottom"><UserBadge me={me} onLogout={onLogout} go={go}/></div></aside><div className="main-shell"><header className="topbar"><span className="breadcrumb">工作台 <span>/</span> {visible.find(x=>x[0]===current)?.[1]}</span><div className="top-status"><span className="tiny-dot"/>{system?.llm_enabled?'LLM 已開啟':'全域推論關閉'}<span className="top-divider"/><span>台北時間</span><button className="icon-button" onClick={()=>setRefresh(x=>x+1)} aria-label="更新資料"><RefreshCw size={16}/></button></div></header><main className="content">{CHANGES[current]&&!can(CHANGES[current])&&<Notice>你的帳號只能查看這一頁，不能新增或修改。</Notice>}<Page {...props}/></main><footer className="app-footer"><span>個人研究與模擬工具 · 資料日期以各來源為準</span><a href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">TradingView Lightweight Charts™ © 2025 TradingView, Inc. <ArrowUpRight size={12}/></a></footer></div>
  <nav className="bottom-nav" aria-label="主要功能">{shown('wealth')&&tab('wealth','總覽',PiggyBank)}{shown('ledger')&&tab('ledger','記帳',Receipt)}{can('ledger:write')&&<button className="add" onClick={()=>setAdding(true)} aria-label="新增交易"><Plus size={25}/></button>}{shown('overview')&&tab('overview','研究',LayoutDashboard)}<button aria-expanded={mobile} onClick={()=>setMobile(x=>!x)}><Menu size={21}/><span>更多</span></button></nav>
  {adding&&can('ledger:write')&&<AddTransaction refresh={refresh} act={act} onClose={()=>setAdding(false)}/>}{toast&&<div className="toast" role="status">{toast}<button onClick={()=>setToast('')} aria-label="關閉提示"><X size={15}/></button></div>}</div></Rights.Provider>
}
registerApp()
createRoot(document.getElementById('root')).render(<App/> )
