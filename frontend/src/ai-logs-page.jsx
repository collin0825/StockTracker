// 執行紀錄：what every run of a flow did, step by step, and why something is missing. The address names one: `ai/logs/<run>`.
import React,{useContext,useEffect,useState} from 'react'
import {ArrowRight,FileText} from 'lucide-react'
import {dateTime} from './api'
import {Badge,Button,DataTable,Empty,ErrorBox,Failed,FirstOf,Item,Loading,Panel,useLoad} from './components'
import {Route} from './site'
import {Handover,Refused,State,clock,leftOut,span,when} from './ai-parts'
import {going,layers} from './ai-flows-page'
import {Jobs} from './settings-pages'

const BEGAN={manual:'手動執行',caught_up:'補跑'},took=r=>r.ended_at?span((new Date(r.ended_at)-new Date(r.started_at))/1000):''
const title=r=>`${r.name} · ${when(r.started_at)}`
/** What to say about a run in half a line. */
function outcome(r){
 const lost=r.steps.filter(s=>['failed','expired'].includes(s.state)).map(s=>s.name),rules=r.steps.find(s=>s.id==='report')?.state==='fallback',asked=r.steps.filter(s=>s.ai&&s.state!=='skipped')
 return [going(r)?`${r.steps.find(s=>s.state==='running')?.name||'等待'}…`:lost.length?`${lost.join('、')}沒有完成`:rules?'綜合研判改用規則版':asked.length?`${asked.length} 個 AI 步驟都通過`:'沒有問 AI',took(r)&&'共 '+took(r)].filter(Boolean).join(' · ')
}

function Step({s,go}){
 const last=s.attempts?.findLast(x=>x.said||x.check),bad=['failed','fallback','expired'].includes(s.state),notes=s.notes.filter(n=>n.why),more=s.output||s.attempts?.length||notes.length>1
 const about=[s.model,s.prompt?.version!=null&&(s.prompt.version?`prompt 第 ${s.prompt.version} 版${s.prompt.scope?'（這個流程專用）':''}`:'預設 prompt'),s.model_seconds?`模型 ${span(s.model_seconds)}`:''].filter(Boolean).join(' · ')
 return <div className={'run-step '+s.state}><div className="run-line"><span><strong>{s.name}</strong> <State state={s.state}/></span><small>{s.kind==='send'?s.ended_at&&clock(s.ended_at):span(s.seconds)}</small></div>
  {notes.slice(0,1).map((n,i)=><p className="small" key={i}>{n.what&&n.what+'：'}{n.why}</p>)}{s.again&&<p className="small muted">第一次沒有完成（{s.again}），{s.again_kind==='no_think'?'改成不思考再問了一次':'附上原因請模型重寫了一次'}。</p>}{!!s.trimmed?.length&&<p className="small muted">已拿掉未通過檢查的部分（{s.trimmed.join('、')}）後採用。</p>}
  {bad&&last&&<Refused text={last.said} words={last.words} rule={last.rule} why={last.why!==notes[0]?.why?last.why:'模型寫的內容沒有採用'}/>}
  {bad&&s.ai&&<Button type="button" className="small" onClick={()=>go('ai/roles/'+s.id)}>修改「{s.name}」的 prompt<ArrowRight size={14}/></Button>}
  {!!more&&<details className="plain"><summary>看細節</summary>{about&&<p className="small muted">{about}</p>}{notes.length>1&&<ul className="small plain-list">{notes.map((n,i)=><li key={i}>{n.what&&<b>{n.what}：</b>}{n.why}</li>)}</ul>}
   {!!s.attempts?.length&&<ol className="small attempts">{s.attempts.map((a,i)=><li key={i}><b>{a.location==='local'?'地端':a.location==='cloud'?'雲端':a.location||'模型'}{a.think?'，先思考':''}</b> {a.status==='ok'?'通過':a.why||a.status}{!!a.trimmed?.length&&`（已拿掉：${a.trimmed.join('、')}）`}{!!a.seconds&&`（${span(a.seconds)}）`}{(leftOut(Object.fromEntries((a.left_out||[]).map(x=>[x.name,x.count])))||a.shortened>0)&&<span className="block muted">{a.left_out?.length?`放不下而沒給：${a.left_out.map(x=>`${x.name} ${x.count} 項`).join('、')}`:''}{a.shortened>0?` ${a.shortened} 項有縮短`:''}</span>}</li>)}</ol>}
   {s.output&&s.state!=='failed'&&<Handover output={s.output}/>}</details>}</div>
}
function Run({run,go}){
 const late=run.trigger==='caught_up'&&run.planned_at
 return <Panel title={<>{title(run)} <State state={run.state}/>{BEGAN[run.trigger]&&<Badge>{BEGAN[run.trigger]}</Badge>}</>} description={[outcome(run),late&&`原定 ${when(run.planned_at)}`,run.version&&`流程第 ${run.version} 版`].filter(Boolean).join(' · ')} action={run.report&&<Button type="button" secondary onClick={()=>go('research/reports/'+run.report.id)}><FileText size={15}/>查看報告</Button>}>
  <div className="run">{layers(run.steps).map(l=><section key={l.name}><h3>{l.name}</h3>{l.steps.map(s=><Step key={s.id} s={s} go={go}/>)}</section>)}</div></Panel>
}

const RESULT={caught_up:['ok','已補跑'],skipped:['pending','沒有補'],failed:['failed','失敗']}
export function AiLogs(props){
 const {refresh,go,act}=props,{tab}=useContext(Route),[flow,setFlow]=useState(''),[tick,setTick]=useState(0),{data:runs,error}=useLoad('/research-runs?limit=30'+(flow&&'&flow='+flow),refresh*1000+tick),known=runs?.find(r=>r.id===tab),{data:other,error:gone}=useLoad(tab&&runs&&!known?'/research-runs/'+tab:null,refresh)
 const {data:flows}=useLoad('/research-flows',refresh),{data:engine}=useLoad('/settings/scheduler',refresh),{data:schedules}=useLoad('/schedules?include_archived=true',refresh),run=tab?known||other:runs?.[0],busy=runs?.some(going),old=(schedules||[]).filter(x=>x.config.archived)
 useEffect(()=>{if(!busy)return;const timer=setInterval(()=>setTick(x=>x+1),4000);return()=>clearInterval(timer)},[busy])
 if(error&&!runs)return <Failed message={error}/>
 return <><ErrorBox message={error}/>{gone?<Failed message={gone}/>:run?<Run key={run.id} run={run} go={go}/>:<Panel>{runs&&!tab?<Empty title="還沒有執行紀錄" text="流程開始執行後，每一步的結果和原因都會在這裡。"/>:<Loading lines={6}/>}</Panel>}
  <Panel title="過去的執行" action={flows?.flows.length>1&&<label className="panel-tools"><span className="sr-only">流程</span><select value={flow} onChange={e=>setFlow(e.target.value)}><option value="">所有流程</option>{flows.flows.map(f=><option key={f.id} value={f.id}>{f.name}</option>)}</select></label>}>
   {!runs?<Loading/>:runs.length?<FirstOf all={runs} few={8} unit="次">{rows=><ul className="items">{rows.map(r=><Item key={r.id} chosen={r.id===run?.id} title={title(r)+(BEGAN[r.trigger]?`（${BEGAN[r.trigger]}）`:'')} sub={outcome(r)} side={<State state={r.state}/>} onClick={()=>{go('ai/logs/'+r.id);window.scrollTo(0,0)}}/>)}</ul>}</FirstOf>:<div className="table-empty">沒有紀錄</div>}</Panel>
  <Panel title="錯過的排程" description="主機關機時錯過的排程，恢復後只補最近一次。"><DataTable rows={engine?engine.log.slice(0,20):null} empty="沒有錯過的排程" card={x=>({title:x.title,sub:`原定 ${when(x.planned.at(-1))}${x.planned.length>1?` 等 ${x.planned.length} 次`:''}${x.reason?' · '+x.reason:''}`,side:<Badge status={RESULT[x.result]?.[0]}>{RESULT[x.result]?.[1]}</Badge>})}
   columns={[{label:'排程',render:x=><strong>{x.title}</strong>},{label:'原定時間',render:x=>when(x.planned.at(-1))+(x.planned.length>1?` 等 ${x.planned.length} 次`:'')},{label:'結果',render:x=><><Badge status={RESULT[x.result]?.[0]}>{RESULT[x.result]?.[1]}</Badge>{x.reason&&<small className="block muted">{x.reason}</small>}</>},{label:'處理時間',render:x=>dateTime(x.at)}]}/></Panel>
  <details className="disclosure"><summary>背景工作</summary><Jobs refresh={refresh} act={act}/></details>
  {!!old.length&&<details className="disclosure"><summary>已移除的開始時間（{old.length} 筆，不會執行）</summary><DataTable rows={old} card={x=>({title:x.name,sub:x.config.run_date||'每週固定',value:x.time})} columns={[{label:'名稱',key:'name'},{label:'原本的時間',key:'time'},{label:'日期',render:x=>x.config.run_date||'每週固定'},{label:'最後執行',render:x=>dateTime(x.last_run_at)}]}/></details>}</>
}
