// 流程：every flow with its times, its steps in one line, and how it went last. Arranging one is a page of its own, loaded only then.
import React,{Suspense,lazy,useContext,useEffect,useState} from 'react'
import {CalendarClock,Pause,Play,Plus,Workflow} from 'lucide-react'
import {post,put} from './api'
import {Badge,Button,Empty,ErrorBox,Failed,Heading,Loading,Notice,Panel,useLoad} from './components'
import {Route} from './site'
import {Kind,State,clock,days,modelText,when} from './ai-parts'
import {FlowSettings,NewFlow} from './ai-times'

// The names of the parts change with every release: a page that was open since before asks for one that is gone.
const Editor=lazy(()=>import('./ai-editor').catch(()=>({default:()=><Failed message="編排畫面載不下來。請重新整理整個網頁；如果網站剛更新過，這樣就會好。"/>})))
export const going=run=>['running','waiting'].includes(run?.state)
function Pauser({on,act,busy,...more}){return <Button type="button" secondary busy={busy} {...more} onClick={()=>act(()=>put('/settings/scheduler',{enabled:!on}),on?'已暫停，流程不會自動開始':'已恢復，流程會照時間開始').catch(()=>{})}>{on?<Pause size={15}/>:<Play size={15}/>}{on?'暫停全部':'恢復自動執行'}</Button>}

/** The steps by layer: [{name, steps}] */
export function layers(steps){
 const work=steps.filter(s=>s.kind!=='download'&&s.kind!=='send'&&s.id!=='report'),numbers=[...new Set(work.map(s=>s.layer))],out=[]
 const add=(name,x)=>x.length&&out.push({name,steps:x})
 add('下載資料',steps.filter(s=>s.kind==='download'))
 if(numbers.length===1&&numbers[0]==null)add('整理與分析',work);else for(const n of numbers)add(`第 ${n} 層`,work.filter(s=>s.layer===n))
 add('彙整',steps.filter(s=>s.id==='report'));add('寄出',steps.filter(s=>s.kind==='send'));return out
}
function shape(steps){
 const all=layers(steps),inner=all.filter(x=>/^第|整理與/.test(x.name)),count=k=>inner.flatMap(x=>x.steps).filter(s=>s.kind===k).length,said=[[count('ai'),'AI'],[count('program'),'程式']].filter(x=>x[0]).map(x=>x.join(' ')).join('、')
 return all.filter(x=>!inner.includes(x)||x===inner[0]).map(x=>x===inner[0]?`${inner.length} 層（${said}）`:x.name==='下載資料'?`下載 ${x.steps.length} 項`:x.name==='彙整'?x.steps[0].name:'寄出').join(' → ')
}

/** How it went last, in one line. */
function Last({flow,go}){
 const sent=flow.last_sent,run=flow.last_run,look=id=><Button type="button" secondary className="small" onClick={()=>go('ai/logs/'+id)}>{going(run)?'看進度':'看紀錄'}</Button>
 if(going(run)){const now=run.steps.find(s=>s.state==='running');return <div className="notice strip" role="status"><span><strong>執行中</strong>{now?`：${now.name}`:''}（{clock(run.started_at)} 開始{run.trigger==='manual'?'，手動':''}）</span>{look(run.id)}</div>}
 const lost=sent&&!sent.ai&&sent.expected,other=run&&run.id!==sent?.run_id&&run
 return <>{sent&&<div className={'notice strip '+(lost?'error':'good')}><span>{lost?<><strong>{when(sent.at)} 寄出的是沒有 AI 的版本</strong>：{sent.words?.length?`寫了「${sent.words.join('」「')}」，被固定規則擋下`:sent.why}</>:<>{when(sent.at)} 已寄出{sent.ai?'，含 AI 綜合研判':'（規則整理的報告）'}</>}</span><Button type="button" secondary className="small" onClick={()=>go('ai/logs/'+sent.run_id)}>{lost?'看原因':'看紀錄'}</Button></div>}
  {other&&<div className={'notice strip'+(other.state==='failed'?' error':'')}><span>{when(other.started_at)} {other.trigger==='manual'?'手動整理':other.trigger==='caught_up'?'補跑':'執行'} <State state={other.state}/></span>{look(other.id)}</div>}
  {!sent&&!run&&<p className="small muted">還沒有執行過。</p>}</>
}
function Steps({flow}){
 return <details className="plain"><summary>看每一步在做什麼</summary><ol className="flow-steps">{layers(flow.steps).map(l=><li key={l.name}><h3>{l.name}</h3>{l.steps.map(s=><div key={s.id}><p><strong>{s.name}</strong> <Kind kind={s.kind}/>{!s.enabled&&<Badge status="pending">角色已停用</Badge>}</p><small>{s.does}</small>{s.ai&&<small>模型：{modelText(s.model)}</small>}{s.sources&&<small>{s.sources.length?`來源：${s.sources.map(x=>x.name+(x.needs_key?'（還沒有金鑰）':'')).join('、')}`:'沒有選來源'}</small>}</div>)}</li>)}</ol></details>
}
function Flow({flow,engine,act,busy,go,onTimes}){
 const used=flow.times.filter(t=>t.enabled),first=used[0]
 return <Panel className="flow-card"><header className="panel-head"><div><h2>{flow.name}{(used.length?used:flow.times).map(t=><span className="badge time" key={t.schedule_id}>{t.start} 開始{t.send&&` → ${t.send} 寄出`}</span>)}<Badge status={flow.enabled?'ok':''}>{flow.enabled?'使用中':flow.ready?'已關閉':'還沒啟用'}</Badge>{flow.draft&&<Badge status="pending">有未啟用草稿</Badge>}</h2></div>
   <div className="row-actions"><Button type="button" ghost onClick={onTimes}><CalendarClock size={15}/>名稱與時間</Button><Button type="button" secondary disabled={!flow.enabled||!flow.ready||busy||going(flow.last_run)} onClick={()=>act(()=>post(`/workflow-events/${flow.id}/run`),'已開始整理，不會寄出').catch(()=>{})}><Play size={15}/>立即執行</Button><Button type="button" onClick={()=>go(`ai/flows/${flow.id}/edit`)}><Workflow size={15}/>編排</Button></div></header>
  <div className="flow-body"><p className="muted">{first?`${days(first)} · ${first.cutoff} 資料截止 · `:''}{shape(flow.steps)||'還沒有任何步驟'}</p>
   {flow.description&&<p className="small">{flow.description}</p>}
   {flow.no_time&&<p className="small">沒有開始時間：{flow.no_time}。<button type="button" className="text-button" onClick={onTimes}>設定時間</button></p>}
   {flow.next_at&&<p className="small muted">{engine?`下次開始：${when(flow.next_at)}`:'自動執行已暫停，時間到了也不會開始'}</p>}
   <Last flow={flow} go={go}/><Steps flow={flow}/></div></Panel>
}

function FlowList(props){
 const {act,busy,refresh,go}=props,[tick,setTick]=useState(0),{data,error}=useLoad('/research-flows',refresh*1000+tick),[times,setTimes]=useState(null),[fresh,setFresh]=useState(false),running=data?.flows.some(f=>going(f.last_run))
 useEffect(()=>{if(!running)return;const timer=setInterval(()=>setTick(x=>x+1),4000);return()=>clearInterval(timer)},[running])
 if(error&&!data)return <Failed message={error}/>
 if(!data)return <Panel><Loading lines={6}/></Panel>
 return <><Heading><Pauser on={data.engine} act={act} busy={busy}/><Button type="button" className="yuzu" onClick={()=>setFresh(true)}><Plus size={16}/>新增流程</Button></Heading><ErrorBox message={error}/>
  {!data.engine&&<Notice warn>自動執行已暫停，流程不會照時間開始；仍然可以按「立即執行」。</Notice>}
  {data.flows.length?data.flows.map(f=><Flow key={f.id} flow={f} engine={data.engine} act={act} busy={busy} go={go} onTimes={()=>setTimes(f)}/>):<Panel><Empty title="還沒有流程" action={<Button type="button" secondary onClick={()=>setFresh(true)}>新增流程</Button>}/></Panel>}
  {times&&<FlowSettings flow={times} act={act} busy={busy} onClose={()=>setTimes(null)}/>}{fresh&&<NewFlow flows={data.flows} act={act} busy={busy} onClose={()=>setFresh(false)} onMade={id=>{setFresh(false);go(`ai/flows/${id}/edit`)}}/>}</>
}
export function AiFlows(props){
 const {tab}=useContext(Route),[id,what]=tab.split('/')
 return what==='edit'?<Suspense fallback={<Panel><Loading lines={6}/></Panel>}><Editor key={id} id={id} {...props}/></Suspense>:<FlowList {...props}/>
}
