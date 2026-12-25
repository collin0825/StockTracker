// Bills and other things to remember: always one's own, on every screen and in every ledger.
// The same reminders can be made and answered by message to the bot (backend app/modules/reminders).
import React,{useState} from 'react'
import {BellRing,Check as CheckIcon,Pause,PencilLine,Play,Plus,Trash2} from 'lucide-react'
import {del,fmt,post,put} from './api'
import {ask,Heading,Badge,Button,Can,Check,Empty,ErrorBox,Field,Modal,Notice,Panel,useLoad} from './components'
import {CURRENCIES} from './quick-entry'

const REPEATS={none:'不重複',weekly:'每週',monthly:'每月',bimonthly:'每兩個月',yearly:'每年'},DAYS=[0,1,2,3,5,7,14],FROM={text:'傳訊息設定',photo:'傳照片設定'}
const plain=d=>new Date(d+'T00:00:00'),short=d=>{const x=plain(d);return `${x.getMonth()+1}/${x.getDate()}`},weekday=d=>'週'+'日一二三四五六'[plain(d).getDay()]
const today=()=>new Date(Date.now()+8*3600e3).toISOString().slice(0,10)
const lastOfMonth=d=>{const x=plain(d);x.setDate(x.getDate()+1);return x.getDate()===1}
const amountText=(v,code)=>v==null?'':(!code||code==='TWD'?'NT$':code+' ')+fmt(v,v%1?2:0)
const left=n=>n<0?`已過期 ${-n} 天`:n===0?'今天到期':n===1?'明天到期':`還有 ${n} 天`
const before=n=>n?`${n} 天前`:'當天'
const upcoming=t=>new Date(t).toLocaleString('zh-TW',{timeZone:'Asia/Taipei',month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false})
const doneWord=x=>x.is_payment?'已繳':'完成'
// Reminders belong to the person, whatever ledger this tab is looking at.
const accountsOf=me=>'/ledger/accounts?space='+encodeURIComponent(me.id)

function ReminderForm({initial,accounts,act,onClose}){
 const [form,setForm]=useState(()=>initial?{...initial,amount:initial.amount??''}:{name:'',account_id:null,amount:'',currency:'TWD',due_on:today(),repeat:'none',remind_at:'09:00',days_before:[3,0],anchor_day:null}),[chosen,choose]=useState(!!initial),[error,setError]=useState(''),[busy,setBusy]=useState(false)
 const set=changes=>{setError('');setForm(f=>({...f,...changes}))},cards=accounts.filter(a=>a.kind==='credit_card'&&!a.shared_by&&(!a.archived||a.id===form.account_id)),card=cards.find(a=>a.id===form.account_id)
 const months=form.repeat==='monthly'||form.repeat==='bimonthly',byMonth=months||form.repeat==='yearly',days=[...new Set([...DAYS,...form.days_before])].sort((a,b)=>a-b)
 async function save(e){
  e.preventDefault()
  if(!form.days_before.length){setError('請至少選一天');return}
  const body={name:form.name,account_id:form.account_id||null,amount:form.amount===''?null:String(form.amount),currency:form.currency,due_on:form.due_on,anchor_day:byMonth&&form.anchor_day||null,repeat:form.repeat,remind_at:form.remind_at,days_before:form.days_before}
  setBusy(true);try{await act(()=>initial?put('/reminders/'+initial.id,body):post('/reminders',body),initial?'提醒已更新':'提醒已建立');onClose()}catch(x){setError(x.message)}finally{setBusy(false)}
 }
 return <Modal title={initial?'修改提醒':'新增提醒'} onClose={onClose}><form className="form-stack" onSubmit={save}><ErrorBox message={error}/>
  <Field label="名稱"><input required maxLength={100} value={form.name} placeholder="例如：房租、電話費、國泰卡費" onChange={e=>set({name:e.target.value})}/></Field>
  {!!cards.length&&<Field label="哪張信用卡（可不選）" hint={initial?.follows_card?'這是帳戶設定裡「提醒我繳款」建立的提醒，不能改成別張卡':card?'記了一筆轉到這張卡、金額足夠的轉帳，就會自動視為已繳':''}><select disabled={!!initial?.follows_card} value={form.account_id||''} onChange={e=>{const a=cards.find(x=>x.id===e.target.value);set({account_id:a?.id||null,...a?{currency:a.currency,...form.name?{}:{name:a.name+(a.name.endsWith('卡')?'費':' 卡費')}}:{}})}}><option value="">不是信用卡</option>{cards.map(a=><option key={a.id} value={a.id}>{a.name}</option>)}</select></Field>}
  <div className="form-grid"><Field label="金額（可不填）"><input type="number" inputMode="decimal" step="0.01" min="0" value={form.amount} onChange={e=>set({amount:e.target.value})}/></Field><Field label="幣別"><select value={form.currency} onChange={e=>set({currency:e.target.value})}>{CURRENCIES.map(c=><option key={c} value={c}>{c}</option>)}</select></Field></div>
  <div className="form-grid"><Field label={form.repeat==='none'?'到期日':'下一次到期日'} hint={form.repeat==='bimonthly'&&form.due_on?`之後都在${plain(form.due_on).getMonth()%2?'雙':'單'}月到期`:''}><input required type="date" value={form.due_on} onChange={e=>set({due_on:e.target.value,anchor_day:null})}/></Field><Field label="重複"><select disabled={!!initial?.follows_card} value={form.repeat} onChange={e=>set({repeat:e.target.value,anchor_day:null,...chosen?{}:{days_before:e.target.value==='weekly'?[0]:[3,0]}})}>{Object.entries(REPEATS).map(([k,l])=><option key={k} value={k}>{l}</option>)}</select></Field></div>
  {months&&form.due_on&&lastOfMonth(form.due_on)&&plain(form.due_on).getDate()<31&&<Check checked={form.anchor_day===31} onChange={e=>set({anchor_day:e.target.checked?31:null})}>{form.repeat==='monthly'?'每個月都是最後一天':'每次都是當月的最後一天'}</Check>}
  <div className="field"><span>哪幾天提醒（可多選）</span><div className="day-choice" role="group" aria-label="哪幾天提醒">{days.map(n=>{const on=form.days_before.includes(n);return <button type="button" key={n} aria-pressed={on} className={on?'active':''} onClick={()=>{choose(true);set({days_before:on?form.days_before.filter(x=>x!==n):[...form.days_before,n]})}}>{before(n)}</button>})}</div></div>
  <Field label="幾點提醒"><input required type="time" value={form.remind_at} onChange={e=>set({remind_at:e.target.value})}/></Field>
  <div className="modal-actions"><Button type="submit" busy={busy}>保存</Button></div></form></Modal>
}

// A bill that is paid may be recorded at once, as a transfer to the card.
function PaidDialog({item,payers,act,onClose}){
 const [from,setFrom]=useState(''),[amount,setAmount]=useState(item.amount??''),[error,setError]=useState(''),[busy,setBusy]=useState(false)
 async function save(e){
  e.preventDefault();if(from&&!Number(amount)){setError('請填繳了多少，才能記一筆轉帳');return}
  setBusy(true);try{await act(()=>post(`/reminders/${item.id}/paid`,{due_on:item.due_on,account_id:from||null,amount:Number(amount)?String(amount):null}),from?'已標記為已繳，並記了一筆轉帳':'已標記為已繳');onClose()}catch(x){setError(x.message)}finally{setBusy(false)}
 }
 return <Modal title={`${item.name} 已繳`} onClose={onClose}><form className="form-stack" onSubmit={save}><ErrorBox message={error}/>
  <Field label="從哪個帳戶繳" hint="選了就會記一筆轉到這張卡的轉帳。已經記過，或之後會匯入帳單，就不用選。"><select value={from} onChange={e=>{setError('');setFrom(e.target.value)}}><option value="">不記帳，只標記已繳</option>{payers.map(a=><option key={a.id} value={a.id}>{a.name}</option>)}</select></Field>
  <Field label={`金額（${item.currency}）`}><input type="number" inputMode="decimal" step="0.01" min="0.01" value={amount} onChange={e=>{setError('');setAmount(e.target.value)}}/></Field>
  <div className="modal-actions"><Button type="submit" busy={busy}>標記已繳</Button></div></form></Modal>
}

function Items({rows,children}){
 return <ul className="due-list">{rows.map(x=><li key={x.id} className={x.state}><div className="due-day"><b>{short(x.due_on)}</b><small>{weekday(x.due_on)}</small></div>
  <div className="due-what"><strong>{x.name}</strong>{x.amount!=null&&<b className="nowrap">{amountText(x.amount,x.currency)}</b>}{x.status==='active'&&(x.days_left<=7?<Badge status={x.days_left<0?'error':''}>{left(x.days_left)}</Badge>:<small className="muted">{left(x.days_left)}</small>)}</div>
  {children(x)}</li>)}</ul>
}

/** Marks a period as paid; asks from which account only when that can be recorded. */
function usePaid(props,accounts){
 const [paying,pay]=useState(null),payers=x=>x.account_id?accounts.filter(a=>['bank','cash'].includes(a.kind)&&!a.shared_by&&!a.archived&&a.currency===x.currency):[]
 const paid=x=>payers(x).length?pay(x):props.act(()=>post(`/reminders/${x.id}/paid`,{due_on:x.due_on}),x.is_payment?'已標記為已繳':'已標記為完成').catch(()=>{})
 return [paid,paying&&<PaidDialog item={paying} payers={payers(paying)} act={props.act} onClose={()=>pay(null)}/>]
}

/** For the overview: what is due within a week or already late. Nothing to say, nothing shown. */
export function DueSoon(props){
 const {data}=useLoad('/reminders',props.refresh),rows=(data?.items||[]).filter(x=>['overdue','soon'].includes(x.state)),{data:accounts}=useLoad(rows.length?accountsOf(props.me):null,props.refresh),[paid,dialog]=usePaid(props,accounts||[])
 return rows.length?<Panel title="7 天內到期" description={rows.some(x=>x.state==='overdue')?'包含已經過期的':''} action={<button className="text-button" onClick={()=>props.go('reminders')}>全部提醒</button>}><Items rows={rows}>{x=><div className="row-actions"><Button needs="ledger:write" secondary disabled={props.busy||!accounts} onClick={()=>paid(x)}><CheckIcon size={15}/>{doneWord(x)}</Button></div>}</Items>{dialog}</Panel>:null
}

export function Reminders(props){
 const {data,error}=useLoad('/reminders',props.refresh),{data:accounts}=useLoad(accountsOf(props.me),props.refresh),[editing,edit]=useState(null),[paid,dialog]=usePaid(props,accounts||[])
 const items=data?.items||[],group=(...states)=>items.filter(x=>states.includes(x.state)),run=(fn,message)=>props.act(fn,message).catch(()=>{})
 const past=x=>x.last&&<small className="block muted">上一期 {short(x.last.due_on)} {x.last.result==='paid'?(x.is_payment?'已繳':'已完成')+(x.last.amount!=null?' '+amountText(x.last.amount,x.currency):'')+(x.last.recorded?'，已記帳':''):'沒有標記'}<Can needs="ledger:write"> · {x.last.result==='paid'?<button type="button" onClick={async()=>await ask(`把 ${short(x.last.due_on)} 這一期改回還沒${x.is_payment?'繳':'完成'}？${x.last.recorded?'當時由提醒記的那筆轉帳也會刪除。':''}`,{yes:'改回',danger:!!x.last.recorded})&&run(()=>post(`/reminders/${x.id}/undo`,{due_on:x.last.due_on}),'已改回還沒完成')}>復原</button>:<button type="button" onClick={()=>run(()=>post(`/reminders/${x.id}/paid`,{due_on:x.last.due_on}),'已補標記')}>補標記{doneWord(x)}</button>}</Can></small>
 const list=rows=><Items rows={rows}>{x=><><div className="due-more"><small className="block muted">{x.rhythm||REPEATS[x.repeat]}{x.account_name&&x.account_name!==x.name?` · ${x.account_name}`:''}{x.minimum?` · 最低應繳 ${amountText(Number(x.minimum),x.currency)}`:''}{FROM[x.source]?` · ${FROM[x.source]}`:''}</small>
   {x.status==='active'&&<small className="block muted">{x.reminders.length?'下次提醒 '+upcoming(x.reminders[0]):x.days_left>=0?'到期隔天還沒標記，會再問一次':'這一期不會再提醒'}（{x.days_before.map(before).join('、')} {x.remind_at}）</small>}{past(x)}</div>
  <Can needs="ledger:write"><div className="row-actions">{x.status!=='done'&&<Button secondary disabled={props.busy||!accounts} onClick={()=>paid(x)}><CheckIcon size={15}/>{doneWord(x)}</Button>}
   <button className="icon-button" aria-label={'修改 '+x.name} title="修改" onClick={()=>edit(x)}><PencilLine size={17}/></button>
   {x.status==='active'&&<button className="icon-button" aria-label={'暫停 '+x.name} title="暫停" onClick={()=>run(()=>post(`/reminders/${x.id}/status`,{status:'paused'}),'已暫停，不會再提醒')}><Pause size={17}/></button>}
   {x.status==='paused'&&<button className="icon-button" aria-label={'繼續 '+x.name} title="繼續" onClick={()=>run(()=>post(`/reminders/${x.id}/status`,{status:'active'}),'已繼續提醒')}><Play size={17}/></button>}
   <button className="icon-button" aria-label={'刪除 '+x.name} title="刪除" onClick={async()=>await ask(`刪除提醒「${x.name}」？已經記的帳不會刪除。`,{yes:'刪除',danger:true})&&run(()=>del('/reminders/'+x.id),'提醒已刪除')}><Trash2 size={17}/></button></div></Can></>}</Items>
 const near=group('overdue','soon'),later=group('later'),paused=group('paused'),done=group('done')
 return <><Heading note="只有你自己看得到，和你在看哪本帳無關。"><Button needs="ledger:write" onClick={()=>edit({})}><Plus size={15}/>新增提醒</Button></Heading><ErrorBox message={error}/>
  {data?.telegram==='none'&&<Notice>你還沒有連接 Telegram，到期時手機不會收到通知，只會顯示在這裡和總覽。<a href="#settings/telegram">連接 Telegram</a></Notice>}
  {data?.telegram==='off'&&<Notice>你關閉了 Telegram 的提醒通知，到期時手機不會收到。<a href="#settings/telegram">到「我的 Telegram」打開</a></Notice>}
  {data&&!items.length&&<Panel><Empty title="還沒有提醒" text="按「新增提醒」，或在信用卡帳戶打開「提醒我繳款」。"/></Panel>}
  {!!near.length&&<Panel title="已過期與 7 天內">{list(near)}</Panel>}
  {!!later.length&&<Panel title="之後">{list(later)}</Panel>}
  {!!paused.length&&<Panel title="已暫停">{list(paused)}</Panel>}
  {!!done.length&&<details className="advanced"><summary>已結束（{done.length}）</summary><Panel>{list(done)}</Panel></details>}
  {data?.telegram==='ready'&&<Panel title="用 Telegram 設定更快"><ul className="chat-examples padded"><li><code>提醒我每月 5 號繳房租 15000</code></li><li><code>下週五早上九點提醒我繳電話費</code></li><li><BellRing size={14}/> 傳帳單照片並寫「帳單提醒」，會先給你確認</li><li><code>/reminders</code>看全部提醒</li></ul></Panel>}
  {editing&&accounts&&<ReminderForm initial={editing.id?editing:null} accounts={accounts} act={props.act} onClose={()=>edit(null)}/>}{dialog}</>
}
