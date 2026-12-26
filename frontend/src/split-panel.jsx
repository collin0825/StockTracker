import React,{useContext,useState} from 'react'
import {ArrowRight,HandCoins,Trash2,Users} from 'lucide-react'
import {post,put,del,fmt} from './api'
import {ask,Button,DataTable,Empty,ErrorBox,Field,Modal,Notice,Panel,Rights,Space,useLoad} from './components'

const money=v=>v==null?'—':'NT$'+fmt(v)
export const shown=(v,code)=>!code||code==='TWD'?money(v):code+' '+fmt(v,2)
const today=()=>new Date(Date.now()+8*3600e3).toISOString().slice(0,10)
const WHOLE=['TWD','JPY','KRW','VND','IDR']
const METHOD={equal:'平均',percent:'比例',amount:'指定金額'}
export const memberName=(members,me,id)=>id===me.id?'你':members.find(m=>m.user_id===id)?.display_name||'已離開的成員'

// What the API needs, or null when this is an ordinary household expense. The server does the exact division.
export function splitBody(s){
 if(!s?.on)return null
 const parts=Object.entries(s.parts).filter(([,v])=>v.in).map(([user_id,v])=>({user_id,value:s.method==='equal'?null:String(v.value||0)}))
 return {paid_by:s.paid_by||null,method:s.method,parts}
}
/** Why these parts would be refused, or nothing. */
export function splitProblem(s,amount,currency){
 if(!s?.on||s.method==='equal')return ''
 const sum=Object.values(s.parts).filter(v=>v.in).reduce((t,v)=>t+(Number(v.value)||0),0),goal=s.method==='percent'?100:Number(amount)||0,text=v=>s.method==='percent'?Math.round(v*100)/100+'%':shown(v,currency)
 return Object.values(s.parts).some(v=>v.in)&&Math.abs(sum-goal)>.004?`目前合計 ${text(sum)}，要剛好 ${text(goal)}`:''
}
export function newSplit(members,me,tx){
 const here=members.filter(m=>!m.left),had=tx?.shares||[],on=!!(tx?.paid_by||had.length)
 const people=[...here,...members.filter(m=>m.left&&had.some(s=>s.user_id===m.user_id))]
 const even=had.length>1&&Math.max(...had.map(s=>s.amount))-Math.min(...had.map(s=>s.amount))<had.length
 return {on,paid_by:tx?.paid_by??me.id,method:!had.length||even?'equal':'amount',parts:Object.fromEntries(people.map(m=>{const s=had.find(x=>x.user_id===m.user_id);return [m.user_id,{in:on?!!s:true,value:s?s.amount:''}]}))}
}

/** Who paid and who bears how much. `fixedPayer`: the purchase came from somebody's personal ledger. */
export function SplitFields({value,onChange,members,me,amount,currency,fixedPayer=false}){
 const set=x=>onChange({...value,...x}),part=(id,x)=>set({parts:{...value.parts,[id]:{...value.parts[id],...x}}})
 const people=members.filter(m=>value.parts[m.user_id]),chosen=people.filter(m=>value.parts[m.user_id].in),total=Number(amount)||0
 const off=splitProblem({...value,on:true},amount,currency)
 // The same rounding as the server: whole dollars where nobody pays in cents, the rest is the payer's.
 const start=method=>{const all=method==='percent'?100:total,unit=method==='percent'?1:WHOLE.includes(currency||'TWD')&&Number.isInteger(total)?1:.01,each=chosen.length?Math.floor(all/chosen.length/unit+1e-9)*unit:0,rest=(chosen.find(m=>m.user_id===value.paid_by)||chosen[0])?.user_id
  set({method,parts:Object.fromEntries(Object.entries(value.parts).map(([id,v])=>!v.in||method==='equal'?[id,v]:[id,{...v,value:Math.round((id===rest?all-each*(chosen.length-1):each)*100)/100}]))})}
 return <fieldset className="split-box"><legend>誰付的、誰分攤</legend>
  <Field label="誰先付的">{fixedPayer?<input disabled value={memberName(members,me,value.paid_by)}/>:<select value={value.paid_by||''} onChange={e=>set({paid_by:e.target.value})}><option value="">共用的錢（沒有人欠誰）</option>{people.map(m=><option key={m.user_id} value={m.user_id}>{m.user_id===me.id?'我':m.display_name}</option>)}</select>}</Field>
  <div className="tabs" role="group" aria-label="分攤方式">{Object.entries(METHOD).map(([k,l])=><button type="button" key={k} className={value.method===k?'active':''} aria-pressed={value.method===k} onClick={()=>start(k)}>{l}</button>)}</div>
  {people.map(m=>{const v=value.parts[m.user_id];return <div key={m.user_id} className="split-row"><label className="check"><input type="checkbox" checked={v.in} onChange={e=>part(m.user_id,{in:e.target.checked})}/><span>{m.user_id===me.id?'我':m.display_name}</span></label>{!v.in?<small className="muted">不分攤</small>:value.method==='equal'?<small>{total?'約 '+shown(total/chosen.length,currency):'平均'}</small>:<span className="split-value"><input type="number" min="0" step="0.01" aria-label={m.display_name+' 分攤'} value={v.value} onChange={e=>part(m.user_id,{value:e.target.value})}/>{value.method==='percent'?'%':''}</span>}</div>})}
  {off&&<small className="split-off" role="status">{off}</small>}
  {!chosen.length&&<small className="muted">沒有人分攤：算是付款人請客。</small>}</fieldset>
}

export function SplitEditor({tx,me,act,onClose}){
 const space=useContext(Space),[value,setValue]=useState(()=>({...newSplit(space.members,me,tx),on:true})),[error,setError]=useState(''),had=!!(tx.paid_by||tx.shares?.length),fixed=tx.source==='shared'
 const save=body=>{setError('');act(()=>put(`/ledger/transactions/${tx.id}/split`,{...body,version:tx.version}),'分帳已保存').then(onClose).catch(e=>{setError(e.message);if(e.status===409)onClose()})}
 return <Modal title="分帳" onClose={onClose}><form className="form-stack" onSubmit={e=>{e.preventDefault();save(splitBody(value))}}><ErrorBox message={error}/><p><strong>{tx.merchant_raw}</strong> {shown(tx.amount,tx.currency)}</p>
  <SplitFields value={value} onChange={setValue} members={space.members} me={me} amount={tx.amount} currency={tx.currency} fixedPayer={fixed}/>
  <div className="modal-actions">{had&&!fixed&&<Button type="button" ghost onClick={()=>save({paid_by:null,method:'equal',parts:[]})}>取消分帳</Button>}<Button type="submit">保存</Button></div></form></Modal>
}

/** One line under a transaction: who paid and what it means for me. */
export function SplitNote({tx,me}){
 const {members}=useContext(Space)
 if(tx.shared)return <small className="block split-note">已分享 · 自己分攤 {shown(tx.shared.own_amount,tx.currency)}</small>
 if(!tx.paid_by&&!tx.shares?.length)return null
 const mine=tx.shares?.find(s=>s.user_id===me.id)
 return <small className="block split-note">{tx.paid_by?memberName(members,me,tx.paid_by)+' 先付':'共用的錢'}{tx.shares?.length?` · 你分攤 ${shown(mine?.amount||0,tx.currency)}`:' · 不用還'}</small>
}

/** Put one's own purchase into a household. */
export function ShareDialog({tx,spaces,me,act,onClose}){
 const open=spaces.filter(x=>!x.archived&&x.can.includes('add')),[id,setId]=useState(open[0]?.id),home=open.find(x=>x.id===id),[value,setValue]=useState(()=>home&&({...newSplit(home.members,me),on:true})),[error,setError]=useState('')
 const choose=x=>{setId(x);setValue({...newSplit(open.find(y=>y.id===x).members,me),on:true})}
 if(tx.shared)return <Modal title="已分享" onClose={onClose}><div className="form-stack"><ErrorBox message={error}/><p>這筆在「{spaces.find(x=>x.id===tx.shared.space_id)?.name||'你已離開的帳本'}」也有一份，你的支出只計入自己分攤的 {shown(tx.shared.own_amount,tx.currency)}。要改分攤方式，請到那本帳。</p><div className="modal-actions"><Button secondary onClick={()=>act(()=>del(`/ledger/transactions/${tx.id}/share`),'已取消分享').then(onClose).catch(e=>setError(e.message))}>取消分享</Button></div></div></Modal>
 if(!home)return <Modal title="分享到共用帳本" onClose={onClose}><Empty title="沒有可以記帳的共用帳本"/></Modal>
 return <Modal title="分享到共用帳本" onClose={onClose}><form className="form-stack" onSubmit={e=>{e.preventDefault();setError('');const {method,parts}=splitBody(value);act(()=>post(`/ledger/transactions/${tx.id}/share`,{space_id:home.id,method,parts}),`已分享到「${home.name}」`).then(onClose).catch(x=>setError(x.message))}}><ErrorBox message={error}/>
  <p><strong>{tx.merchant_raw}</strong> {shown(tx.amount,tx.currency)}</p>{open.length>1&&<Field label="哪本帳"><select value={id} onChange={e=>choose(e.target.value)}>{open.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></Field>}
  <Notice>「{home.name}」的成員會看到商家、金額與時間；看不到你的帳戶與備註。你自己的支出統計只會計入你分攤的部分。</Notice>
  <SplitFields value={value} onChange={setValue} members={home.members} me={me} amount={tx.amount} currency={tx.currency} fixedPayer/>
  <div className="modal-actions"><Button type="submit"><Users size={15}/>分享</Button></div></form></Modal>
}

/** Who owes whom in this household, and what was paid back. */
export function Balances({month,refresh,act,me}){
 const can=useContext(Rights),{data,error}=useLoad('/ledger/balances?month='+month,refresh),{data:paid}=useLoad('/ledger/settlements',refresh),[form,setForm]=useState(null)
 const members=(data?.members||[]).map(m=>({...m,display_name:m.name})),name=id=>memberName(members,me,id),open=members.filter(m=>Math.abs(m.balance)>=.5),used=members.some(m=>m.month)
 const mine=x=>can('own')||x.from_user===me.id||x.to_user===me.id
 return <Panel title="分帳" description="所有人先付的減掉該分攤的，再算上已經還的。" action={can('add')&&members.length>1&&<Button secondary onClick={()=>setForm({from_user:me.id,to_user:members.find(m=>m.user_id!==me.id)?.user_id,amount:''})}><HandCoins size={14}/>記錄還款</Button>}><div className="padded"><ErrorBox message={error}/>
  {!data?null:open.length?<ul className="owe-list">{open.map(m=><li key={m.user_id}><span>{name(m.user_id)}{m.left?'（已離開）':''}</span><strong className={m.balance>0?'gets':'owes'}>{m.balance>0?'可以收回 ':'還要付 '}{money(Math.abs(m.balance))}</strong></li>)}</ul>:<p className="muted">大家都結清了。記帳時選「誰先付的」，或在交易上按「分帳」，就會算出誰該還誰。</p>}
  {!!data?.suggestions?.length&&<div className="suggestions"><strong className="small">建議這樣還</strong>{data.suggestions.map((x,i)=><div key={i} className="split-row"><span className="split-value">{name(x.from_user)}<ArrowRight size={13} aria-label="還給"/>{name(x.to_user)}<b>{money(x.amount)}</b></span>{can('add')&&mine(x)&&<Button ghost onClick={()=>setForm({...x})}>已經還了</Button>}</div>)}</div>}
  {!!data?.waiting&&<small className="block muted">另有 {data.waiting} 筆外幣等待匯率，未計入。</small>}{!!data?.unseen&&<small className="block muted">其中 {data.unseen} 筆來自沒有對你公開的帳戶。</small>}
  {used&&<details><summary>{Number(month.slice(5))} 月各自分攤的支出</summary><DataTable rows={members.filter(m=>m.month)} columns={[{label:'成員',render:m=>name(m.user_id)},{label:'分攤',render:m=>money(m.month)}]}/></details>}
  {!!paid?.length&&<details><summary>還款紀錄（{paid.length}）</summary><DataTable rows={paid} columns={[{label:'日期',key:'settled_on'},{label:'誰還給誰',render:x=>name(x.from_user)+' → '+name(x.to_user)},{label:'金額',render:x=>money(x.amount)},{label:'備註',render:x=>x.note||'—'},{label:'',render:x=>x.editable&&<button className="icon-button" aria-label="刪除還款" onClick={async()=>await ask('刪除這筆還款？餘額會跟著改變。',{yes:'刪除',danger:true})&&act(()=>del('/ledger/settlements/'+x.id),'已刪除').catch(()=>{})}><Trash2 size={14}/></button>}]}/></details>}</div>
  {form&&<Repay initial={form} members={members} me={me} act={act} any={can('own')} onClose={()=>setForm(null)}/>}</Panel>
}

function Repay({initial,members,me,act,any,onClose}){
 const [form,setForm]=useState({settled_on:today(),note:'',...initial}),[error,setError]=useState(''),set=(k,v)=>setForm(f=>({...f,[k]:v}))
 const pick=k=><select value={form[k]} onChange={e=>set(k,e.target.value)}>{members.map(m=><option key={m.user_id} value={m.user_id}>{m.user_id===me.id?'我':m.name}{m.left?'（已離開）':''}</option>)}</select>
 return <Modal title="記錄還款" onClose={onClose}><form className="form-stack" onSubmit={e=>{e.preventDefault();setError('');act(()=>post('/ledger/settlements',{from_user:form.from_user,to_user:form.to_user,amount:String(form.amount),settled_on:form.settled_on,note:form.note}),'已記錄還款').then(onClose).catch(x=>setError(x.message))}}><ErrorBox message={error}/>
  <div className="form-grid"><Field label="誰還的">{pick('from_user')}</Field><Field label="還給誰">{pick('to_user')}</Field></div><div className="form-grid"><Field label="金額（新台幣）"><input required type="number" min="0.01" step="0.01" value={form.amount} onChange={e=>set('amount',e.target.value)}/></Field><Field label="日期"><input type="date" max={today()} value={form.settled_on} onChange={e=>set('settled_on',e.target.value)}/></Field></div>
  <Field label="備註"><input value={form.note} maxLength={200} onChange={e=>set('note',e.target.value)}/></Field><Notice>這裡只做紀錄，不會真的轉帳；還款不算支出。{any?'':'你只能記錄和自己有關的還款。'}</Notice><div className="modal-actions"><Button type="submit">保存</Button></div></form></Modal>
}
