// Entries are kept on the device first and sent right after, so one made without a network is not lost.
//
// entries  what this device still has to send, each with the id of the person who recorded it. Nobody
//          else sees or sends it; it stays when that person signs out, and is gone once it was accepted.
// kits     the names an empty form needs without a network (ledgers, accounts, categories). No balances,
//          and removed when the person signs out or somebody else signs in.
import {useEffect,useState} from 'react'
import {api,detailText,post} from './api'

const STORES={entries:'ref',kits:'user'}
const memory={entries:new Map(),kits:new Map()}   // where a browser refuses storage: still sends, but forgets when closed
let opening=null
function database(){
 opening||=new Promise((done,fail)=>{const r=indexedDB.open('wealth-os',1);r.onupgradeneeded=()=>{for(const [name,keyPath] of Object.entries(STORES))r.result.createObjectStore(name,{keyPath})};r.onsuccess=()=>{r.result.onclose=()=>{opening=null};done(r.result)};r.onerror=()=>fail(r.error)})
 return opening
}
async function store(name,mode,use){
 let db
 try{db=await database()}catch{const m=memory[name],answer=result=>({result});return use({getAll:()=>answer([...m.values()]),get:k=>answer(m.get(k)),put:x=>answer(m.set(x[STORES[name]],x)),delete:k=>answer(m.delete(k))}).result}
 return new Promise((done,fail)=>{const t=db.transaction(name,mode),r=use(t.objectStore(name));t.oncomplete=()=>done(r?.result);t.onerror=t.onabort=()=>fail(t.error||new Error('這個裝置無法保存資料'))})
}
const changed=()=>window.dispatchEvent(new Event('entries-changed'))
const entry=ref=>store('entries','readonly',s=>s.get(ref))
const save=x=>store('entries','readwrite',s=>s.put(x)).then(changed)
const drop=ref=>store('entries','readwrite',s=>s.delete(ref)).then(changed)
// One at a time, also across tabs: sending, changing and deleting must not meet halfway.
const turns={}
function alone(fn,what='entries'){const next=(turns[what]||Promise.resolve()).then(()=>locked('wealth-os-'+what,fn));turns[what]=next.catch(()=>{});return next}
// A frozen tab may sit on its lock. Going on without it is safe: the server records an entry only once.
async function locked(name,fn){
 let started=false
 if(!navigator.locks)return fn()
 try{return await navigator.locks.request(name,{signal:AbortSignal.timeout(25000)},()=>{started=true;return fn()})}catch(e){if(started)throw e;return fn()}
}

// ---------- waiting entries ----------
export async function waiting(user){return (await store('entries','readonly',s=>s.getAll())).filter(x=>x.user===user).sort((a,b)=>a.at-b.at)}
export async function waitingForAnyone(){return (await store('entries','readonly',s=>s.getAll())).length}
export function useWaiting(user){
 const [rows,setRows]=useState([])
 useEffect(()=>{let on=true;const load=()=>waiting(user).then(x=>on&&setRows(x)).catch(()=>{});load();window.addEventListener('entries-changed',load);return()=>{on=false;window.removeEventListener('entries-changed',load)}},[user])
 return rows
}
// The server may have it although the answer got lost: then only sending it again is safe, not changing it.
export const mayBeRecorded=x=>x.tries>0&&!x.error
const GONE='這筆剛剛已經送出，要修改請到記帳總覽'
/** Everything this device keeps for somebody whose account was deleted. */
export const forgetPerson=user=>alone(async()=>{for(const x of await waiting(user))await drop(x.ref);await dropKits()})
export const forget=ref=>alone(async()=>{if(!await entry(ref))throw new Error(GONE.replace('修改','刪除'));await drop(ref)})
// Not crypto.randomUUID: that one needs https.
function reference(){const b=crypto.getRandomValues(new Uint8Array(16));b[6]=b[6]&15|64;b[8]=b[8]&63|128;return [...b].map((x,i)=>([4,6,8,10].includes(i)?'-':'')+x.toString(16).padStart(2,'0')).join('')}

/** Send what is waiting, oldest first. Stops at the first sign that the server cannot be reached. */
export function send(user){return alone(()=>deliver(user))}
async function deliver(user){
 const result={sent:0,reached:true}
 for(const {ref} of await waiting(user)){
  if(navigator.onLine===false){result.reached=false;break}   // surely not sent, so the entry can still be changed
  const x=await entry(ref);if(!x||x.error)continue   // refused ones wait for the person
  const trying={...x,tries:x.tries+1};await save(trying)
  let r,data
  try{r=await fetch('/api/v1/ledger/transactions?space='+encodeURIComponent(x.ledger),{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Requested-With':'wos'},body:JSON.stringify({...x.body,client_ref:x.ref,recorded_by:x.user}),signal:AbortSignal.timeout?.(20000)});data=await r.json().catch(()=>null)}
  catch{result.reached=false;break}
  // Only an answer with the entry in it counts: the sign-in page of a hotel network also says 200.
  if(r.ok&&data?.id){await drop(x.ref);result.sent++;continue}
  const code=data?.detail?.code
  if(r.status===401||code==='other_account'){await save(x);window.dispatchEvent(new Event('auth-required'));result.reached=false;break}
  if(code==='password_change_required'){await save(x);window.dispatchEvent(new Event('password-change-required'));result.reached=false;break}
  if(r.status===500&&data)continue   // this one fails; the others need not wait for it
  if(!data?.detail||r.status>=500||[408,425,429].includes(r.status)){result.reached=false;break}
  await save({...trying,error:r.status===404&&data.detail==='找不到這個空間'?`你已經不能使用「${x.ledger_name}」這本帳，請改記到別本`:detailText(data.detail)})
 }
 return result
}

/** Keep, then try to send. Returns whether the server has it; throws when it was refused.
 *  With `ref` it replaces an entry that still waits; a new one that was refused is forgotten, as its form is still open. */
export async function record(user,ledger,body,currency,ref){
 const x={ref:ref||reference(),user,ledger:ledger.id,ledger_name:ledger.name,currency,body,at:Date.now(),tries:0}
 if(ref)await alone(async()=>{const old=await entry(ref);if(!old||mayBeRecorded(old))throw new Error(GONE);await save({...x,at:old.at})})
 else try{await save(x)}catch{await post('/ledger/transactions?space='+encodeURIComponent(ledger.id),{...body,client_ref:x.ref,recorded_by:user});return true}   // no room on the device
 navigator.storage?.persist?.().catch(()=>{})
 // A bad connection must not hold up the next entry: it is safe on the device and goes on being sent.
 await Promise.race([send(user),new Promise(r=>setTimeout(r,5000))])
 const left=await entry(x.ref)
 if(left?.error){if(!ref)await drop(x.ref);throw new Error(left.error)}
 return !left
}

// ---------- the names for a form without a network ----------
export async function kit(user){return store('kits','readonly',s=>s.get(user))}
export async function lastKit(){return (await store('kits','readonly',s=>s.getAll()))[0]}
const keep=(me,change)=>alone(async()=>{
 for(const other of await store('kits','readonly',s=>s.getAll()))if(other.user!==me.id)await store('kits','readwrite',s=>s.delete(other.user))
 const old=await kit(me.id)||{ledgers:[],used:{}};await store('kits','readwrite',s=>s.put({...old,...change(old),user:me.id,name:me.display_name||me.username}))
},'kits')
export async function dropKits(){for(const x of await store('kits','readonly',s=>s.getAll()))await store('kits','readwrite',s=>s.delete(x.user))}

/** Ask the server for one ledger's names and keep them. `used` is what this person usually picks there. */
export async function loadNames(me,ledger){
 const at='?space='+ledger.id,[accounts,categories]=await Promise.all([api('/ledger/accounts'+at),api('/ledger/categories'+at)])
 const used=(await kit(me.id).catch(()=>null))?.used?.[ledger.id]||habits((await api('/ledger/transactions'+at+'&limit=60')).filter(x=>x.created_by===me.id))
 const names={id:ledger.id,name:ledger.name,members:ledger.members.map(m=>({user_id:m.user_id,display_name:m.display_name,left:m.left})),
  accounts:accounts.filter(usable).map(a=>({id:a.id,name:a.name,currency:a.currency})),
  categories:categories.filter(c=>!c.archived&&!categories.some(x=>x.parent_id===c.id)).map(c=>({id:c.id,name:c.name,path:c.path,kind:c.kind}))}
 await keep(me,old=>({ledgers:old.ledgers.some(l=>l.id===ledger.id)?old.ledgers.map(l=>l.id===ledger.id?names:l):[...old.ledgers,names],used:{[ledger.id]:used,...old.used}})).catch(()=>{})
 return {...names,used}
}
/** Forget ledgers that can no longer be written to. */
export const keepOnly=(me,ids)=>keep(me,old=>({ledgers:old.ledgers.filter(l=>ids.includes(l.id)),used:Object.fromEntries(Object.entries(old.used).filter(([id])=>ids.includes(id)))}))
export const usable=a=>!a.archived&&a.access==='full'&&!a.shared_by   // accounts a new transaction can go to
function habits(rows){const count={};for(const x of rows)if(x.category_id)count[x.category_id]=(count[x.category_id]||0)+1;return {account:rows[0]?.account_id||'',categories:Object.keys(count).sort((a,b)=>count[b]-count[a]).slice(0,24)}}
export const remember=(me,ledger,x)=>keep(me,old=>{const was=old.used[ledger.id]||{categories:[]};return {used:{...old.used,[ledger.id]:{account:x.account_id||'',currency:x.currency||'',day:new Date().toDateString(),categories:x.category_id?[x.category_id,...was.categories.filter(c=>c!==x.category_id)].slice(0,24):was.categories}}}})
