// 角色：every AI job and every step of the program, what it is told, what it reads and asks, and the flows that use it.
// The address names one of them: a prompt (`ai/roles/report`), a role somebody made (`ai/roles/R1a2b`), or a role without a prompt (`ai/roles/A4`).
import React,{useContext,useState} from 'react'
import {Archive,ArrowLeft,Lock,Play,Plus,Trash2,Workflow} from 'lucide-react'
import {del,post,put,waitJob} from './api'
import {Badge,Button,Check,Empty,ErrorBox,Failed,Field,Heading,Loading,Panel,ask,useLoad} from './components'
import {Route} from './site'
import {ModelChoice,State,modelText,sound,when} from './ai-parts'
import {PromptEditor,PromptText} from './ai-prompt'
import {DataChoice,FieldChoice,KINDS,NewRole} from './ai-role-form'

const IN_FLOWS=['digest','report'],KIND={download:'下載資料',program:'程式',send:'寄出'}

/** What the list shows, in groups: {id, name, role, prompt, side} */
function entries(roles){
 const out={flows:[],others:[],locked:[],program:[],archived:[]}
 for(const role of roles){
  const used=role.flows.filter(f=>f.in_use).length,side=used?`${used} 個流程`:role.flows.length?'在草稿裡':'未使用'
  if(role.made)(role.archived?out.archived:out.flows).push({id:role.id,name:role.name,role,prompt:role.prompts[0],side:role.archived?'':side})
  else if(!role.prompts.length)out.program.push({id:role.id,name:role.name,role,side:role.enabled?KIND[role.kind]||'程式':'已停用'})
  else for(const p of role.prompts){const e={id:p.id,name:p.name,role,prompt:p,side:role.enabled?'':'已停用'};if(!p.editable)out.locked.push(e);else if(IN_FLOWS.includes(p.id))out.flows.push({...e,side});else out.others.push(e)}
 }
 return out
}

export function AiRoles(props){
 const {refresh,act,busy,go}=props,{tab}=useContext(Route),{data:known,error}=useLoad('/research-roles',refresh),[fresh,setFresh]=useState(false)
 if(error&&!known)return <Failed message={error}/>
 if(!known)return <Panel><Loading lines={7}/></Panel>
 const groups=entries(known.roles),all=Object.values(groups).flat(),open=all.find(x=>x.id===tab),shown=open||(tab?null:groups.flows[0])
 const List=({title,rows})=>!!rows.length&&<section><h2>{title}</h2><ul className="role-list">{rows.map(x=><li key={x.id}><a href={'#ai/roles/'+x.id} aria-current={shown?.id===x.id?'true':undefined}><span>{x.name}{x.role.made&&<Badge>自訂</Badge>}</span><small>{x.prompt&&!x.prompt.editable&&<Lock size={13} aria-label="只能查看"/>}{x.side}</small></a></li>)}</ul></section>
 return <><Heading><Button type="button" className="yuzu" onClick={()=>setFresh(true)}><Plus size={16}/>新增角色</Button></Heading><ErrorBox message={error}/>
  <div className={'roles'+(tab?' one':'')}><Panel className="role-side"><List title="研究流程的角色" rows={groups.flows}/><List title="其他功能的 AI" rows={groups.others}/><List title="只能查看" rows={groups.locked}/><List title="程式步驟" rows={groups.program}/><List title="已封存" rows={groups.archived}/></Panel>
   <div className="role-main"><a className="button ghost back-link" href="#ai/roles"><ArrowLeft size={15}/>所有角色</a>{shown?<Role key={shown.id} entry={shown} known={known} act={act} busy={busy} go={go} system={props.system}/>:<Panel><Empty title="找不到這個角色" text="可能已經刪除。" action={<Button type="button" secondary onClick={()=>go('ai/roles')}>看所有角色</Button>}/></Panel>}</div></div>
  {fresh&&<NewRole known={known} act={act} busy={busy} onClose={()=>setFresh(false)} onMade={r=>{setFresh(false);go('ai/roles/'+r.id)}}/>}</>
}

function Role({entry,known,act,busy,go,system}){
 const {role,prompt}=entry,step=prompt&&role.flows.some(f=>f.steps.some(s=>s.id===prompt.id||s.id===role.id)),flows=step||!prompt?role.flows:[],sections=[...(prompt?[['prompt','Prompt 與試跑']]:[]),...(role.can.includes('route')||role.data.length?[['model','資料與模型']]:[]),['out','輸出與紀錄'],...(role.made?[['self','名稱與封存']]:[])],[part,setPart]=useState(sections[0][0])
 const change=(body,said)=>act(()=>put('/research-roles/'+role.id,body),said)
 return <Panel className="role-card"><header className="panel-head"><div><h2>{entry.name}<Badge>{role.made?'自訂':`內建 · ${role.id}`}</Badge>{role.archived?<Badge status="pending">已封存</Badge>:!role.enabled&&<Badge status="pending">已停用</Badge>}{!role.ready&&<Badge status="pending">prompt 還沒啟用過</Badge>}</h2><p>{role.made?role.description:prompt?.used||role.description}</p></div>
   <div className="row-actions">{!role.archived&&<Check checked={role.enabled} disabled={busy} onChange={e=>change({enabled:e.target.checked},e.target.checked?'已啟用':'已停用，流程執行時會跳過').catch(()=>{})}>使用這個角色</Check>}{!role.made&&role.id!=='A11'&&!prompt?.locked&&<Button type="button" ghost disabled={!role.enabled||busy} onClick={()=>act(async()=>waitJob(await post('/agents/'+role.id+'/runs')),'執行完成，結果在「輸出與紀錄」').catch(()=>{})}><Play size={14}/>單獨執行一次</Button>}{!!flows.length&&<Button type="button" secondary onClick={()=>go(`ai/flows/${(flows.find(f=>f.in_use)||flows[0]).id}/edit`)}><Workflow size={15}/>在流程中編排</Button>}</div></header>
  {!!flows.length&&<p className="used-in">用在 {flows.map(f=>{const own=f.steps.find(s=>s.own)?.own;return <span className={'badge'+(own?.prompt?' warn':'')} key={f.id}>{f.name}：{!f.in_use?'只在草稿裡':own?own.prompt?'專用的 prompt':'共用的 prompt':'使用中'}{own?.route?'、另選模型':''}{own?.data?'、另選資料':''}</span>})}</p>}
  {sections.length>1&&<div className="tabs" role="group" aria-label="設定">{sections.map(([k,l])=><button type="button" key={k} aria-pressed={part===k} onClick={()=>setPart(k)}>{l}</button>)}</div>}
  <div className="role-part">{part==='prompt'?<Prompts role={role} prompt={prompt} known={known} act={act} busy={busy}/>:part==='model'?<Reads role={role} known={known} change={change} busy={busy} system={system}/>:part==='out'?<Output role={role} entry={entry} known={known} change={change} busy={busy}/>:<Self role={role} act={act} change={change} busy={busy} go={go}/>}</div></Panel>
}

function Prompts({role,prompt,known,act,busy}){
 const [scope,setScope]=useState(''),flows=prompt.per_flow?role.flows:[],flow=flows.find(f=>f.id===scope)
 if(!prompt.editable)return <PromptText prompt={prompt}/>
 const names=role.flows.filter(f=>role.shared_by.prompt.includes(f.id)).map(f=>f.name)
 return <>{!!flows.length&&<Field label="改哪一份"><select value={scope} onChange={e=>setScope(e.target.value)}><option value="">共用版本（{names.length?names.join('、')+'在用':'目前沒有流程在用'}）</option>{flows.map(f=><option key={f.id} value={f.id}>只改「{f.name}」{prompt.scopes.some(x=>x.scope===f.id&&x.active)?'（已有專用版本）':''}</option>)}</select></Field>}
  <PromptEditor key={scope} prompt={prompt} scope={scope} scopeName={flow?.name} reach={flow?[flow.name]:prompt.per_flow?names:[]} act={act} busy={busy} limits={known} main/></>
}

/** What it may read, which model it asks and how often. Kept with one button, so that nothing half chosen is used. */
function Reads({role,known,change,busy,system}){
 const {data:providers}=useLoad('/llm/providers'),may=x=>role.can.includes(x),[form,set]=useState({data:role.data,route:role.route,ai:role.ai,max_calls:role.max_calls,daily_budget:role.daily_budget}),[error,setError]=useState(''),put=x=>set(f=>({...f,...x}))
 const names=ids=>role.flows.filter(f=>ids.includes(f.id)).map(f=>f.name).join('、'),own=role.flows.filter(f=>f.steps.some(s=>s.own?.route||s.own?.data)),reach=names([...new Set([...role.shared_by.route,...role.shared_by.data])])
 async function save(e){
  e.preventDefault();setError('');const body={}
  if(may('data')&&form.data.join()!==role.data.join())body.data=form.data
  if(may('route')&&form.route&&JSON.stringify(form.route)!==JSON.stringify(role.route))body.route=form.route
  if(may('ai')&&form.ai!==role.ai)body.ai=form.ai
  for(const k of ['max_calls','daily_budget'])if(may(k)&&Number(form[k])!==role[k])body[k]=Number(form[k])
  try{await change(body,x=>x.saved.length?'已儲存，下一次執行開始生效':'沒有需要儲存的變更')}catch(e){setError(e.message)}
 }
 return <form className="own" onSubmit={save}><section><h3>讀的資料</h3>{may('data')?<><DataChoice all={known.data} value={form.data} onChange={data=>put({data})}/>{role.private&&<p className="small muted">含自選股或策略的結果，只會放進資料擁有者自己的報告。</p>}</>:<p className="small">{role.reads}<span className="block muted">{role.fixed.data}。</span></p>}</section>
  {may('route')?<section><h3>模型</h3><p className="small">目前：{modelText(role.model)||'還沒有選模型'}</p>{may('ai')&&<Check checked={form.ai} onChange={e=>put({ai:e.target.checked})}>允許這個角色使用 AI</Check>}{providers&&<ModelChoice route={form.route} providers={role.id==='A11'?providers.filter(x=>x.kind==='ollama'&&x.is_free):providers} think={may('think')} onChange={route=>put({route})}/>}
   {role.id==='A11'&&<p className="small muted">照片與帳單只能交給家裡的免費模型，不會送到雲端。</p>}{['A9','A10'].includes(role.id)&&<p className="small muted">和「設定 → 記帳設定」裡選的是同一個模型。</p>}{!system?.llm_enabled&&<p className="small muted">全站的雲端 AI 目前是關閉的；指定地端模型的角色仍可使用。</p>}</section>:<p className="small muted">這個步驟由程式執行，不問模型。</p>}
  {may('max_calls')&&<section><h3>用量</h3><div className="form-grid"><Field label="24 小時內最多問幾次"><input type="number" min="1" max="1000" required value={form.max_calls} onChange={e=>put({max_calls:e.target.value})}/></Field><Field label="每日付費上限（美元）"><input type="number" min="0" max="10000" step=".01" required value={form.daily_budget} onChange={e=>put({daily_budget:e.target.value})}/></Field></div></section>}
  {!!own.length&&<p className="small muted">{own.map(f=>f.name).join('、')}有自己的資料或模型設定，不會跟著這裡改變，請到流程的編排修改。</p>}{reach&&<p className="small muted">會影響：{reach}</p>}
  <ErrorBox message={error}/>{(may('route')||may('data'))&&<div className="modal-actions"><Button type="submit" className="yuzu" busy={busy} disabled={may('data')&&!form.data.length||!!form.route&&may('route')&&!sound(form.route)}>儲存</Button></div>}</form>
}

function Output({role,entry,known,change,busy}){
 const [fields,setFields]=useState(role.fields.map(f=>({options:[],...f}))),[error,setError]=useState(''),edit=role.can.includes('fields')
 async function save(e){e.preventDefault();setError('');try{await change({fields:fields.map(({name,kind,options})=>({name,kind,options:kind==='choice'?options:[]}))},'輸出欄位已儲存')}catch(e){setError(e.message)}}
 return <div className="own"><section><h3>交出什麼</h3><p className="small">{entry.prompt?.output||role.makes}</p></section>
  {edit&&<form onSubmit={save}><section><h3>額外的輸出欄位</h3><FieldChoice kinds={known.field_kinds} max={known.max_fields} value={fields} onChange={setFields}/><ErrorBox message={error}/><div className="modal-actions"><Button type="submit" busy={busy}>儲存欄位</Button></div></section></form>}
  <section><h3>最近一次執行</h3><p className="small"><State state={role.last_status}/> {role.last_run_at&&when(role.last_run_at)}{role.last_note&&<span className="block muted">{role.last_note}</span>}</p>{role.trial&&<p className="small muted">單獨試跑：{role.trial.status==='passed'?'通過':'沒有通過'}（{when(role.trial.at)}）</p>}<a href="#ai/logs">看執行紀錄</a></section></div>
}

function Self({role,act,change,busy,go}){
 const [form,set]=useState({name:role.name,description:role.description,kind:role.kind}),[error,setError]=useState(''),used=role.flows.map(f=>f.name).join('、')
 async function save(e){e.preventDefault();setError('');try{await change(form,'已儲存')}catch(e){setError(e.message)}}
 async function archive(){if(!role.archived&&!await ask(used?`${used}還在用。封存後執行時會跳過它，彙整會寫「缺少這個角色的結果」。`:'封存後不會出現在可以加入的清單，隨時可以取消封存。',{title:`封存「${role.name}」`,yes:'封存'}))return;act(()=>post(`/research-roles/${role.id}/archive`,{archived:!role.archived}),role.archived?'已取消封存':'已封存').catch(()=>{})}
 async function remove(){if(!await ask('角色和它所有的 prompt 版本都會刪除，不能復原。過去的執行紀錄會留著。',{title:`刪除「${role.name}」`,yes:'刪除',danger:true}))return;try{await act(()=>del('/research-roles/'+role.id),'角色已刪除');go('ai/roles')}catch(e){setError(e.message)}}
 return <form className="own" onSubmit={save}><div className="form-grid"><Field label="名稱"><input required maxLength={20} value={form.name} onChange={e=>set({...form,name:e.target.value})}/></Field><Field label="工作"><select value={form.kind} onChange={e=>set({...form,kind:e.target.value})}>{Object.entries(KINDS).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></Field></div>
  <Field label="說明"><input maxLength={200} value={form.description} onChange={e=>set({...form,description:e.target.value})}/></Field><p className="small muted">{role.created_by&&`由 ${role.created_by} 建立。`}{used&&`用在 ${used}，要先從這些流程移除才能刪除。`}</p><ErrorBox message={error}/>
  <div className="modal-actions"><Button type="button" ghost disabled={busy} onClick={archive}><Archive size={14}/>{role.archived?'取消封存':'封存'}</Button><Button type="button" className="danger" disabled={busy||!!used} onClick={remove}><Trash2 size={14}/>刪除</Button><Button type="submit" className="yuzu" busy={busy}>儲存</Button></div></form>
}
