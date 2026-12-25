import React,{useEffect,useState} from 'react'
import {RefreshCw} from 'lucide-react'
import {api,post} from './api'
import {Button,Badge,ErrorBox} from './components'

export function ManualRefresh({act,go}){
 const [state,setState]=useState(null),[error,setError]=useState(''),[starting,setStarting]=useState(false)
 useEffect(()=>{let active=true;async function load(){try{const value=await api('/research/refresh/latest');if(active)setState(value)}catch{}}load();const timer=setInterval(load,3000);return()=>{active=false;clearInterval(timer)}},[])
 const running=state?.run&&['pending','running'].includes(state.run.status)
 async function run(){setError('');setStarting(true);try{setState(await post('/research/refresh'))}catch(e){setError(e.message)}finally{setStarting(false)}}
 return <div className="manual-refresh"><Button secondary busy={starting||running} onClick={run}><RefreshCw size={15}/>手動整理一次</Button>{state?.run&&<small role="status">資料 {state.collection.completed}/{state.collection.total}{state.collection.failed?`（${state.collection.failed} 項缺漏）`:''} · 分析 <Badge status={state.digest_status}/> · 報告 <Badge status={state.run.status}/>{state.report_id&&<button className="text-button" onClick={()=>{act(async()=>{},'報告已更新');go('research/reports')}}>查看報告</button>}</small>}<ErrorBox message={error}/></div>
}
