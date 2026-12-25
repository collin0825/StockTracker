// A card statement as PDF or photo: read, shown line by line, corrected, and imported only when the person says so.
import React,{useEffect,useRef,useState} from 'react'
import {Camera,FileUp,LoaderCircle,Pencil,Plus,Upload} from 'lucide-react'
import {api,post,put} from './api'
import {Badge,Button,Check,ErrorBox,Field,Panel} from './components'
import {smaller} from './receipt'
import {shown} from './split-panel'

const WAIT=1200,PATIENCE=600e3,MAX_PHOTOS=8
export const STATUS={matched:'已對到',created:'新增',payment:'繳款',already_imported:'已匯入過'}
export const isCsv=file=>/\.csv$/i.test(file.name)||/csv|excel/.test(file.type)
const isPdf=file=>file.type==='application/pdf'||/\.pdf$/i.test(file.name)
const FACTS=['issuer','last4','closing','due','total','minimum','new','previous','paid']
let made=0
const lineOf=x=>({key:++made,on:true,date:x.date,description:x.description,amount:x.amount.replace(/\.00$/,'')})
const complete=x=>!!x.date&&!!x.description.trim()&&/^-?\d+(\.\d{1,2})?$/.test(x.amount)&&Number(x.amount)!==0
export const signed=(value,currency)=>Number(value)<0?'−'+shown(-value,currency):shown(value,currency)

/** Several photos are the pages of one statement: the first page that says something counts. */
function joined(a,b){
 if(!a)return b
 const facts=Object.fromEntries(FACTS.map(k=>[k,a.facts[k]?.length?a.facts[k]:b.facts[k]]))
 return {...a,account:a.account||b.account,facts,rows:[...a.rows,...b.rows],unclear:[...a.unclear,...b.unclear],missed:[...a.missed,...b.missed],pictured:a.pictured||b.pictured}
}

/** Choosing files and what became of them. `found` is what to look at; `locked` waits for the password of a PDF. */
export function useStatement(){
 const [state,setState]=useState({}),turn=useRef(0),password=useRef('')
 useEffect(()=>()=>{turn.current++;password.current=''},[])
 const stop=()=>{turn.current++;password.current='';setState({})}
 async function follow(ticket,mine,about){
  const since=Date.now();let missed=0,r=ticket
  while(r.state==='reading'){
   if(turn.current!==mine)return null
   setState(s=>({...s,busy:about+(r.parts?`由家裡的模型讀取，第 ${r.part}／${r.parts} 部分…`:'讀取帳單…')}))
   if(Date.now()-since>PATIENCE)throw new Error('讀取太久了，請再試一次。')
   await new Promise(done=>setTimeout(done,WAIT))
   if(turn.current!==mine)return null
   try{r={...await api('/ledger/statements/'+ticket.id)};missed=0}catch(e){if(e.code!=='offline'||++missed>8)throw e}
  }
  return {...r,id:ticket.id}
 }
 const reading=(r,name)=>{const s=r.statement;return {name,account:r.account_id||'',facts:Object.fromEntries(FACTS.map(k=>[k,s[k]])),rows:s.rows.map(lineOf),unclear:s.unclear,missed:s.missed?[s.missed]:[],pictured:s.from==='model'}}
 async function run(work){
  const mine=++turn.current;setState(s=>({found:s.found,busy:'準備檔案…'}))
  try{await work(mine)}catch(e){if(turn.current===mine)setState(s=>({found:s.found,error:e.message}))}
 }
 const read=(files,now)=>run(async mine=>{
  const [first]=files;let found=now&&state.found?{...state.found,...now}:null   // another page, next to what was corrected already
  if(files.length>1&&files.some(isPdf))throw new Error('PDF 請一次選一個檔案。')
  if(files.length>MAX_PHOTOS)throw new Error(`一次最多 ${MAX_PHOTOS} 張照片。`)
  for(const [n,file] of files.entries()){
   const pdf=isPdf(file),body=pdf?file:await smaller(file),about=files.length>1?`第 ${n+1} 張：`:''
   const r=await follow(await api('/ledger/statements',{method:'POST',body,headers:{'Content-Type':pdf?'application/pdf':'image/jpeg'}}),mine,about)
   if(!r)return
   if(r.state==='locked')return setState({locked:{id:r.id,name:file.name}})
   found=joined(pdf?null:found,reading(r,first.name))
  }
  if(turn.current===mine)setState({found})
 })
 const unlock=(word,keep)=>run(async mine=>{
  const {id,name}=state.locked;setState({busy:'打開帳單…'})
  const r=await follow(await post(`/ledger/statements/${id}/password`,{password:word}),mine,'')
  if(!r)return
  if(r.state==='locked')return setState({locked:{id:r.id,name,wrong:true}})
  password.current=keep?word:'';setState({found:reading(r,name)})
 })
 return {...state,read,unlock,stop,password}
}

export function FilePicker({onFiles,phone}){
 const files=useRef(null),camera=useRef(null),chosen=e=>{const list=[...e.target.files];e.target.value='';if(list.length)onFiles(list)}
 return <><div className="entry-photo"><button type="button" onClick={()=>files.current.click()}><FileUp size={17}/>選擇檔案</button>{phone&&<button type="button" onClick={()=>camera.current.click()}><Camera size={17}/>拍帳單</button>}</div>
  <input ref={files} type="file" hidden multiple aria-label="帳單檔案" accept=".pdf,application/pdf,.csv,text/csv,image/*" onChange={chosen}/><input ref={camera} type="file" hidden aria-label="拍帳單" accept="image/*" capture="environment" onChange={chosen}/></>
}

export function Reading({text,onStop}){return <div className="entry-photo reading" role="status"><LoaderCircle size={17} className="spin"/><span>{text}</span><Button type="button" ghost onClick={onStop}>取消</Button></div>}

export function Unlock({locked,onUnlock,onStop}){
 const [word,setWord]=useState(''),[keep,setKeep]=useState(true)
 return <form className="form-stack" onSubmit={e=>{e.preventDefault();onUnlock(word,keep);setWord('')}}>
  <p className="entry-doubt" role="alert">{locked.wrong?'密碼不對，請再試一次。':`「${locked.name}」有密碼。`}</p>
  <Field label="帳單密碼" hint="多半是身分證字號（英文大寫）或生日，依銀行的說明。只用來打開檔案，不會出現在紀錄裡。"><input type="password" name="statement-password" autoComplete="off" autoFocus required maxLength={100} value={word} onChange={e=>setWord(e.target.value)}/></Field>
  <Check checked={keep} onChange={e=>setKeep(e.target.checked)}>匯入時記住這張卡的密碼（加密保存），下次自動打開</Check>
  <div className="row-actions"><Button type="submit" disabled={!word}>打開</Button><Button type="button" secondary onClick={onStop}>取消</Button></div></form>
}

function Line({x,result,currency,onChange}){
 const [open,setOpen]=useState(!complete(x)),set=(k,v)=>onChange({...x,[k]:v})
 return <li className={x.on?'':'off'}><div className="statement-line">
  <label><input type="checkbox" checked={x.on} aria-label={`匯入 ${x.description||'這一行'}`} onChange={e=>set('on',e.target.checked)}/></label>
  <div><strong>{x.description||'（沒有說明）'}</strong><small>{x.date?x.date.slice(5).replace('-','/'):'沒有日期'}{result&&x.on&&<> · {STATUS[result.status]}{result.known_as&&result.known_as!==x.description?`「${result.known_as}」`:''}</>}{x.on&&!complete(x)&&<> · 請補齊</>}</small></div>
  <b>{complete(x)?signed(x.amount,currency):x.amount||'—'}</b>
  <button type="button" className="icon-button" aria-label={`修改 ${x.description||'這一行'}`} aria-expanded={open} onClick={()=>setOpen(!open)}><Pencil size={15}/></button></div>
  {open&&<div className="statement-edit"><Field label="日期"><input type="date" value={x.date||''} onChange={e=>set('date',e.target.value)}/></Field><Field label="金額" hint="退款和繳款前面加 -"><input inputMode="text" value={x.amount} onChange={e=>set('amount',e.target.value.replace(/[,\s]/g,'').replace('−','-'))}/></Field><Field label="說明"><input maxLength={200} value={x.description} onChange={e=>set('description',e.target.value)}/></Field></div>}
 </li>
}

const FIGURES=[['closing','結帳日'],['due','繳款截止日'],['total','本期應繳'],['minimum','最低應繳'],['new','本期新增']]
/** Everything that was read, with what an import would do. Nothing is written before 確認匯入. */
export function StatementReview({found,cards,password,act,onMore,onDone,onStop}){
 const [rows,setRows]=useState(found.rows),[account,setAccount]=useState(found.account),[remind,setRemind]=useState(true),[plan,setPlan]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),more=useRef(null)
 useEffect(()=>{setRows(found.rows);setAccount(a=>a||found.account)},[found])
 const taken=rows.filter(x=>x.on),ready=taken.length>0&&taken.every(complete),currency=cards.find(c=>c.id===account)?.currency
 const body={account_id:account,filename:found.name,rows:taken.map(({date,description,amount})=>({date,description:description.trim(),amount})),statement:found.facts,remind},key=JSON.stringify([account,body.rows])
 useEffect(()=>{
  if(!account||!ready){setPlan(null);return}
  let current=true;const later=setTimeout(()=>post('/ledger/imports',{...body,preview:true}).then(r=>{if(current){setPlan(r);setError('')}},e=>{if(current){setPlan(null);setError(e.message)}}),plan?500:0)
  return()=>{current=false;clearTimeout(later)}
 },[key])
 const results=new Map(plan?taken.map((x,i)=>[x.key,plan.results[i]]):[]),counts=plan?.import,check=plan?.check
 async function confirm(){
  setBusy(true);setError('')
  try{
   const r=await act(()=>post('/ledger/imports',body),'帳單已匯入並完成對帳')
   // The statement is in; a password that could not be kept only has to be typed again next time.
   if(password.current)await put(`/ledger/accounts/${account}/statement-password`,{password:password.current}).catch(()=>{})
   password.current='';onDone(r)
  }catch(e){setError(e.message);setBusy(false)}
 }
 return <Panel title={`請確認：${found.facts.issuer||'帳單'}`} description={`共 ${rows.length} 筆。按「確認匯入」之前，什麼都不會記到帳上。`} action={<Button ghost onClick={onStop}>取消</Button>}>
  <div className="form-stack">
   <ErrorBox message={error}/>
   <dl className="statement-facts">{FIGURES.filter(([k])=>found.facts[k]!=null).map(([k,label])=><div key={k}><dt>{label}</dt><dd>{k==='closing'||k==='due'?found.facts[k].replaceAll('-','/'):shown(found.facts[k],currency)}</dd></div>)}</dl>
   <Field label="這是哪一張卡"><select value={account} onChange={e=>setAccount(e.target.value)}><option value="">選擇信用卡</option>{cards.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>
   {!cards.length&&<p className="entry-doubt">還沒有信用卡帳戶。請先到「記帳設定 → 帳戶」新增，再匯入帳單。</p>}
   {check&&(check.state==='ok'?<p className="statement-ok" role="status">✓ {check.text}</p>:<p className="entry-doubt" role="status">{check.text}</p>)}
   {found.missed.map((x,i)=><div className="entry-doubt" key={i}>{x}</div>)}
   {found.unclear.length>0&&<div className="entry-doubt">有 {found.unclear.length} 行沒有讀清楚，請對照帳單，用下面的「加一行」補上：<ul>{found.unclear.map((x,i)=><li key={i}>{x}</li>)}</ul></div>}
   {found.pictured&&<p className="muted small">這是從圖片讀的，請核對每一行的日期和金額。</p>}
   <ul className="statement-lines" aria-label="帳單明細">{rows.map(x=><Line key={x.key} x={x} result={results.get(x.key)} currency={currency} onChange={y=>setRows(all=>all.map(z=>z.key===y.key?y:z))}/>)}</ul>
   <div className="row-actions"><Button type="button" ghost onClick={()=>setRows(all=>[...all,{key:++made,on:true,date:'',description:'',amount:''}])}><Plus size={15}/>加一行</Button>{found.pictured&&<><Button type="button" ghost onClick={()=>more.current.click()}><Camera size={15}/>加下一頁照片</Button><input ref={more} type="file" hidden multiple accept="image/*" aria-label="下一頁照片" onChange={e=>{const list=[...e.target.files];e.target.value='';if(list.length)onMore(list,{rows,account})}}/></>}</div>
   {plan?.reminder&&(plan.reminder.what?<Check checked={remind} onChange={e=>setRemind(e.target.checked)}>{plan.reminder.text}</Check>:<small className="muted">{plan.reminder.text}</small>)}
   {counts&&<p className="muted small">確認後：新增 {counts.created} 筆、對到原有記錄 {counts.matched} 筆{counts.skipped?`、略過之前匯入過的 ${counts.skipped} 筆`:''}。</p>}
   <div className="row-actions"><Button type="button" busy={busy} disabled={!plan||!ready||!account} onClick={confirm}><Upload size={15}/>確認匯入 {taken.length} 筆</Button></div>
  </div></Panel>
}

/** Something to pay without a list of purchases: electricity, water, telephone. */
export function OtherBill({found,personal,act,onStop}){
 const {issuer,due,total}=found.facts,[done,setDone]=useState(false),[error,setError]=useState('')
 const remind=()=>act(()=>post('/reminders',{name:((issuer||'帳單').slice(0,90)+(/單|費/.test(issuer||'')?'':' 帳單')).trim(),due_on:due,amount:total}),'提醒已建立').then(()=>setDone(true),e=>setError(e.message))
 return <Panel title={issuer||'帳單'} description="這份帳單沒有消費明細，不需要匯入。" action={<Button ghost onClick={onStop}>關閉</Button>}><div className="form-stack"><ErrorBox message={error}/>
  <dl className="statement-facts">{due&&<div><dt>繳款截止日</dt><dd>{due.replaceAll('-','/')}</dd></div>}{total!=null&&<div><dt>應繳金額</dt><dd>{shown(total)}</dd></div>}</dl>
  {personal&&due&&(done?<p className="statement-ok" role="status">✓ 已設定提醒，可以在「提醒」修改。</p>:<div className="row-actions"><Button type="button" onClick={remind}>設定繳款提醒</Button></div>)}</div></Panel>
}
