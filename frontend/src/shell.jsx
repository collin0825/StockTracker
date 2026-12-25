// What is around every page: the menu of a desktop, the two bars of a phone, the pages of a section, and which ledger is open.
import React,{useState} from 'react'
import {Bell,ChartLine,House,LogOut,Menu,Moon,Plus,RefreshCw,Settings,Sparkles,Sun,ReceiptText} from 'lucide-react'
import {Modal,TabBar} from './components'
import {ROLE_HELP,ROLE_NAME} from './family-page'
import {ROLE} from './site'
import {chooseTheme,useTheme} from './theme'

const ICON={home:House,ledger:ReceiptText,reminders:Bell,research:ChartLine,ai:Sparkles,settings:Settings}
const to=id=>'#'+id

function Count({section,todo}){
 const n=todo[section.id];return n?<span className={'nav-count'+(section.id==='reminders'?' danger':'')}>{n>99?'99+':n}<span className="sr-only">{section.id==='reminders'?' 件到期':' 筆待審核'}</span></span>:null
}
function Item({section,current,todo,onClick}){
 const Icon=ICON[section.id]
 return <a className="nav-item" href={to(section.pages[0].id)} aria-current={current===section.id?'page':undefined} onClick={onClick}><Icon size={18}/><span>{section.name}</span><Count section={section} todo={todo}/></a>
}

/** Which ledger the pages show. People without a shared one never see it. */
export function BookSwitch({space,spaces,me,enter,badge=false}){
 const open=spaces.filter(x=>!x.archived),all=[{id:me.id,name:'個人'},...open]
 if(!open.length)return null
 if(badge||all.length>2||open[0].name.length>7)return <label className={'book-select'+(badge?' badge-select':'')+(space.personal?'':' shared')}><select aria-label="帳本" value={space.id} onChange={e=>enter(e.target.value)}>{all.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
 return <div className="book-switch" role="group" aria-label="帳本">{all.map(x=><button type="button" key={x.id} data-book={x.id} className={x.id===me.id?'':'shared'} aria-pressed={space.id===x.id} onClick={()=>enter(x.id)}><i/>{x.name}</button>)}</div>
}

function ThemeSwitch(){
 const now=useTheme()
 return <div className="theme-switch" role="group" aria-label="深淺色">{[['light','淺色',Sun],['dark','深色',Moon]].map(([k,l,Icon])=><button type="button" key={k} aria-pressed={now===k} onClick={()=>chooseTheme(k)}><Icon size={15}/>{l}</button>)}</div>
}
function Person({me,onLogout,onClick}){
 return <div className="sidebar-user"><a className="user-chip" href="#settings/account" onClick={onClick}><span className="user-avatar">{(me.display_name||me.username||'?').slice(0,1).toUpperCase()}</span><span><strong>{me.display_name||me.username}</strong><small>{ROLE[me.role]}</small></span></a><button type="button" className="icon-button" onClick={onLogout} aria-label="登出" title="登出"><LogOut size={16}/></button></div>
}

export function Sidebar({sections,current,todo,books,me,onLogout,add}){
 return <aside className="sidebar"><a className="brand" href={to(sections[0].pages[0].id)}><span className="brand-mark" aria-hidden="true">W</span><span><strong>Wealth OS</strong><small>台股研究 × AI 記帳</small></span></a>
  <BookSwitch {...books}/>{add&&<button type="button" className="button yuzu wide" onClick={add}><Plus size={18}/>記一筆</button>}
  <nav aria-label="主選單">{sections.map(s=><Item key={s.id} section={s} current={current} todo={todo}/>)}</nav>
  <div className="sidebar-bottom"><ThemeSwitch/><Person me={me} onLogout={onLogout}/></div></aside>
}

/** The upper bar of a phone: the ledger where it matters, the page one is on, and what is due. */
export function TopBar({title,books,todo,reminders,refresh}){
 return <header className="topbar">{books&&<BookSwitch badge {...books}/>}<span className="topbar-title">{title}</span>
  {reminders&&<a className="icon-button" href="#reminders" aria-label={todo.reminders?`提醒，${todo.reminders} 件到期`:'提醒'}><Bell size={20}/>{!!todo.reminders&&<i className="dot"/>}</a>}
  <button type="button" className="icon-button" onClick={refresh} aria-label="更新資料"><RefreshCw size={18}/></button></header>
}

/** The lower bar of a phone. What does not fit is behind 「更多」. */
export function BottomBar({sections,current,todo,books,me,onLogout,add}){
 const [open,setOpen]=useState(false),find=id=>sections.find(s=>s.id===id),rest=sections.filter(s=>!['home','ledger','research'].includes(s.id)),close=()=>setOpen(false)
 const tab=id=>{const s=find(id),Icon=ICON[id];return s&&<a key={id} href={to(s.pages[0].id)} aria-current={current===id?'page':undefined}><span className="pill"><Icon size={19}/></span><span>{s.name}</span></a>}
 return <><nav className="bottom-nav" aria-label="主要功能">{tab('home')}{tab('ledger')}{add&&<button type="button" className="add" onClick={add} aria-label="記一筆"><Plus size={23}/></button>}{tab('research')}<button type="button" className={rest.some(s=>s.id===current)?'here':''} aria-haspopup="dialog" onClick={()=>setOpen(true)}><span className="pill"><Menu size={19}/></span><span>更多</span></button></nav>
  {open&&<Modal title="更多功能" className="sheet" light onClose={close}><div className="more"><BookSwitch {...books} enter={id=>{books.enter(id);close()}}/><nav aria-label="更多功能">{rest.map(s=><Item key={s.id} section={s} current={current} todo={todo} onClick={close}/>)}</nav><ThemeSwitch/><Person me={me} onLogout={()=>{close();onLogout()}} onClick={close}/></div></Modal>}</>
}

/** The pages of a section, and one line below for a group of them. */
export function SectionTabs({section,current,todo}){
 const pages=section.pages,groups=[...new Set(pages.map(p=>p.group).filter(Boolean))],inside=pages.filter(p=>p.group&&p.group===current?.group)
 if(pages.length<2)return null
 const all=pages.map(p=>({id:p.id,name:p.name,href:to(p.id),count:p.id==='ledger/review'?todo.ledger:0}))
 const items=[...all.filter(x=>!pages.find(p=>p.id===x.id).group),...groups.map(g=>({id:g,name:g,href:to(pages.find(p=>p.group===g).id)}))]
 return <><TabBar label={section.title||section.name} items={items} current={current?.group||current?.id} all={all} here={current?.id}/>{!!inside.length&&<TabBar pill label={current.group} items={all.filter(x=>inside.some(p=>p.id===x.id))} current={current.id}/>}</>
}

/** Says whose ledger this is, for as long as it is not one's own. */
export function SharedRibbon({space,me,enter}){
 return <div className="ribbon space-bar shared"><span>共用帳本「<strong>{space.name}</strong>」· 你是{ROLE_NAME[space.role]}<span className="desktop-only">（{ROLE_HELP[space.role]}）</span></span><button type="button" className="button secondary small" onClick={()=>enter(me.id)}>切回個人</button></div>
}
