// The map of the site: six entries, the pages below each, what a page needs to be of use, and where former addresses lead.
// The API decides what is allowed (backend app/core/policy.py); a page that would be refused is only left out of the menus.
import {createContext,useContext,useEffect} from 'react'

const research=(id,name,changes)=>({id:'research'+(id&&'/'+id),name,needs:'research:read',changes})
const admin=(id,name)=>({id:'settings/admin/'+id,name,needs:'admin',group:'系統管理'})
// ledger: about the ledger chosen in the switcher. changes: the right to change something there; without it the page says so.
export const SECTIONS=[
 {id:'home',name:'總覽',pages:[{id:'home',name:'總資產總覽',needs:'wealth:read',ledger:true}]},
 {id:'ledger',name:'記帳',pages:[{id:'ledger',name:'記帳總覽',needs:'ledger:read',ledger:true},{id:'ledger/review',name:'待審核',needs:'edit_own',ledger:true},{id:'ledger/imports',name:'帳單對帳',needs:'manage',ledger:true},{id:'ledger/family',name:'家庭共享',needs:'ledger:read'},{id:'ledger/advisor',name:'AI 財務顧問',needs:'ai:use',ledger:true}]},
 {id:'reminders',name:'提醒',pages:[{id:'reminders',name:'提醒',needs:'ledger:read'}]},
 {id:'research',name:'研究',title:'台股研究',pages:[research('','研究總覽'),research('stock','個股研究','research:write'),research('flows','籌碼流向'),research('strategies','策略管理','research:write'),research('screener','條件選股','research:write'),research('scorecard','策略成績單'),research('backtests','策略回測','research:write'),research('paper','模擬帳戶','research:write'),research('monitor','條件監控','research:write'),research('reports','研究報告')]},
 {id:'ai',name:'AI 與流程',title:'AI 與研究流程',pages:[{id:'ai/flows',name:'流程',needs:'admin'},{id:'ai/roles',name:'角色',needs:'admin'},{id:'ai/logs',name:'執行紀錄',needs:'admin'},{id:'ai/settings',name:'設定',needs:'admin'}]},
 {id:'settings',name:'設定',pages:[{id:'settings/ledger',name:'記帳設定',needs:'ledger:read',ledger:true,changes:'manage'},{id:'settings/account',name:'帳號與登入'},{id:'settings/telegram',name:'我的 Telegram'},admin('sources','資料來源與網站'),admin('models','模型與成本'),admin('mcp','外部 MCP'),admin('bots','Telegram 機器人'),admin('storage','資料庫與保存'),admin('users','使用者管理')]},
]
for(const s of SECTIONS)for(const p of s.pages)p.section=s
export const PAGES=SECTIONS.flatMap(s=>s.pages)

// Former addresses: installed on phones, in bookmarks, and in what people sent each other. `#research` alone was one stock; it is the overview now.
const MOVED={wealth:'home',review:'ledger/review',imports:'ledger/imports',advisor:'ledger/advisor',family:'ledger/family','ledger-settings':'settings/ledger',overview:'research',
 ...Object.fromEntries(['flows','strategies','screener','scorecard','backtests','paper','monitor','reports'].map(x=>[x,'research/'+x])),
 agents:'ai/flows',schedules:'ai/flows','ai/flows/events':'ai/flows','ai/flows/agents':'ai/roles',...Object.fromEntries(['sources','models','mcp','storage','users'].map(x=>[x,'settings/admin/'+x])),'telegram-bots':'settings/admin/bots',account:'settings/account',telegram:'settings/telegram'}

/** Reads an address: {page, tab} of what it names, {group} when it names only a part of the site, and the address it should have. */
export function place(hash){
 const asked=hash.replace(/^#\/?/,'').replace(/\/+$/,''),path=MOVED[asked]||asked
 const page=PAGES.filter(p=>path===p.id||path.startsWith(p.id+'/')).sort((a,b)=>b.id.length-a.id.length)[0]
 // Of the pages below another one only those that exist: `ledger/nothing` is the ledger.
 return page?{page,tab:path.slice(page.id.length+1),path}:{group:PAGES.filter(p=>path&&p.id.startsWith(path+'/')),path}
}

export const ROLE={admin:'系統管理員',member:'一般使用者',viewer:'只能查看'}
/** Where the person is: {page, tab, go(address), guard}. */
export const Route=createContext({go:()=>{}})
/** While something is not saved, leaving the page has to be confirmed: text says what would be lost. */
export function useGuard(on,text){
 const {guard}=useContext(Route)
 useEffect(()=>{
  if(!on)return
  const mine={text},stay=e=>e.preventDefault();guard.current.add(mine);window.addEventListener('beforeunload',stay)
  return()=>{guard.current.delete(mine);window.removeEventListener('beforeunload',stay)}
 },[on,text])
}
/** The part of a page that is open, kept in the address: going back, sending the link and loading again all lead to the same one. */
export function useTab(keys){
 const {page,tab,go}=useContext(Route)
 return [keys.includes(tab)?tab:keys[0],k=>go(page.id+'/'+k)]
}
