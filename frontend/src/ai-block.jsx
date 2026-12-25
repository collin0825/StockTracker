// The settings of one block: where it is, its prompt and trials, what it reads and asks in this flow, and what it hands on.
import React,{useState} from 'react'
import {ArrowDown,ArrowUp,ChevronLeft,ChevronRight,Trash2} from 'lucide-react'
import {Badge,Button,Check,Empty,Loading,Notice,useLoad} from './components'
import {Handover,Kind,ModelChoice,Refused,State,modelText,span} from './ai-parts'
import {DOWNLOADS,above,isAi,layerOf} from './ai-layout'
import {PromptEditor} from './ai-prompt'
import {DataChoice} from './ai-role-form'

/** Everything the mouse can do with a block, as buttons. */
function Position({id,layout,place,limits}){
 const n=layerOf(layout,id);if(n<0)return null
 const layer=layout.layers[n],i=layer.indexOf(id),alone=layer.length===1,last=layout.layers.length,full=last>=limits.max_layers
 const gap=k=>k===0?'第 1 層前面':k===last?'最下面':`第 ${k} 層和第 ${k+1} 層中間`
 return <div className="position"><div className="row-actions"><Button type="button" secondary className="small" disabled={n===0&&(alone||full)} onClick={()=>place(id,n?'layer:'+(n-1):'gap:0')}><ArrowUp size={14}/>上一層</Button><Button type="button" secondary className="small" disabled={n===last-1&&(alone||full)} onClick={()=>place(id,n<last-1?'layer:'+(n+1):'gap:'+last)}><ArrowDown size={14}/>下一層</Button>
   {!alone&&<><Button type="button" ghost className="small" aria-label="在同一層往前" disabled={i===0} onClick={()=>place(id,`at:${n}:${i-1}`)}><ChevronLeft size={14}/>往前</Button><Button type="button" ghost className="small" aria-label="在同一層往後" disabled={i===layer.length-1} onClick={()=>place(id,i+2<layer.length?`at:${n}:${i+2}`:'layer:'+n)}>往後<ChevronRight size={14}/></Button></>}</div>
  <label className="field"><span>放在</span><select value={'layer:'+n} onChange={e=>place(id,e.target.value)}><optgroup label="現有的層">{layout.layers.map((_,k)=><option key={k} value={'layer:'+k}>第 {k+1} 層</option>)}</optgroup><optgroup label="新增一層">{Array.from({length:last+1},(_,k)=><option key={k} value={'gap:'+k} disabled={full&&!alone||alone&&(k===n||k===n+1)}>{gap(k)}</option>)}</optgroup></select></label></div>
}

function PromptPart({b,role,prompt,flow,known,act,busy,run,result}){
 const own=prompt.scopes.find(x=>x.scope===flow.id),others=role.flows.filter(f=>f.id!==flow.id&&f.in_use),begun=!!prompt.scopes.find(x=>x.scope==='')?.active||!prompt.made,[scope,setScope]=useState(own?.active||own?.draft||others.length&&begun?flow.id:'')
 const reach=scope?[flow.name]:[...new Set([...(own?.active?[]:[flow.name]),...others.filter(f=>role.shared_by.prompt.includes(f.id)).map(f=>f.name)])]
 return <><fieldset className="scopes"><legend>改哪一份</legend><label><input type="radio" name="scope" checked={scope===flow.id} disabled={!begun} onChange={()=>setScope(flow.id)}/><span><b>只改「{flow.name}」</b><small>{begun?own?.active?`已有專用的第 ${own.active.version} 版`:'其他流程不受影響':'要先啟用共用的版本'}</small></span></label>
   <label><input type="radio" name="scope" checked={!scope} onChange={()=>setScope('')}/><span><b>改共用版本</b><small>{others.length?`${others.map(f=>f.name).join('、')}也在用`:'目前只有這個流程在用'}{own?.active&&'；這個流程有自己的版本，不會跟著變'}</small></span></label></fieldset>
  <PromptEditor key={scope} prompt={prompt} scope={scope} scopeName={flow.name} reach={reach} act={act} busy={busy} limits={known} onTry={()=>run(b.id)}/>
  {result&&<div className="one-trial"><p><b>最近一次試跑</b> <State state={result.status}/> {!!result.seconds&&<small>{span(result.seconds)}</small>}</p>{result.output?<Handover output={result.output}/>:<Refused {...result}/>}</div>}</>
}

/** What this flow has of its own for a role; everything else follows the role. */
function OwnPart({id,b,role,layout,change,known,name,go}){
 const {data:providers}=useLoad('/llm/providers'),route=layout.routes[id],reads=layout.data[id],made=role.made,up=above(layout,id).filter(x=>!DOWNLOADS.includes(x))
 const put=(key,value)=>{const {[id]:_,...rest}=layout[key];change({...layout,[key]:value?{...rest,[id]:value}:rest})}
 return <div className="own"><section><h3>會收到的上游結果</h3><p className="small">{up.length?up.map(name).join('、'):'上面沒有其他步驟，只讀下載好的資料。'}</p></section>
  <section><h3>讀的資料</h3>{made?<><Check checked={!!reads} onChange={e=>put('data',e.target.checked?role.data:null)}>這個流程另外設定</Check>{reads?<DataChoice all={known.data} value={reads} onChange={x=>x.length&&put('data',x)}/>:<p className="small">{known.data.filter(x=>role.data.includes(x.id)).map(x=>x.name).join('、')}</p>}</>:<p className="small">{b.reads}<span className="block muted">內建步驟的資料由程式準備好，不能更改。</span></p>}</section>
  <section><h3>模型</h3><Check checked={!!route} disabled={!providers} onChange={e=>put('routes',e.target.checked?role.route||{llm_mode:'local_only',local_provider_id:providers.find(x=>x.kind==='ollama'&&x.enabled)?.id||'',cloud_provider_id:null,think:null}:null)}>這個流程另外設定</Check>{route?providers&&<ModelChoice route={route} providers={providers} onChange={x=>put('routes',x)}/>:<p className="small">跟著角色的設定：{modelText(role.model)}</p>}</section>
  <Notice>資料和模型會存進這個流程的草稿，按上方的「啟用流程」才生效。要改所有流程共用的設定，請到<button type="button" className="text-button" onClick={()=>go('ai/roles/'+(made?role.id:b.prompt))}>「{role.made?role.name:b.name}」的角色頁</button>。</Notice></div>
}

function JsonPart({id,flow,result,role}){
 const {data,error}=useLoad(result?.output?null:`/research-runs?flow=${flow.id}&limit=1`),step=data?.[0]?.steps.find(s=>s.id===id),found=result?.output||step?.output
 const shape={role:'',status:'ok',stance:'偏多｜中立｜偏空｜不適用',summary:'一段摘要',findings:[{topic:'標題',text:'重點',evidence_ids:['證據編號']}],counterpoints:['反方理由'],missing:['缺少的資料'],extra:Object.fromEntries((role?.fields||[]).map(f=>[f.name,f.kind==='flag'?true:f.kind==='choice'?f.options.join('｜'):'短文字']))}
 if(!found&&!data&&!error&&!result)return <Loading/>
 return <div className="own"><p className="small muted">{result?.output?'最近一次試跑交出的結果。':found?`上次執行（${data[0].name}）交出的結果。`:'還沒有結果。每個步驟都用這個格式交給下面的每一層：'}</p>{found?<Handover output={found}/>:<pre className="json">{JSON.stringify(shape,null,2)}</pre>}</div>
}

function Sources({id,layout,change,data}){
 const mine=data.sources.filter(s=>s.step===id),on=x=>layout.sources.includes(x),set=(x,yes)=>change({...layout,sources:yes?[...layout.sources,x]:layout.sources.filter(y=>y!==x)})
 return <section><h3>從哪些來源下載</h3>{mine.length?<div className="data-choice">{mine.map(s=><Check key={s.id} checked={on(s.id)} onChange={e=>set(s.id,e.target.checked)}><b>{s.name}</b></Check>)}</div>:<p className="small muted">這一類還沒有啟用的來源，請到「設定 → 資料來源與網站」新增或啟用。</p>}</section>
}

export function BlockSettings(props){
 const {id,layout,block,known,data,drop,result,change,act,busy,trial,run}=props,b=block(id),[tab,setTab]=useState('prompt'),flow=data.flow
 const role=known.roles.find(r=>r.id===b.agent),prompt=role?.prompts.find(p=>p.id===b.prompt),mine=result?.steps?.find(s=>s.step===id),free=id!=='report'||!layout.layers.flat().some(isAi)
 return <div className="block-settings"><header><h2>{b.name}</h2><Kind kind={b.kind}/>{b.objection&&<Badge>反方檢查</Badge>}{b.off&&<Badge status="pending">角色已停用</Badge>}{free&&<Button type="button" className="danger small" onClick={()=>drop(id)}><Trash2 size={14}/>移除</Button>}</header>
  <Position {...props}/>{b.does&&<p className="small muted">{b.does}</p>}
  {id==='report'&&!free&&<p className="small muted">流程裡有 AI 角色，最後一定要有彙整，所以不能移除或移到別層。</p>}
  {b.kind==='download'&&<Sources id={id} layout={layout} change={change} data={data}/>}
  {(b.kind==='download'||b.kind==='program'||b.kind==='send')&&!b.gone&&<dl className="facts one"><div><dt>讀什麼</dt><dd>{b.reads}</dd></div><div><dt>交出什麼</dt><dd>{b.makes}</dd></div></dl>}
  {b.kind==='program'&&<details className="plain"><summary>看交接 JSON</summary><JsonPart id={id} flow={flow} result={mine}/></details>}
  {b.kind==='ai'&&prompt&&<><div className="tabs three" role="group" aria-label="設定">{[['prompt','Prompt 與試跑'],['own','資料與模型'],['json','交接 JSON']].map(([k,l])=><button type="button" key={k} aria-pressed={tab===k} onClick={()=>setTab(k)}>{l}</button>)}</div>
   {tab==='prompt'?<PromptPart b={b} role={role} prompt={prompt} flow={flow} known={known} act={act} busy={busy||trial.going} run={run} result={mine}/>:tab==='own'?<OwnPart {...props} b={b} role={role}/>:<JsonPart id={id} flow={flow} result={mine} role={role}/>}</>}
  {b.gone&&<Empty title="這個角色已經刪除" text="請把方塊移除，再啟用流程。"/>}</div>
}
