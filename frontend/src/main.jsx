import React,{useEffect,useState} from 'react'
import {createRoot} from 'react-dom/client'
import {LayoutDashboard,ChartCandlestick,ChartScatter,Filter,FlaskConical,Wallet,Bot,Database,CalendarClock,FileText,Radio,Settings,Menu,X,ArrowUpRight,RefreshCw,ShieldCheck,Send,PiggyBank,Receipt,ListChecks,FileSpreadsheet,Sparkles,SlidersHorizontal,UserCog,Users as UsersIcon,Plug,Plus,HousePlus,BellRing} from 'lucide-react'
import {api,post,workOn} from './api'
import {Button,Notice,Rights,Space,useLoad} from './components'
import {Overview,Research,Backtests,Paper,Monitor} from './research-pages'
import {Flows} from './flows-page'
import {Strategies,StrategyScreener,StrategyScorecard} from './strategy-pages'
import {Sources,Models} from './settings-pages'
import {Telegram} from './telegram-page'
import {ExternalMcp} from './mcp-page'
import {Storage} from './storage-page'
import {Reports} from './reports-page'
import {AgentEvents} from './workflow-events'
import {EventSchedules} from './event-schedules'
import {WealthOverview,Ledger,Review,Imports,Advisor,LedgerSettings} from './wealth-pages'
import {Reminders} from './reminders-page'
import {EntryForm,OfflineStart,Waiting} from './quick-entry'
import {dropKits,keepOnly,loadNames,send,useWaiting,waiting} from './offline'
import {LoginPage,ForcedPassword,Account,Users,UserBadge} from './account-pages'
import {TelegramBots} from './telegram-bots-page'
import {registerApp} from './install-app'
import {Family,JoinDialog,SpaceBar,takeInvitation} from './family-page'
import {takeSignup} from './signup-pages'
import './styles.css'

const pages=[['wealth','總資產總覽',PiggyBank],['ledger','記帳總覽',Receipt],['reminders','提醒',BellRing],['review','待審核',ListChecks],['imports','帳單對帳',FileSpreadsheet],['advisor','AI 財務顧問',Sparkles],['ledger-settings','記帳設定',SlidersHorizontal],['family','家庭共享',HousePlus],['overview','研究總覽',LayoutDashboard],['research','個股研究',ChartCandlestick],['flows','籌碼流向',ChartScatter],['strategies','策略管理',FlaskConical],['screener','條件選股',Filter],['scorecard','策略成績單',ChartCandlestick],['backtests','策略回測',FlaskConical],['paper','模擬帳戶',Wallet],['monitor','條件監控',Radio],['reports','研究報告',FileText],['agents','Agent 與事件',Bot],['sources','資料來源與網站',Database],['schedules','排程管理',CalendarClock],['models','模型與成本',Settings],['mcp','外部 MCP',Plug],['telegram-bots','Telegram 機器人',Send],['storage','資料庫與保存',Database],['users','使用者管理',UsersIcon],['account','帳號與登入',UserCog],['telegram','我的 Telegram',Send]]
const sections={wealth:'財務總覽',overview:'研究工作台',agents:'系統管理',account:'我的帳號'}
const sectionOf={};let section='';for(const [id] of pages)sectionOf[id]=section=sections[id]||section
// Shared system pages. The API refuses members on these (backend app/core/policy.py); hiding them is only tidiness.
const ADMIN_PAGES=['agents','sources','schedules','models','mcp','telegram-bots','storage','users']
// What a page needs to be useful, and what it needs to change anything.
const NEEDS={wealth:'wealth:read',ledger:'ledger:read',reminders:'ledger:read',review:'edit_own',imports:'manage',advisor:'ai:use','ledger-settings':'ledger:read',family:'ledger:read',...Object.fromEntries(['overview','research','flows','strategies','screener','scorecard','backtests','paper','monitor','reports'].map(x=>[x,'research:read'])),...Object.fromEntries(ADMIN_PAGES.map(x=>[x,'admin']))}
// Pages about one ledger: the switcher shows here, and what may be changed also depends on the role in that ledger.
const LEDGER_PAGES=['wealth','ledger','review','imports','advisor','ledger-settings'],ROLE_RIGHTS=['add','edit_own','edit_any','manage','own']
const CHANGES={'ledger-settings':'manage',...Object.fromEntries(['research','strategies','screener','backtests','paper','monitor'].map(x=>[x,'research:write']))}

takeInvitation()||takeSignup()   // before the login page, and out of the address bar
function App(){
 const [status,setStatus]=useState(null)
 // This path answers without signing in, so an error means no server. That must not close a workspace that is open.
 const load=()=>api('/auth/status').then(s=>{if(!s.authenticated)dropKits().catch(()=>{});setStatus(s)}).catch(()=>setStatus(s=>s?.authenticated?s:{unreachable:true}))
 useEffect(()=>{load();const fn=()=>load();window.addEventListener('auth-required',fn);window.addEventListener('password-change-required',fn);return()=>{window.removeEventListener('auth-required',fn);window.removeEventListener('password-change-required',fn)}},[])
 async function logout(){
  const left=async()=>(await waiting(status.user.id).catch(()=>[])).length
  if(await left()){await send(status.user.id).catch(()=>{});const n=await left();if(n&&!confirm(`還有 ${n} 筆交易沒有送出。登出後會留在這台裝置，用同一個帳號再登入才會送出，其他人看不到內容。要登出嗎？`))return}
  try{await post('/auth/logout')}catch(e){if(e.code==='offline'){alert('連不上主機，所以還沒有登出。請連上後再登出一次。');return}}
  await dropKits().catch(()=>{});sessionStorage.removeItem('research_instrument');sessionStorage.removeItem('space');workOn('');load()}
 if(!status)return <main className="login"><div className="login-card"><span className="brand-icon"><PiggyBank size={27}/></span><p>載入中…</p></div></main>
 if(status.unreachable)return <OfflineStart retry={load}/>
 if(!status.authenticated)return <LoginPage status={status} onDone={load}/>
 if(status.user?.must_change_password)return <ForcedPassword user={status.user} onDone={load} onLogout={logout}/>
 // Remount the workspace per user so nothing from a previous account stays in memory.
 return <Workspace key={status.user.id} me={status.user} onLogout={logout} reloadMe={load}/>
}
function Workspace({me,onLogout,reloadMe}){
 const [page,setPage]=useState(location.hash.slice(1)||'wealth'),[refresh,setRefresh]=useState(0),[selected,setSelected]=useState(()=>sessionStorage.getItem('research_instrument')||''),[toast,setToast]=useState(''),[busy,setBusy]=useState(false),[mobile,setMobile]=useState(false),[adding,setAdding]=useState(false)
 const {data:system}=useLoad('/system',refresh)
 const [chosen,choose]=useState(()=>sessionStorage.getItem('space')||''),{data:spaces,error:spacesError}=useLoad(me.scopes.includes('ledger:read')||me.scopes.includes('wealth:read')?'/spaces':null,refresh),[invited,setInvited]=useState(()=>sessionStorage.getItem('invitation'))
 const own={id:me.id,name:'個人',role:'owner',can:ROLE_RIGHTS,members:[]},shared=(spaces||[]).filter(x=>x.kind==='household'),home=shared.find(x=>x.id===chosen&&!x.archived),space={...(home||own),personal:!home}
 workOn(space.personal?'':space.id)   // before any page below asks for data
 function enter(id){const next=id===me.id?'':id;sessionStorage.setItem('space',next);choose(next)}
 useEffect(()=>{const fn=()=>{enter(me.id);setToast('你已經不能使用這本帳，已切回個人帳本');setRefresh(x=>x+1)};   // leave it first: asking again would only be refused again
  window.addEventListener('space-gone',fn);return()=>window.removeEventListener('space-gone',fn)},[])
 function noAccountNeeded(){if(sessionStorage.getItem('signup')){sessionStorage.removeItem('signup');setToast('你已經登入，不需要再註冊。註冊連結請給還沒有帳號的人')}}
 const {data:instruments}=useLoad(me.scopes.includes('research:read')?'/instruments?limit=3000':null,refresh)
 // #add is the shortcut of the installed app: the ledger with an empty form.
 useEffect(()=>{if(page==='add'){setAdding(true);history.replaceState(null,'','#ledger');setPage('ledger')}},[page])
 useEffect(()=>{const fn=()=>{if(takeInvitation())setInvited(sessionStorage.getItem('invitation'));takeSignup();noAccountNeeded();setPage(location.hash.slice(1)||'wealth')};noAccountNeeded();window.addEventListener('hashchange',fn);return()=>window.removeEventListener('hashchange',fn)},[])
 useEffect(()=>{if(!selected&&instruments?.length)setSelected(instruments.find(x=>x.watched&&x.market!=='DEMO')?.id||instruments.find(x=>x.market==='TWSE'&&x.code==='2330')?.id||instruments.find(x=>x.market!=='DEMO'&&x.kind==='stock')?.id||instruments[0].id)},[instruments,selected])
 useEffect(()=>{if(toast){const timer=setTimeout(()=>setToast(''),6000);return()=>clearTimeout(timer)}},[toast])
 function go(id){location.hash=id;setMobile(false)}
 async function act(fn,message){setBusy(true);try{const result=await fn();setToast((typeof message==='function'?message(result):message)||'已完成');setRefresh(x=>x+1);return result}catch(e){if(e.code==='conflict')setRefresh(x=>x+1);if(e.code!=='unsettled')setToast((e.code==='conflict'?'':'操作失敗：')+e.message);throw e}finally{setBusy(false)}}
 useEffect(()=>{if(selected)sessionStorage.setItem('research_instrument',selected)},[selected])
 // What was recorded without a network: sent when the app opens, comes back into view or finds the network again.
 const mayRecord=me.scopes.includes('ledger:write'),writable=[own,...shared.filter(x=>!x.archived&&x.can.includes('add'))],unsent=useWaiting(me.id).some(x=>!x.error),[sending,setSending]=useState(false)
 async function sync(asked){setSending(true);const r=await send(me.id).catch(()=>({sent:0,reached:false}));setSending(false);if(r.sent){setToast(`已送出 ${r.sent} 筆`);setRefresh(x=>x+1)}else if(asked===true&&!r.reached)setToast('還是連不上主機，恢復後會自動送出')}
 useEffect(()=>{const seen=()=>document.visibilityState==='visible'&&sync();seen();window.addEventListener('online',seen);document.addEventListener('visibilitychange',seen);return()=>{window.removeEventListener('online',seen);document.removeEventListener('visibilitychange',seen)}},[])
 useEffect(()=>{if(!unsent)return;const timer=setInterval(sync,60000);return()=>clearInterval(timer)},[unsent])
 // The names the form needs, kept for times without a network.
 useEffect(()=>{if(!mayRecord){dropKits().catch(()=>{});return}if(!spaces)return;let on=true;(async()=>{await keepOnly(me,writable.map(l=>l.id));for(const l of writable)if(on)await loadNames(me,l)})().catch(()=>{});return()=>{on=false}},[JSON.stringify(spaces&&writable.map(l=>[l.id,l.name,l.members]))])
 const props={refresh,act,busy,instruments:instruments||[],selected,setSelected,system,go,me,spaces:shared,enter,add:()=>setAdding(true)}
 const scope=x=>me.scopes.includes(x),can=x=>ROLE_RIGHTS.includes(x)?scope('ledger:write')&&space.can.includes(x):scope(x)&&(x!=='wealth:write'||space.can.includes('manage')),visible=pages.filter(([id])=>!NEEDS[id]||can(NEEDS[id])),shown=id=>visible.some(x=>x[0]===id)
 const current=shown(page)?page:visible[0][0]
 const Page={wealth:WealthOverview,ledger:Ledger,reminders:Reminders,review:Review,imports:Imports,advisor:Advisor,'ledger-settings':LedgerSettings,family:Family,overview:Overview,research:Research,flows:Flows,strategies:Strategies,screener:StrategyScreener,scorecard:StrategyScorecard,backtests:Backtests,paper:Paper,monitor:Monitor,reports:Reports,agents:AgentEvents,sources:Sources,schedules:EventSchedules,models:Models,mcp:ExternalMcp,telegram:Telegram,'telegram-bots':TelegramBots,storage:Storage,account:Account,users:Users}[current]||WealthOverview
 useEffect(()=>{document.querySelector('.nav-item.active')?.scrollIntoView({block:'nearest'})},[current])
 const tab=(id,label,Icon)=><button key={id} aria-current={current===id?'page':undefined} onClick={()=>go(id)}><Icon size={21}/><span>{label}</span></button>
 const about=LEDGER_PAGES.includes(current),reading=chosen&&!spaces&&!spacesError   // never show one ledger while another was chosen
 return <Rights.Provider value={can}><Space.Provider value={space}><div className="app-shell">{mobile&&<div className="drawer-shade" onClick={()=>setMobile(false)}/>}<aside className={'sidebar '+(mobile?'is-open':'')}><a className="brand" href="#wealth"><span className="brand-icon"><PiggyBank size={23}/></span><div><strong>Wealth OS</strong><small>台股研究 × AI 記帳</small></div></a><nav>{visible.map(([id,label,Icon],i)=><React.Fragment key={id}>{sectionOf[id]!==sectionOf[visible[i-1]?.[0]]&&<div className={'nav-label'+(i?' separated':'')}>{sectionOf[id]}</div>}<button title={label} aria-label={label} className={current===id?'nav-item active':'nav-item'} onClick={()=>go(id)}><Icon size={18}/><span>{label}</span></button></React.Fragment>)}</nav><div className="sidebar-bottom"><UserBadge me={me} onLogout={onLogout} go={go}/></div></aside><div className="main-shell"><header className="topbar"><span className="breadcrumb">工作台 <span>/</span> {visible.find(x=>x[0]===current)?.[1]}</span><div className="top-status"><span className={'tiny-dot'+(system?.llm_enabled?' on':'')}/>{system?.llm_enabled?'LLM 已開啟':'全域推論關閉'}<span className="top-divider"/><span>台北時間</span><button className="icon-button" onClick={()=>setRefresh(x=>x+1)} aria-label="更新資料"><RefreshCw size={16}/></button></div></header><main className="content"><Waiting me={me} ledgers={writable} act={act} sync={()=>sync(true)} sending={sending}/>{about&&<SpaceBar space={space} spaces={shared} me={me} enter={enter}/>}{CHANGES[current]&&!can(CHANGES[current])&&<Notice>{about&&!space.personal&&scope('ledger:write')?`你在「${space.name}」的角色只能查看這一頁，不能新增或修改。`:'你的帳號只能查看這一頁，不能新增或修改。'}</Notice>}{reading&&about?<p className="muted">讀取帳本…</p>:<Page key={about?space.id:current} {...props}/>}</main><footer className="app-footer"><span>個人研究與模擬工具 · 資料日期以各來源為準</span><a href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">TradingView Lightweight Charts™ © 2025 TradingView, Inc. <ArrowUpRight size={12}/></a></footer></div>
  <nav className="bottom-nav" aria-label="主要功能">{shown('wealth')&&tab('wealth','總覽',PiggyBank)}{shown('ledger')&&tab('ledger','記帳',Receipt)}{can('ledger:write')&&<button className="add" onClick={()=>setAdding(true)} aria-label="新增交易"><Plus size={25}/></button>}{shown('overview')&&tab('overview','研究',LayoutDashboard)}<button aria-expanded={mobile} onClick={()=>setMobile(x=>!x)}><Menu size={21}/><span>更多</span></button></nav>
  {adding&&can('ledger:write')&&<EntryForm me={me} act={act} ledgers={writable} onClose={()=>setAdding(false)}/>}{invited&&<JoinDialog token={invited} act={act} onDone={id=>{sessionStorage.removeItem('invitation');setInvited(null);if(id){enter(id);go('ledger')}}}/>}{toast&&<div className="toast" role="status">{toast}<button onClick={()=>setToast('')} aria-label="關閉提示"><X size={15}/></button></div>}</div></Space.Provider></Rights.Provider>
}
registerApp()
createRoot(document.getElementById('root')).render(<App/> )
