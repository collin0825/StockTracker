// What a flow is called and when it runs. Times are clock times here; the program keeps minutes after the start.
import React,{useState} from 'react'
import {Plus,Trash2} from 'lucide-react'
import {del,post,put} from './api'
import {Button,Check,ErrorBox,Field,Modal,ask} from './components'
import {WEEK,between,days,later} from './ai-parts'

const NEW={time:'08:00',weekdays:[0,1,2,3,4],trading_days_only:true,non_trading_days_only:false,enabled:true,timezone:'Asia/Taipei',after_us_close:false,offset:15}
const FIXED=[['collection_minutes','資料截止','到這時還沒下載完的資料就不等了'],['delivery_minutes','寄出','到這時不管 AI 完成沒有都會寄'],['deadline_minutes','最後期限','這時還沒做完的步驟會停掉']]
const dayMode=t=>t.non_trading_days_only?'non_trading':t.trading_days_only?'trading':'all'
/** What is wrong with the minutes, in clock times, or nothing. */
export const order=m=>m.collection_minutes<m.delivery_minutes&&m.delivery_minutes<m.deadline_minutes?'':'時間順序要是：開始 → 資料截止 → 寄出 → 最後期限'
const tooLong=m=>FIXED.some(([k])=>m[k]>180)?'每個時間都要在開始後 3 小時內':''

function Start({t,set,remove,n}){
 return <fieldset className="start-time"><legend>開始時間{n>1?` ${t.n}`:''}</legend>
  <Field label="方式"><select value={t.after_us_close?'us':'fixed'} onChange={e=>set({after_us_close:e.target.value==='us'})}><option value="fixed">固定時間</option><option value="us">美股收盤後（自動換算夏令、冬令時間）</option></select></Field>
  {t.after_us_close?<Field label="收盤後幾分鐘" hint={`目前是 ${t.shown||'依當天換算'} 開始`}><input type="number" min="5" max="120" required value={t.offset} onChange={e=>set({offset:Number(e.target.value)})}/></Field>:<Field label="幾點開始"><input type="time" required value={t.time} onChange={e=>set({time:e.target.value})}/></Field>}
  <div className="weekdays" role="group" aria-label="星期">{WEEK.map((x,i)=><Check key={i} checked={t.weekdays.includes(i)} onChange={e=>set({weekdays:e.target.checked?[...t.weekdays,i].sort():t.weekdays.filter(d=>d!==i)})}>{x}</Check>)}</div>
  <Field label="日期"><select value={dayMode(t)} onChange={e=>set({trading_days_only:e.target.value==='trading',non_trading_days_only:e.target.value==='non_trading'})}><option value="all">每天</option><option value="trading">只在交易日</option><option value="non_trading">只在休市日</option></select></Field>
  <div className="row-actions"><Check checked={t.enabled} onChange={e=>set({enabled:e.target.checked})}>使用這個時間</Check>{remove&&<Button type="button" ghost onClick={remove}><Trash2 size={14}/>移除</Button>}</div>
  {t.timezone!=='Asia/Taipei'&&<Field label="時區"><input value={t.timezone} onChange={e=>set({timezone:e.target.value})}/></Field>}</fieldset>
}

/** The start times and the clock times that follow. minutes: as the API keeps them. */
function Times({times,setTimes,minutes,setMinutes}){
 const change=(i,x)=>setTimes(times.map((t,n)=>n===i?{...t,...x}:t)),first=times[0],from=first?(first.after_us_close?first.shown||first.time:first.time):null
 return <>{times.map((t,i)=><Start key={t.key} t={{...t,n:i+1}} n={times.length} set={x=>change(i,x)} remove={()=>setTimes(times.filter((_,n)=>n!==i))}/>)}
  {!times.length&&<p className="small muted">沒有開始時間，只能按「立即執行」。</p>}
  <Button type="button" secondary className="small" disabled={times.length>=6} onClick={()=>setTimes([...times,{...NEW,key:Date.now()}])}><Plus size={14}/>{times.length?'再加一個開始時間':'加開始時間'}</Button>
  {from&&/^\d\d:\d\d$/.test(from)?<div className="form-grid three">{FIXED.map(([k,label,hint])=><Field key={k} label={label} hint={hint}><input type="time" required value={later(from,minutes[k])} onChange={e=>e.target.value&&setMinutes({...minutes,[k]:between(from,e.target.value)})}/></Field>)}</div>
   :<div className="form-grid three">{FIXED.map(([k,label])=><Field key={k} label={`開始後幾分鐘${label}`}><input type="number" min="0" max="180" required value={minutes[k]} onChange={e=>setMinutes({...minutes,[k]:Number(e.target.value)})}/></Field>)}</div>}
  {times.length>1&&<ul className="small muted plain-list">{times.slice(1).map(t=>{const at=t.after_us_close?t.shown||t.time:t.time;return <li key={t.key}>{at} 開始的那一次：{later(at,minutes.collection_minutes)} 截止、{later(at,minutes.delivery_minutes)} 寄出、{later(at,minutes.deadline_minutes)} 最後期限</li>})}</ul>}
  <ErrorBox message={order(minutes)||tooLong(minutes)||(times.some(t=>!t.weekdays.length)?'每個開始時間至少要選一天':'')}/></>
}
const sent=t=>({time:t.after_us_close?t.shown||t.time:t.time,weekdays:t.weekdays,trading_days_only:!!t.trading_days_only,non_trading_days_only:!!t.non_trading_days_only,enabled:t.enabled,timezone:t.timezone,after_us_close:t.after_us_close,offset:t.offset})
const fine=(m,times)=>!order(m)&&!tooLong(m)&&times.every(t=>t.weekdays.length)

/** Name, description, switch and times of a flow that is there already. */
export function FlowSettings({flow,act,busy,onClose,onGone}){
 const [form,setForm]=useState({name:flow.name,description:flow.description||'',enabled:flow.enabled}),[times,setTimes]=useState(flow.times.map(t=>({...t,key:t.schedule_id,time:t.start,shown:t.start}))),[minutes,setMinutes]=useState(flow.minutes),[error,setError]=useState('')
 const own=!['event-preopen','event-postclose','event-usclose'].includes(flow.id)
 async function save(e){e.preventDefault();setError('');try{await act(()=>put('/research-flows/'+flow.id,{...form,...minutes,times:times.map(t=>({...sent(t),...(t.schedule_id?{schedule_id:t.schedule_id}:{})}))}),'已儲存，下一次執行就照新的時間');onClose()}catch(e){setError(e.message)}}
 async function remove(){
  if(!await ask(`「${flow.name}」的編排、時間和專用的 prompt 都會刪除，過去的執行紀錄和報告會留著。`,{title:'刪除流程',yes:'刪除',danger:true}))return
  try{await act(()=>del('/research-flows/'+flow.id),'流程已刪除');onClose();onGone?.()}catch(e){setError(e.message)}
 }
 return <Modal title={`${flow.name}的名稱與時間`} onClose={onClose}><form className="form-stack" onSubmit={save}>
  <Field label="名稱"><input value={form.name} required maxLength={40} onChange={e=>setForm({...form,name:e.target.value})}/></Field><Field label="說明"><textarea rows={2} maxLength={1500} value={form.description} onChange={e=>setForm({...form,description:e.target.value})}/></Field>
  <Check checked={form.enabled} disabled={!flow.ready&&!form.enabled} onChange={e=>setForm({...form,enabled:e.target.checked})}>使用這個流程{!flow.ready&&'（要先編排並啟用一個版本）'}</Check>
  <Times times={times} setTimes={setTimes} minutes={minutes} setMinutes={setMinutes}/><ErrorBox message={error}/>
  <div className="modal-actions">{own&&!flow.enabled&&<Button type="button" className="danger" busy={busy} onClick={remove}>刪除流程</Button>}<Button type="button" secondary onClick={onClose}>取消</Button><Button type="submit" className="yuzu" busy={busy} disabled={!fine(minutes,times)}>儲存</Button></div></form></Modal>
}

/** A new flow, empty or like another one. */
export function NewFlow({flows,act,busy,onClose,onMade}){
 const [form,setForm]=useState({name:'',description:'',copy_of:''}),[times,setTimes]=useState([{...NEW,key:1}]),[minutes,setMinutes]=useState({collection_minutes:10,delivery_minutes:40,deadline_minutes:50}),[error,setError]=useState('')
 const like=flows.find(x=>x.id===form.copy_of)
 async function save(e){e.preventDefault();setError('');try{const made=await act(()=>post('/research-flows',{name:form.name,description:form.description,...(form.copy_of?{copy_of:form.copy_of}:{}),...minutes,times:times.map(sent)}),'流程已建立，編排好再啟用');onMade(made.id)}catch(e){setError(e.message)}}
 return <Modal title="新增流程" onClose={onClose}><form className="form-stack" onSubmit={save}>
  <Field label="名稱"><input value={form.name} required maxLength={40} placeholder="例如：午間研究" onChange={e=>setForm({...form,name:e.target.value})}/></Field><Field label="說明"><textarea rows={2} maxLength={1500} value={form.description} onChange={e=>setForm({...form,description:e.target.value})}/></Field>
  <Field label="從哪裡開始" hint={like?`先放好「${like.name}」現在的 ${like.steps.length} 個步驟，之後怎麼改都不影響它。`:'沒有任何步驟，自己一個一個加入。'}><select value={form.copy_of} onChange={e=>{const x=flows.find(f=>f.id===e.target.value);setForm({...form,copy_of:e.target.value});if(x)setMinutes(x.minutes)}}><option value="">空白流程</option>{flows.map(x=><option key={x.id} value={x.id}>複製「{x.name}」</option>)}</select></Field>
  <Times times={times} setTimes={setTimes} minutes={minutes} setMinutes={setMinutes}/><p className="small muted">建立後是草稿，啟用之前不會執行{times[0]&&fine(minutes,times)&&`。啟用後 ${days(times[0])}執行`}。</p><ErrorBox message={error}/>
  <div className="modal-actions"><Button type="button" secondary onClick={onClose}>取消</Button><Button type="submit" className="yuzu" busy={busy} disabled={!fine(minutes,times)}>建立並編排</Button></div></form></Modal>
}
