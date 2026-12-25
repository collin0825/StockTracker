import React,{useEffect,useRef,useState} from 'react'
import {createRoot} from 'react-dom/client'
import {ArrowUpRight,RefreshCw,X} from 'lucide-react'
import {api,post,workOn} from './api'
import {Actions,Again,Asking,Button,Empty,Loading,Notice,Panel,Rights,Space,ask,useLoad} from './components'
import {Route,SECTIONS,place} from './site'
import {BottomBar,SectionTabs,SharedRibbon,Sidebar,TopBar} from './shell'
import {Overview,Research} from './research-pages'
import {Backtests,Paper,Monitor} from './practice-pages'
import {Flows} from './flows-page'
import {Strategies,StrategyScreener,StrategyScorecard} from './strategy-pages'
import {Sources,Models} from './settings-pages'
import {Telegram} from './telegram-page'
import {ExternalMcp} from './mcp-page'
import {Storage} from './storage-page'
import {Reports} from './reports-page'
import {AiFlows} from './ai-flows-page'
import {AiRoles} from './ai-roles-page'
import {AiLogs} from './ai-logs-page'
import {AiSettings} from './ai-settings-page'
import {Home} from './home-page'
import {Ledger,Review,Imports,Advisor} from './ledger-pages'
import {LedgerSettings} from './ledger-settings-page'
import {Reminders} from './reminders-page'
import {EntryForm,OfflineStart,Waiting} from './quick-entry'
import {dropKits,keepOnly,loadNames,send,useWaiting,waiting} from './offline'
import {LoginPage,ForcedPassword,Account,Users} from './account-pages'
import {TelegramBots} from './telegram-bots-page'
import {registerApp} from './install-app'
import {Family,JoinDialog,takeInvitation} from './family-page'
import {takeSignup} from './signup-pages'
import './styles.css'

const VIEW={home:Home,ledger:Ledger,'ledger/review':Review,'ledger/imports':Imports,'ledger/family':Family,'ledger/advisor':Advisor,reminders:Reminders,
 research:Overview,'research/stock':Research,'research/flows':Flows,'research/strategies':Strategies,'research/screener':StrategyScreener,'research/scorecard':StrategyScorecard,'research/backtests':Backtests,'research/paper':Paper,'research/monitor':Monitor,'research/reports':Reports,
 'ai/flows':AiFlows,'ai/roles':AiRoles,'ai/logs':AiLogs,'ai/settings':AiSettings,'settings/ledger':LedgerSettings,'settings/account':Account,'settings/telegram':Telegram,
 'settings/admin/sources':Sources,'settings/admin/models':Models,'settings/admin/mcp':ExternalMcp,'settings/admin/bots':TelegramBots,'settings/admin/storage':Storage,'settings/admin/users':Users}
// What the role in the open ledger decides, not only the account.
const ROLE_RIGHTS=['add','edit_own','edit_any','manage','own']

takeInvitation()||takeSignup()   // before the login page, and out of the address bar
function App(){
 const [status,setStatus]=useState(null)
 // This path answers without signing in, so an error means no server. That must not close a workspace that is open.
 const load=()=>api('/auth/status').then(s=>{if(!s.authenticated)dropKits().catch(()=>{});setStatus(s)}).catch(()=>setStatus(s=>s?.authenticated?s:{unreachable:true}))
 useEffect(()=>{load();const fn=()=>load();window.addEventListener('auth-required',fn);window.addEventListener('password-change-required',fn);return()=>{window.removeEventListener('auth-required',fn);window.removeEventListener('password-change-required',fn)}},[])
 useEffect(()=>{if(!status?.authenticated)document.title='Wealth OS'},[status])
 async function logout(){
  const left=async()=>(await waiting(status.user.id).catch(()=>[])).length
  if(await left()){await send(status.user.id).catch(()=>{});const n=await left();if(n&&!await ask(`還有 ${n} 筆交易沒有送出。登出後會留在這台裝置，用同一個帳號再登入才會送出，其他人看不到內容。`,{title:'要登出嗎？',yes:'登出'}))return}
  try{await post('/auth/logout')}catch(e){if(e.code==='offline'){ask('連不上主機，所以還沒有登出。請連上後再登出一次。',{title:'還沒有登出',yes:'知道了',only:true});return}}
  await dropKits().catch(()=>{});sessionStorage.removeItem('research_instrument');sessionStorage.removeItem('space');workOn('');load()}
 if(!status)return <main className="login"><div className="login-card"><div className="login-brand"><span className="brand-mark" aria-hidden="true">W</span><h1>Wealth OS</h1></div><Loading/></div></main>
 if(status.unreachable)return <OfflineStart retry={load}/>
 if(!status.authenticated)return <LoginPage status={status} onDone={load}/>
 if(status.user?.must_change_password)return <ForcedPassword user={status.user} onDone={load} onLogout={logout}/>
 // Remount the workspace per user so nothing from a previous account stays in memory.
 return <Workspace key={status.user.id} me={status.user} onLogout={logout}/>
}
function Workspace({me,onLogout}){
 const [hash,setHash]=useState(location.hash.slice(1)),[refresh,setRefresh]=useState(0),[selected,setSelected]=useState(()=>sessionStorage.getItem('research_instrument')||''),[toast,setToast]=useState(''),[busy,setBusy]=useState(false),[adding,setAdding]=useState(false),[actions,setActions]=useState(null)
 const again=()=>setRefresh(x=>x+1),{data:system}=useLoad('/system',refresh)
 const [chosen,choose]=useState(()=>sessionStorage.getItem('space')||''),{data:spaces,error:spacesError}=useLoad(me.scopes.includes('ledger:read')||me.scopes.includes('wealth:read')?'/spaces':null,refresh),[invited,setInvited]=useState(()=>sessionStorage.getItem('invitation'))
 const own={id:me.id,name:'個人',role:'owner',can:ROLE_RIGHTS,members:[]},shared=(spaces||[]).filter(x=>x.kind==='household'),home=shared.find(x=>x.id===chosen&&!x.archived),space={...(home||own),personal:!home}
 workOn(space.personal?'':space.id)   // before any page below asks for data
 function enter(id){const next=id===me.id?'':id;sessionStorage.setItem('space',next);choose(next)}
 useEffect(()=>{const fn=()=>{enter(me.id);setToast('你已經不能使用這本帳，已切回個人帳本');again()};   // leave it first: asking again would only be refused again
  window.addEventListener('space-gone',fn);return()=>window.removeEventListener('space-gone',fn)},[])
 function noAccountNeeded(){if(sessionStorage.getItem('signup')){sessionStorage.removeItem('signup');setToast('你已經登入，不需要再註冊。註冊連結請給還沒有帳號的人')}}
 const {data:instruments}=useLoad(me.scopes.includes('research:read')?'/instruments?limit=3000':null,refresh)

 // ---------- where one is: the address decides, so back, forward and loading again all lead to the same page ----------
 const guard=useRef(new Set()),at=useRef(hash);at.current=hash
 useEffect(()=>{const fn=()=>{
  const next=location.hash.slice(1),[lost]=guard.current   // something is not saved: back to where it is, and ask first
  if(lost&&next!==at.current){history.replaceState(null,'','#'+at.current);ask(lost.text,{title:'還有沒儲存的修改',yes:'離開，不儲存',danger:true}).then(ok=>{if(ok){guard.current.clear();location.hash=next}});return}
  if(takeInvitation())setInvited(sessionStorage.getItem('invitation'));takeSignup();noAccountNeeded();setHash(location.hash.slice(1))};
  noAccountNeeded();window.addEventListener('hashchange',fn);return()=>window.removeEventListener('hashchange',fn)},[])
 const scope=x=>me.scopes.includes(x),can=x=>ROLE_RIGHTS.includes(x)?scope('ledger:write')&&space.can.includes(x):scope(x)&&(x!=='wealth:write'||space.can.includes('manage')),open=p=>!p.needs||can(p.needs)
 const sections=SECTIONS.map(s=>({...s,pages:s.pages.filter(open)})).filter(s=>s.pages.length),first=sections[0].pages[0]
 const quick=hash==='add',asked=place(quick?'ledger':hash),named=asked.page,page=named&&open(named)?named:named&&named.id!=='home'?null:asked.group?.find(open)||first,section=page?sections.find(s=>s.id===page.section.id):sections.find(s=>s.id===named.section.id)
 const address=page?page===named?asked.path:page.id:hash
 // A former address, or one that names only a part of the site, is replaced by the present one. #add is the shortcut of the installed app: the form, over the ledger.
 useEffect(()=>{if(quick)setAdding(true);if(address!==hash){history.replaceState(null,'','#'+address);setHash(address)}},[hash,address])
 useEffect(()=>{document.title=(page?.name||'不能使用')+' · Wealth OS'},[page])
 function go(id){if(place(id).page!==page)window.scrollTo(0,0);location.hash=id}

 useEffect(()=>{if(!selected&&instruments?.length)setSelected(instruments.find(x=>x.watched&&x.market!=='DEMO')?.id||instruments.find(x=>x.market==='TWSE'&&x.code==='2330')?.id||instruments.find(x=>x.market!=='DEMO'&&x.kind==='stock')?.id||instruments[0].id)},[instruments,selected])
 useEffect(()=>{if(toast){const timer=setTimeout(()=>setToast(''),6000);return()=>clearTimeout(timer)}},[toast])
 async function act(fn,message){setBusy(true);try{const result=await fn();setToast((typeof message==='function'?message(result):message)||'已完成');again();return result}catch(e){if(e.code==='conflict')again();if(e.code!=='unsettled')setToast((e.code==='conflict'?'':'操作失敗：')+e.message);throw e}finally{setBusy(false)}}
 useEffect(()=>{if(selected)sessionStorage.setItem('research_instrument',selected)},[selected])
 // What was recorded without a network: sent when the app opens, comes back into view or finds the network again.
 const mayRecord=me.scopes.includes('ledger:write'),writable=[own,...shared.filter(x=>!x.archived&&x.can.includes('add'))],unsent=useWaiting(me.id).some(x=>!x.error),[sending,setSending]=useState(false)
 async function sync(asked){setSending(true);const r=await send(me.id).catch(()=>({sent:0,reached:false}));setSending(false);if(r.sent){setToast(`已送出 ${r.sent} 筆`);again()}else if(asked===true&&!r.reached)setToast('還是連不上主機，恢復後會自動送出')}
 useEffect(()=>{const seen=()=>document.visibilityState==='visible'&&sync();seen();window.addEventListener('online',seen);document.addEventListener('visibilitychange',seen);return()=>{window.removeEventListener('online',seen);document.removeEventListener('visibilitychange',seen)}},[])
 useEffect(()=>{if(!unsent)return;const timer=setInterval(sync,60000);return()=>clearInterval(timer)},[unsent])
 // The names the form needs, kept for times without a network.
 useEffect(()=>{if(!mayRecord){dropKits().catch(()=>{});return}if(!spaces)return;let on=true;(async()=>{await keepOnly(me,writable.map(l=>l.id));for(const l of writable)if(on)await loadNames(me,l)})().catch(()=>{});return()=>{on=false}},[JSON.stringify(spaces&&writable.map(l=>[l.id,l.name,l.members]))])

 const about=page?.ledger,reading=chosen&&!spaces&&!spacesError   // never show one ledger while another was chosen
 // What waits for this person, beside the entries of the menu.
 const {data:review}=useLoad(can('edit_own')&&!reading?'/ledger/review?space='+encodeURIComponent(space.id):null,refresh),{data:due}=useLoad(scope('ledger:read')?'/reminders':null,refresh)
 const todo={ledger:review?.counts?.needs_review||0,reminders:(due?.items||[]).filter(x=>['overdue','soon'].includes(x.state)).length}
 const add=mayRecord?()=>setAdding(true):null,props={refresh,act,busy,instruments:instruments||[],selected,setSelected,system,due,go,me,spaces:shared,enter,add:()=>setAdding(true)}
 const books={space,spaces:shared,me,enter},frame={sections,current:section?.id,todo,books,me,onLogout,add},View=page&&VIEW[page.id]
 const readOnly=page?.changes&&!can(page.changes)&&(about&&!space.personal&&scope('ledger:write')?`你在「${space.name}」的角色只能查看這一頁，不能新增或修改。`:'你的帳號只能查看這一頁，不能新增或修改。')
 return <Rights.Provider value={can}><Space.Provider value={space}><Route.Provider value={{page,tab:page===named?asked.tab:'',go,guard}}><Again.Provider value={again}><div className="app-shell"><Sidebar {...frame}/><div className="main-shell">
  <TopBar title={page?.name||'不能使用'} books={about&&books} todo={todo} reminders={scope('ledger:read')&&section?.id!=='reminders'} refresh={again}/>
  {about&&!space.personal&&<SharedRibbon {...books}/>}
  <main className="content"><Waiting me={me} ledgers={writable} act={act} sync={()=>sync(true)} sending={sending}/>
   <header className="page-head"><h1>{section?.pages.length===1&&page?page.name:section?.title||section?.name||'不能使用'}</h1><div className="head-actions" ref={setActions}/><button type="button" className="icon-button desktop-only" onClick={again} aria-label="更新資料" title="更新資料"><RefreshCw size={16}/></button></header>
   {section&&<SectionTabs section={section} current={page} todo={todo}/>}{readOnly&&<Notice>{readOnly}</Notice>}
   <Actions.Provider value={actions}>{!page?<Panel><Empty title="你不能使用這一頁" text="你的帳號沒有開放這個功能，或是你在這本帳的角色不能使用。需要時請聯絡系統管理員，或這本帳的擁有者。" action={<Button secondary onClick={()=>go(first.id)}>回到{first.name}</Button>}/></Panel>:reading&&about?<Panel><Loading/></Panel>:<View key={about?page.id+space.id:page.id} {...props}/>}</Actions.Provider></main>
  {section?.id==='research'&&<footer className="app-footer"><span>個人研究與模擬工具 · 資料日期以各來源為準</span><a href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">TradingView Lightweight Charts™ © 2025 TradingView, Inc. <ArrowUpRight size={12}/></a></footer>}</div>
  <BottomBar {...frame}/>
  {adding&&mayRecord&&<EntryForm me={me} act={act} ledgers={writable} onClose={()=>setAdding(false)}/>}{invited&&<JoinDialog token={invited} act={act} onDone={id=>{sessionStorage.removeItem('invitation');setInvited(null);if(id){enter(id);go('ledger')}}}/>}{toast&&<div className="toast" role="status">{toast}<button type="button" onClick={()=>setToast('')} aria-label="關閉提示"><X size={15}/></button></div>}</div></Again.Provider></Route.Provider></Space.Provider></Rights.Provider>
}
registerApp()
createRoot(document.getElementById('root')).render(<><App/><Asking/></>)
