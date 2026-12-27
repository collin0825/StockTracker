import React,{useEffect,useState} from 'react'
import {RefreshCw,Send} from 'lucide-react'
import {api,post} from './api'
import {Badge,Button,Check,ErrorBox,Modal,Notice,useLoad} from './components'

/** Runs a flow now; optionally sends to Telegram immediately once ready (with explicit confirmation). */
export function ManualRefresh({act,go}){
 const [state,setState]=useState(null),[error,setError]=useState(''),[starting,setStarting]=useState(false),[deliver,setDeliver]=useState(false),[confirm,setConfirm]=useState(false)
 const {data}=useLoad('/research-flows'),flows=(data?.flows||[]).filter(x=>x.enabled&&x.ready),recipients=data?.delivery_recipients||[]
 const [chosen,choose]=useState(''),flow=chosen||flows.find(x=>x.id==='event-preopen')?.id||flows[0]?.id,flowObj=flows.find(x=>x.id===flow)
 useEffect(()=>{let active=true;async function load(){try{const value=await api('/research/refresh/latest');if(active)setState(value)}catch{}}load();const timer=setInterval(load,3000);return()=>{active=false;clearInterval(timer)}},[])
 const running=state?.run&&['pending','running'].includes(state.run.status),busy=starting||running
 async function run(send){
  if(busy)return
  setError('');setStarting(true);setConfirm(false)
  try{
   setState(await post('/research/refresh',{...(flow?{flow_id:flow}:{}),deliver:Boolean(send)}))
   if(send)setDeliver(false)
  }catch(e){setError(e.message)}finally{setStarting(false)}
 }
 function click(){if(busy)return;if(deliver)setConfirm(true);else run(false)}
 return <div className="manual-refresh"><span className="row-actions">{flows.length>1&&<select aria-label="要執行的流程" value={flow} onChange={e=>choose(e.target.value)}>{flows.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select>}<Check checked={deliver} disabled={busy} onChange={e=>setDeliver(e.target.checked)}>整理完寄到 Telegram</Check><Button secondary busy={busy} onClick={click}>{deliver?<Send size={15}/>:<RefreshCw size={15}/>}手動整理一次</Button></span>{state?.run&&<small role="status">資料 {state.collection.completed}/{state.collection.total}{state.collection.failed?`（${state.collection.failed} 項缺漏）`:''} · 分析 <Badge status={state.digest_status}/> · 報告 <Badge status={state.run.status}/>{state.telegram_sent_automatically&&' · 整理完立即寄出'}{state.report_id&&<button className="text-button" onClick={()=>{act(async()=>{},'報告已更新');go('research/reports')}}>查看報告</button>}</small>}<ErrorBox message={error}/>
  {confirm&&<Modal title="確認手動整理並寄出" className="ask" onClose={()=>setConfirm(false)}><div className="form-stack">
   <p>確定要立即執行「<strong>{flowObj?.name||'研究流程'}</strong>」，並在整理完成後馬上寄到 Telegram 嗎？</p>
   {recipients.length?<p className="small">寄送對象：<strong>{recipients.map(r=>r.name).join('、')}</strong>（完成後立刻寄出，不等待預定寄送時間）。</p>:<Notice warn>目前沒有開啟 Telegram 報告通知的收件人，整理完成後只會留在網站。</Notice>}
   <div className="modal-actions"><Button type="button" secondary onClick={()=>setConfirm(false)}>取消</Button><Button type="button" className="yuzu" busy={busy} onClick={()=>run(true)}><Send size={15}/>確認整理並寄出</Button></div>
  </div></Modal>}</div>
}
