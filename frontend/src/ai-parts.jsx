// What the pages of 「AI 與流程」 share: times in words, how a trial is followed, and the result of a step as people read it.
import React,{useEffect,useRef,useState} from 'react'
import {CircleStop,LoaderCircle} from 'lucide-react'
import {api,post} from './api'
import {Badge,Button,ErrorBox,Field,ask} from './components'
import {RoutingFields} from './routing-fields'

// ---------- times ----------
const clockIn=(v,more)=>new Date(v).toLocaleString('zh-TW',{timeZone:'Asia/Taipei',hourCycle:'h23',...more}),day=v=>clockIn(v,{year:'numeric',month:'2-digit',day:'2-digit'})
export const clock=v=>clockIn(v,{hour:'2-digit',minute:'2-digit'})
/** 「今天 05:05」, 「昨天 17:50」, 「12/24 17:50」. */
export function when(v){
 if(!v)return '—'
 const away=[-1,0,1].find(n=>day(Date.now()+n*864e5)===day(v))
 return (away==null?clockIn(v,{month:'numeric',day:'numeric'}):['昨天','今天','明天'][away+1])+' '+clock(v)
}
export const span=s=>s==null?'':s<60?Math.round(s)+' 秒':s<600?Math.floor(s/60)+' 分'+(Math.round(s%60)?' '+Math.round(s%60)+' 秒':''):Math.round(s/60)+' 分'
const parts=t=>Number(t.slice(0,2))*60+Number(t.slice(3))
/** A clock time some minutes later, and the minutes between two. Past midnight it goes on with the next day. */
export const later=(t,n)=>{const m=((parts(t)+n)%1440+1440)%1440;return String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0')}
export const between=(a,b)=>(parts(b)-parts(a)+1440)%1440
export const WEEK=['一','二','三','四','五','六','日']
export function days(t){
 const w=t.weekdays,all=w.join(),name=all==='0,1,2,3,4'?'週一至週五':all==='1,2,3,4,5'?'週二至週六':w.length===7?'每天':w.length>2&&w.at(-1)-w[0]===w.length-1?`週${WEEK[w[0]]}至週${WEEK[w.at(-1)]}`:'週'+w.map(x=>WEEK[x]).join('、')
 if(t.non_trading_days_only)return w.length===7?'只在休市日':name+'（只在休市日）'
 return name+(t.trading_days_only?'（只在交易日）':'')
}

// ---------- names ----------
export const KIND={download:'資料',program:'程式',ai:'AI',send:'寄出'}
export const Kind=({kind})=><span className={'kind '+kind}>{KIND[kind]||kind}</span>
const STATE={ok:['ok','完成'],partial:['pending','有缺漏'],fallback:['pending','改用規則版'],failed:['failed','沒有完成'],expired:['failed','時間到了'],cancelled:['','已取消'],skipped:['','沒有執行'],running:['','執行中'],waiting:['','等待中'],passed:['ok','通過'],blocked:['failed','沒有採用'],unreachable:['failed','模型沒有回答'],never:['','還沒執行過'],stopped:['pending','停下來了']}
export const State=({state,children})=><Badge status={STATE[state]?.[0]||''}>{children||STATE[state]?.[1]||state}</Badge>
/** A model of a role or a step, with where it runs. */
export function modelText(m){const used=m?.models.filter(x=>x.usable)||[];return m?.why_none||used.map(x=>`${x.model}（${x.local?'地端':'雲端'}）`).join('，不行時用 ')}

// ---------- texts ----------
/** What was refused, with the words that were the reason. */
function Marked({text,words=[]}){
 const found=[...new Set(words)].filter(w=>w&&text.includes(w)).sort((a,b)=>b.length-a.length)
 if(!found.length)return text
 return text.split(new RegExp('('+found.map(w=>w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|')+')')).map((x,i)=>i%2?<mark className="refused" key={i}>{x}</mark>:x)
}
const pieces=t=>t.match(/[^。，；、：！？,;:!?\n]*[。，；、：！？,;:!?\n]+|[^。，；、：！？,;:!?\n]+$/g)||[]
/** The parts of a text that are new against another one, and those that are gone: [{text, is: 'same'|'new'|'gone'}] */
export function changes(before,after){
 const a=pieces(before),b=pieces(after),long=Array.from({length:a.length+1},()=>new Uint16Array(b.length+1)),out=[],put=(text,is)=>{const last=out.at(-1);if(last?.is===is)last.text+=text;else out.push({text,is})}
 for(let i=a.length-1;i>=0;i--)for(let j=b.length-1;j>=0;j--)long[i][j]=a[i]===b[j]?long[i+1][j+1]+1:Math.max(long[i+1][j],long[i][j+1])
 let i=0,j=0
 while(i<a.length||j<b.length){if(i<a.length&&j<b.length&&a[i]===b[j]){put(b[j++],'same');i++}else if(i<a.length&&(j>=b.length||long[i+1][j]>=long[i][j+1]))put(a[i++],'gone');else put(b[j++],'new')}
 return out
}
export function Changes({before,after,gone=true}){
 const all=changes(before,after)
 return <p className="changes">{all.map((x,i)=>x.is==='same'?<span key={i}>{x.text}</span>:x.is==='new'?<ins key={i}>{x.text}</ins>:gone?<del key={i}>{x.text}</del>:null)}</p>
}

// ---------- the result of a step ----------
/** One result in the shape all steps share: tidied for people, or exactly as it is handed over. */
export function Handover({output}){
 const [raw,setRaw]=useState(false),extra=Object.entries(output.extra||{})
 return <div className="handover"><div className="tabs" role="group" aria-label="顯示方式"><button type="button" aria-pressed={!raw} onClick={()=>setRaw(false)}>整理過</button><button type="button" aria-pressed={raw} onClick={()=>setRaw(true)}>原始 JSON</button></div>
  {raw?<pre className="json">{JSON.stringify(output,null,2)}</pre>:<div className="told">
   {output.stance&&output.stance!=='不適用'&&<p><b>看法</b>{output.stance}</p>}{output.summary&&<p><b>摘要</b>{output.summary}</p>}
   {!!output.findings?.length&&<div><b>重點</b><ul>{output.findings.map((x,i)=><li key={i}>{x.about&&<em>對「{x.about}」：</em>}{x.topic&&<strong>{x.topic}：</strong>}{x.text}{!!x.evidence_ids?.length&&<small>{x.evidence_ids.length} 項證據</small>}</li>)}</ul></div>}
   {!!output.counterpoints?.length&&<div><b>反方理由</b><ul>{output.counterpoints.map((x,i)=><li key={i}>{x}</li>)}</ul></div>}
   {!!output.missing?.length&&<div><b>缺少的資料</b><ul>{output.missing.map((x,i)=><li key={i}>{x}</li>)}</ul></div>}
   {extra.map(([k,v])=><p key={k}><b>{k}</b>{v===true?'是':v===false?'否':v}</p>)}</div>}</div>
}
/** An answer the rules did not let through: which rule, and what it was about. */
export function Refused({text,words,rule,why}){return <div className="refusal"><p><strong>{why||'沒有通過檢查'}</strong></p>{rule&&<p className="small">規則：{rule}</p>}{text&&<blockquote><Marked text={text} words={words}/></blockquote>}</div>}
export const leftOut=x=>Object.entries(x||{}).map(([k,n])=>`${k} ${n} 項`).join('、')

// ---------- trials ----------
const GOING=['waiting','running','stopping']
/** One trial at a time, followed until it ends. begin(path, body) starts one; one of somebody else is shown, but not what it says.
    onDone(trial) is called once, when it has ended. */
export function useTrial(onDone,mine=()=>true){
 const [trial,setTrial]=useState(null),[error,setError]=useState(''),[starting,setStarting]=useState(false),id=trial?.id,going=GOING.includes(trial?.state),done=useRef(onDone);done.current=onDone
 useEffect(()=>{let on=true;api('/research-trials/current').then(x=>on&&x.trial&&mine(x.trial)&&setTrial(t=>t||x.trial)).catch(()=>{});return()=>{on=false}},[])
 useEffect(()=>{
  if(!going)return
  let on=true;const look=async()=>{try{const x=await api('/research-trials/'+id);if(!on)return;setTrial(x);if(!GOING.includes(x.state))done.current?.(x)}catch(e){if(on&&e.status===404)setTrial(null)}},timer=setInterval(look,1500)
  return()=>{on=false;clearInterval(timer)}
 },[id,going])
 async function begin(path,body){setError('');setStarting(true);try{const {job_id}=await post(path,body);setTrial(await api('/research-trials/'+job_id))}catch(e){setError(e.message)}finally{setStarting(false)}}
 async function stop(){try{setTrial(await post('/research-trials/'+id+'/cancel'))}catch(e){setError(e.message)}}
 return {trial,going,starting,error,begin,stop,clear:()=>{setTrial(null);setError('')},fail:setError}
}
/** How far it is; the seconds go on between two looks. */
export function TrialProgress({at}){
 const {trial,going,error}=at,[since,setSince]=useState(0)
 useEffect(()=>{setSince(0);if(!going)return;const began=Date.now(),timer=setInterval(()=>setSince(Math.floor((Date.now()-began)/1000)),1000);return()=>clearInterval(timer)},[trial,going])
 if(error)return <ErrorBox message={error}/>
 if(!trial||!going&&!trial.message)return null
 if(!going)return <div className="notice warn" role="status">{trial.message}</div>
 const s=trial.step
 return <div className="trial-progress" role="status"><LoaderCircle size={17} className="spin"/><div><strong>{trial.state==='waiting'?'等待開始…':trial.state==='stopping'?'正在停止…':trial.mine?`第 ${s?.number}／${s?.of} 步：${s?.name}`:'其他管理員正在試跑'}</strong>{s&&trial.state==='running'&&<small>這一步 {span(s.seconds+since)}，全部 {span(trial.seconds+since)}</small>}{s&&<progress max={s.of} value={s.number-1} aria-label="進度"/>}</div>
  <Button type="button" secondary className="small" disabled={trial.state==='stopping'} onClick={at.stop}><CircleStop size={15}/>停止</Button></div>
}

// ---------- the model of a role or a step ----------
/** route: {llm_mode, local_provider_id, cloud_provider_id, think} or null. */
export function ModelChoice({route,onChange,providers,think=true}){
 const now=route||{}
 return <><RoutingFields form={{config:{...now}}} providers={providers} set={(_,v)=>onChange({llm_mode:v.llm_mode,local_provider_id:v.local_provider_id||null,cloud_provider_id:v.cloud_provider_id||null,think:now.think??null})}/>
  {think&&<Field label="先思考再回答" hint="思考的時間不固定，通常慢很多；超過長度上限會自動改成不思考再問一次。"><select value={now.think==null?'':String(now.think)} disabled={!now.llm_mode} onChange={e=>onChange({...now,think:e.target.value===''?null:e.target.value==='true'})}><option value="">依步驟的預設</option><option value="false">不要思考</option><option value="true">先思考</option></select></Field>}</>
}
export const sound=r=>!!r?.llm_mode&&(r.llm_mode==='cloud_only'||!!r.local_provider_id)&&(r.llm_mode==='local_only'||!!r.cloud_provider_id)

/** Runs what may have to be confirmed first: send(confirm). null when the person did not want to. */
export async function sure(send,title,yes){
 try{return await send(false)}catch(e){if(!e.detail?.needs_confirm)throw e;return await ask(e.message,{title,yes})?send(true):null}
}
