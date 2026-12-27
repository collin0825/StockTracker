// Recording by hand: the form behind the + button, what still waits to be sent, and the start screen without a server.
import React,{useContext,useEffect,useMemo,useRef,useState} from 'react'
import {Check as CheckIcon,CloudUpload,Delete,PencilLine,Plus,Trash2,WifiOff} from 'lucide-react'
import {dateTime} from './api'
import {ask,Button,Check,ErrorBox,Field,Modal,Notice,Space} from './components'
import {ReceiptFacts,cleanReceiptItems,receiptSummary,usePhoto} from './receipt'
import {SplitFields,newSplit,shown,splitBody,splitProblem} from './split-panel'
import {forget,kit,lastKit,loadNames,mayBeRecorded,record,remember,useWaiting} from './offline'

export const CURRENCIES=['TWD','USD','JPY','EUR','CNY','HKD','GBP','AUD','CAD','CHF','SGD','KRW','THB','NZD','SEK','ZAR','MYR','IDR','PHP','VND']
const TYPES={expense:'支出',income:'收入',transfer:'轉帳'},DAYS={today:'今天',yesterday:'昨天',other:'其他時間'}
// datetime-local works in local time; toISOString() would show UTC (eight hours early in Taiwan).
const local=d=>new Date(d-d.getTimezoneOffset()*60e3).toISOString().slice(0,16)
const digits=v=>{const [whole,...rest]=v.normalize('NFKC').replace(/[^\d.]/g,'').split('.');return whole.replace(/^0+(?=\d)/,'').slice(0,9)+(rest.length?'.'+rest.join('').slice(0,2):'')}

// Kept names first, so the form is there at once; then the current ones, when the server answers.
function useNames(me,ledger,offline){
 const [state,set]=useState({})
 useEffect(()=>{let on=true;set({});(async()=>{
  const k=await kit(me.id).catch(()=>null),had=k?.ledgers.find(l=>l.id===ledger.id)
  if(on&&had)set({names:{...had,used:k.used[ledger.id]}})
  if(!offline)try{const fresh=await loadNames(me,ledger);if(on)set({names:fresh})}catch(e){if(on&&!had)set({error:e.message})}
 })();return()=>{on=false}},[ledger.id,offline])
 return state
}

// Opened from anywhere: the + of the phone navigation, the ledger page, the shortcut of the installed app, or an entry that waits.
export function EntryForm({me,ledgers,act,onClose,entry,offline=false}){
 const space=useContext(Space),[id,choose]=useState(entry?.ledger||space.id),ledger=ledgers.find(x=>x.id===id)||ledgers[0],{names,error:unread}=useNames(me,ledger,offline)
 const phone=useMemo(()=>matchMedia('(pointer:coarse) and (max-width:720px)').matches,[]),amount=useRef(null),last=useRef('')
 const [form,setForm]=useState(()=>entry?{...entry.body,currency:entry.body.currency||'',day:'other',at:local(new Date(entry.body.occurred_at))}:{amount:'',merchant:'',direction:'expense',category_id:'',counter_account_id:'',note:'',day:'today',at:local(new Date())})
 const [split,setSplit]=useState(()=>{const s=newSplit(ledger.members,me),had=entry?.body.split;return had?{...s,on:true,paid_by:had.paid_by||'',method:had.method,parts:Object.fromEntries(Object.keys(s.parts).map(u=>{const p=had.parts.find(x=>x.user_id===u);return [u,{in:!!p,value:p?.value??''}]}))}:s})
 const [error,setError]=useState(''),[busy,setBusy]=useState(false),[typing,setTyping]=useState(false),[saved,setSaved]=useState('')
 const set=(k,v)=>{setError('');setForm(f=>({...f,[k]:v}))}
 const [receipt,setReceipt]=useState(null),photo=usePhoto({ledger,offline,onRead:fromPhoto}),store=useRef(null)
 useEffect(()=>{if(!entry)amount.current?.focus()},[])
 // Not chosen yet: what was used last time. The currency only on the same day, so that no trip abroad goes on at home.
 const used=names?.used||{categories:[]},accounts=names?.accounts||[],known=x=>!names||accounts.some(a=>a.id===x)?x:''
 const account=known(form.account_id??used.account??'')||'',own=accounts.find(a=>a.id===account)?.currency||(account&&!names?'':'TWD')
 const foreign=form.currency??(used.day===new Date().toDateString()?used.currency:'')??'',currency=foreign||own
 const transfer=form.direction==='transfer',arrives=transfer&&accounts.find(a=>a.id===form.counter_account_id)?.currency,exchange=arrives&&currency&&arrives!==currency,together=!transfer&&ledger.members.filter(m=>!m.left).length>1
 const choices=(names?.categories||[]).filter(c=>c.kind===form.direction),category=choices.find(c=>c.id===form.category_id)
 const often=useMemo(()=>{const mine=used.categories.filter(x=>choices.some(c=>c.id===x)),top=new Set([...mine,...choices.map(c=>c.id)].slice(0,7));return choices.filter(c=>top.has(c.id))},[names,form.direction])
 const name=form.merchant.trim()||category?.name||(transfer?'轉帳':'')
 // What was read goes into the fields; what was not stays as it is.
 function fromPhoto(r){
  const items=(r.items||[]).map(x=>({...x,amount:x.amount==null?'':String(Number(x.amount))}))
  const next={...r,items}
  setReceipt(next);setSaved('');setError('');if(r.recorded)return
  // An electronic invoice is from Taiwan, wherever this phone is by now; other receipts are from where it is.
  const today=new Date(Date.now()+8*36e5).toISOString().slice(0,10),moment=r.date&&new Date(`${r.date}T${r.time||'12:00'}:00${r.from==='invoice'?'+08:00':''}`),at=moment&&local(new Date(Math.min(moment,Date.now())))
  setForm(f=>({...f,direction:'expense',category_id:f.direction==='expense'?f.category_id:'',amount:r.amount?String(Number(r.amount)):f.amount,merchant:r.store||f.merchant,note:r.note,currency:r.currency===own?'':r.currency,...(!at?{}:r.date===today&&!r.time?{day:'today'}:{day:'other',at}),invoice:r.number&&r.date?{number:r.number,date:r.date,seller:r.seller}:undefined}))
  if(!r.store&&!phone)store.current?.focus()
 }
 function onReceiptItems(nextItems){
  if(!receipt)return
  const prevNote=receipt.note,nextNote=receiptSummary(nextItems,receipt.number,receipt.more)
  setReceipt(r=>r&&{...r,items:nextItems,note:nextNote})
  setForm(f=>({...f,note:!f.note||f.note===prevNote?nextNote:f.note}))
 }
 const forgetPhoto=()=>{photo.stop();setReceipt(null);setForm(({invoice,...f})=>({...f,note:receipt&&f.note===receipt.note?'':f.note}))}
 function another(next){setReceipt(r=>r&&{...r,similar:[]});choose(next);setSplit(newSplit(ledgers.find(x=>x.id===next).members,me));setForm(({account_id,...f})=>({...f,category_id:'',counter_account_id:''}))}
 function problem(){
  if(!Number(form.amount))return '請輸入金額'
  if(!name)return '請填商家，或選一個分類'
  if(form.day==='other'&&!form.at)return '請選時間'
  if(transfer&&account&&account===form.counter_account_id)return '轉出和轉入不能是同一個帳戶'
  return together&&splitProblem(split,form.amount,currency)
 }
 async function save(again){
  const wrong=problem();if(wrong){setError(wrong);return}
  const when=form.day==='today'?new Date():form.day==='yesterday'?new Date(Date.now()-864e5):new Date(form.at)
  const body={amount:form.amount,merchant:name,direction:form.direction,occurred_at:when.toISOString(),currency:foreign||null,account_id:account||null,counter_account_id:transfer&&form.counter_account_id||null,counter_amount:exchange&&Number(form.counter_amount)?form.counter_amount:null,category_id:category?.id||(names?null:form.category_id||null),note:form.note||'',split:together?splitBody(split):null,...(form.invoice&&form.direction==='expense'?{invoice:form.invoice}:{}),...(receipt&&!receipt.recorded&&form.direction==='expense'?{receipt_items:cleanReceiptItems(receipt.items),receipt_more:receipt.more||0}:{})}
  const same=[form.direction,form.amount,name].join('|');if(same===last.current&&!await ask(`剛剛才記過「${name} ${shown(form.amount,currency)}」，要再記一筆嗎？`,{yes:'再記一筆'}))return
  const text=there=>there?ledgers.length>1?`已記到「${ledger.name}」`:'已新增交易':'已存在這台裝置，連上主機後會自動送出'
  setBusy(true);setError('')
  try{
   const there=await act(()=>record(me.id,ledger,body,currency,entry?.ref),text);last.current=same
   remember(me,ledger,{account_id:account,category_id:category?.id,currency:foreign}).catch(()=>{})
   if(!again){onClose();return}
   setSaved(`${name} ${shown(form.amount,currency)}：${text(there)}`);setSplit(newSplit(ledger.members,me))
   photo.stop();setReceipt(null);setForm(({invoice,...f})=>({...f,...(receipt?{day:'today'}:{}),amount:'',counter_amount:'',merchant:'',category_id:'',note:'',account_id:account,currency:foreign}));amount.current?.focus()
  }catch(x){setError(x.message)}finally{setBusy(false)}
 }
 const press=k=>{setSaved('');set('amount',k==='back'?form.amount.slice(0,-1):digits(form.amount+k))}
 const pick=(label,key,rows,empty)=><Field label={label}><select value={key==='account_id'?account:form[key]||''} onChange={e=>set(key,e.target.value)}><option value="">{empty}</option>{rows.map(a=><option key={a.id} value={a.id}>{a.name}{a.currency!=='TWD'?` · ${a.currency}`:''}</option>)}</select></Field>
 return <Modal title={entry?'修改還沒送出的交易':'記一筆'} onClose={onClose}><form className="entry" noValidate onSubmit={e=>{e.preventDefault();save(false)}} onFocus={e=>setTyping(e.target!==amount.current&&e.target.matches('input:not([type=checkbox]),textarea'))} onBlur={()=>setTyping(false)}>
  <div className="entry-fields">
   <div className="entry-top">{ledgers.length>1&&<div className="entry-ledger"><Field label="記到"><select aria-label="記到哪本帳" value={ledger.id} onChange={e=>another(e.target.value)}>{ledgers.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></Field></div>}
   {form.direction==='expense'&&!entry&&(receipt?<ReceiptFacts receipt={receipt} total={form.amount} onItemsChange={onReceiptItems} onRemove={forgetPhoto}/>:photo.buttons(phone))}</div>
   {ledger.id!==me.id&&<small className="muted">這本帳的成員都看得到這筆</small>}
   <div className="tabs entry-type" role="group" aria-label="類型">{Object.entries(TYPES).map(([k,l])=><button type="button" key={k} className={form.direction===k?'active':''} aria-pressed={form.direction===k} onClick={()=>{set('direction',k);set('category_id','')}}>{l}</button>)}</div>
   <label className="entry-amount"><span>{currency==='TWD'?'NT$':currency}</span><input ref={amount} aria-label="金額" placeholder="0" autoComplete="off" inputMode={phone?'none':'decimal'} value={form.amount} onChange={e=>{setSaved('');set('amount',digits(e.target.value))}}/></label>
   {!transfer&&<div className="entry-categories" role="group" aria-label="常用分類"><small>{unread?'讀不到分類，可以先記，之後再補':'分類（不選就自動判斷）'}</small>{often.map(c=><button type="button" key={c.id} title={c.path} className={form.category_id===c.id?'active':''} aria-pressed={form.category_id===c.id} onClick={()=>set('category_id',form.category_id===c.id?'':c.id)}>{often.some(x=>x!==c&&x.name===c.name)?c.path:c.name}</button>)}
    <select aria-label="分類" value={form.category_id||''} onChange={e=>set('category_id',e.target.value)}><option value="">更多</option>{choices.map(c=><option key={c.id} value={c.id}>{c.path}</option>)}</select></div>}
   <Field label={transfer?'說明':'商家／說明'}><input ref={store} value={form.merchant} maxLength={500} enterKeyHint="done" placeholder={category?`不填就寫「${category.name}」`:transfer?'可以不填':'選了分類就可以不填'} onChange={e=>set('merchant',e.target.value)}/></Field>
   <div className="form-grid">{pick(transfer?'從哪個帳戶':'帳戶','account_id',accounts,'未指定')}{transfer&&pick('到哪個帳戶','counter_account_id',accounts,'未指定')}{exchange&&<div className="whole"><Field label={`實際收到（${arrives}）`} hint="不填就用當天匯率估算"><input inputMode="decimal" autoComplete="off" value={form.counter_amount||''} onChange={e=>set('counter_amount',digits(e.target.value))}/></Field></div>}
    <div className={'field '+(transfer||form.day==='other'?'whole':'')}><span>時間</span><div className="tabs entry-day" role="group" aria-label="時間">{Object.entries(DAYS).map(([k,l])=><button type="button" key={k} className={form.day===k?'active':''} aria-pressed={form.day===k} onClick={()=>set('day',k)}>{l}</button>)}</div>{form.day==='other'&&<input type="datetime-local" aria-label="交易時間" value={form.at} onChange={e=>set('at',e.target.value)}/>}</div></div>
   {together&&<><Check checked={split.on} onChange={e=>setSplit({...split,on:e.target.checked})}>要分帳（有人先付，大家分攤）</Check>{split.on&&<SplitFields value={split} onChange={x=>{setError('');setSplit(x)}} members={ledger.members} me={me} amount={form.amount} currency={currency}/>}</>}
   <details open={!!(foreign||form.note&&!receipt)||undefined}><summary>幣別與備註</summary><div className="form-grid"><Field label="幣別" hint={currency&&currency!=='TWD'?'支出統計會依當日匯率換算成新台幣':''}><select value={foreign} onChange={e=>set('currency',e.target.value)}><option value="">跟隨帳戶（{own||'—'}）</option>{CURRENCIES.map(c=><option key={c} value={c}>{c}</option>)}</select></Field><Field label="備註"><input value={form.note||''} maxLength={500} onChange={e=>set('note',e.target.value)}/></Field></div></details>
  </div>
  <div className="entry-foot"><ErrorBox message={error}/>{saved&&!error&&<p className="entry-saved" role="status">{saved}</p>}
   {phone&&!typing&&<div className="entry-pad" role="group" aria-label="數字鍵盤">{['1','2','3','4','5','6','7','8','9','.','0','back'].map(k=><button type="button" key={k} aria-label={k==='back'?'刪除一個數字':k==='.'?'小數點':undefined} onPointerDown={e=>e.preventDefault()} onClick={()=>press(k)}>{k==='back'?<Delete size={20}/>:k}</button>)}</div>}
   <div className="modal-actions">{!entry&&<Button type="button" secondary disabled={busy} onClick={()=>save(true)}>再記一筆</Button>}<Button type="submit" className="yuzu" busy={busy}>{!entry&&<CheckIcon size={17}/>}{entry?'保存':'記下這筆'}</Button></div></div>
  {!entry&&photo.inputs}
 </form></Modal>
}

/** What this device still has to send. Always in sight while there is something: an iPhone only sends while the app is open. */
export function Waiting({me,ledgers,act,sync,sending,offline=false,onOpen}){
 const rows=useWaiting(me.id),[show,setShow]=useState(false),[open,setOpen]=useState(false),[changing,change]=useState(null),some=rows.length>0,refused=rows.filter(x=>x.error).length
 useEffect(()=>{if(!some){setShow(false);return}const t=setTimeout(()=>setShow(true),1500);return()=>clearTimeout(t)},[some])   // not for the blink every entry takes
 useEffect(()=>{onOpen?.(open||!!changing)},[open,changing])
 async function remove(x){
  if(!await ask(mayBeRecorded(x)?`「${x.body.merchant}」可能已經送到主機，只是沒收到回覆。從這裡刪除後，請到記帳總覽確認有沒有這一筆。要刪除嗎？`:`刪除「${x.body.merchant} ${shown(x.body.amount,x.currency)}」？它還沒有送出，刪除後就沒有了。`,{yes:'刪除',danger:true}))return
  await act(()=>forget(x.ref),'已刪除').catch(()=>{})
 }
 if(changing)return <EntryForm me={me} ledgers={ledgers} act={act} entry={changing} offline={offline} onClose={()=>change(null)}/>
 return <>{some&&show&&<div className={'waiting '+(refused?'refused':'')} role="status"><CloudUpload size={18}/><span>{rows.length} 筆還沒同步{refused?`，其中 ${refused} 筆被退回，要修改`:''}</span><Button ghost onClick={()=>setOpen(true)}>查看</Button>{!offline&&refused<rows.length&&<Button secondary busy={sending} onClick={sync}>同步</Button>}</div>}
  {open&&<Modal title="還沒同步的交易" onClose={()=>setOpen(false)}><div className="form-stack"><Notice>這些交易只存在這台裝置，連上主機後會自動送出，不會重複。請先不要清除瀏覽器資料。</Notice>
   {some?<ul className="waiting-list">{rows.map(x=><li key={x.ref}><div><strong>{x.body.merchant}</strong><small className="block muted">{dateTime(x.body.occurred_at).slice(0,-3)} · {x.ledger_name}</small><small className={'block '+(x.error?'refusal':'muted')}>{x.error?'被退回：'+x.error:mayBeRecorded(x)?'送出後沒收到回覆，會再送一次確認':'等待送出'}</small></div><b>{x.body.direction==='income'?'+':''}{shown(x.body.amount,x.currency)}</b>
    <div className="row-actions"><button className="icon-button" aria-label="修改" title={mayBeRecorded(x)?'可能已經送到主機，等同步完成後再到記帳總覽修改':'修改'} disabled={mayBeRecorded(x)} onClick={()=>{setOpen(false);change(x)}}><PencilLine size={16}/></button><button className="icon-button" aria-label="刪除" title="刪除" onClick={()=>remove(x)}><Trash2 size={16}/></button></div></li>)}</ul>:<p className="muted">都送出了。</p>}</div></Modal>}</>
}

/** The app was opened, but the server cannot be reached: whoever signed in here last can still record. */
export function OfflineStart({retry}){
 const [names,setNames]=useState(undefined),[adding,setAdding]=useState(false),[reading,setReading]=useState(false),[trying,setTrying]=useState(false),[said,say]=useState(''),busy=adding||reading
 useEffect(()=>{lastKit().catch(()=>null).then(k=>{setNames(k||null);if(k&&location.hash==='#add'){history.replaceState(null,'','#ledger');setAdding(true)}})},[])
 async function again(){setTrying(true);await retry();setTrying(false)}
 // Never while the form is open: what was typed would be gone.
 useEffect(()=>{if(busy)return;const seen=()=>document.visibilityState==='visible'&&retry(),timer=setInterval(seen,15000);window.addEventListener('online',seen);document.addEventListener('visibilitychange',seen);return()=>{clearInterval(timer);window.removeEventListener('online',seen);document.removeEventListener('visibilitychange',seen)}},[busy])
 const me=names&&{id:names.user,display_name:names.name},ledgers=names?.ledgers?.length?names.ledgers:me&&[{id:me.id,name:'個人',members:[]}]
 const act=async(fn,message)=>{const r=await fn();say(typeof message==='function'?message(r):message);return r}
 return <main className="login"><div className="login-card"><div className="login-brand"><span className="brand-mark" aria-hidden="true"><WifiOff size={18}/></span><h1>連不上 Wealth OS</h1></div>
  {names===undefined?null:names?<><p>{names.name}，你還是可以記帳。會先存在這台裝置，連上主機後自動送出。</p><Button className="yuzu" onClick={()=>{say('');setAdding(true)}}><Plus size={17}/>記一筆</Button>{said&&<p className="entry-saved" role="status">{said}</p>}</>:<p>請確認手機有網路，而且和主機連得上（例如 Tailscale 已開啟）。恢復後會自動重試。</p>}
  {me&&<Waiting me={me} ledgers={ledgers} act={act} offline onOpen={setReading}/>}
  <Button secondary busy={trying} onClick={again}>重新連線</Button>{names&&<p className="muted small">看帳目、統計和其他功能要連上主機才能用。</p>}
  {adding&&<EntryForm me={me} ledgers={ledgers} act={act} offline onClose={()=>setAdding(false)}/>}</div></main>
}
