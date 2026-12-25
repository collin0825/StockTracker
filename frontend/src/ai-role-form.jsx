// A role somebody makes: what it may read, what it answers besides the common fields, and the form for a new one.
import React,{useState} from 'react'
import {Plus,Trash2} from 'lucide-react'
import {post} from './api'
import {Badge,Button,Check,ErrorBox,Field,Modal,useLoad} from './components'
import {ModelChoice,sound} from './ai-parts'

/** What a role may read, out of the approved list. */
export function DataChoice({all,value,onChange,disabled}){
 return <div className="data-choice" role="group" aria-label="可以讀的資料">{all.map(x=><Check key={x.id} disabled={disabled} checked={value.includes(x.id)} onChange={e=>onChange(e.target.checked?[...value,x.id]:value.filter(y=>y!==x.id))}><b>{x.name}</b>{x.private&&<Badge>個人</Badge>}<small>{x.about}</small></Check>)}</div>
}
/** Up to three fields of its own in the answer. */
export function FieldChoice({kinds,max,value,onChange}){
 const set=(i,x)=>onChange(value.map((f,n)=>n===i?{...f,...x}:f))
 return <div className="field-choice">{value.map((f,i)=><fieldset key={i}><legend className="sr-only">額外欄位 {i+1}</legend><Field label="欄位名稱"><input required maxLength={12} value={f.name} onChange={e=>set(i,{name:e.target.value})}/></Field><Field label="內容"><select value={f.kind} onChange={e=>set(i,{kind:e.target.value,options:e.target.value==='choice'?f.options?.length?f.options:['','']:[]})}>{Object.entries(kinds).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></Field>
   {f.kind==='choice'&&<Field label="選項（用逗號分開）"><input required defaultValue={(f.options||[]).join('，')} onBlur={e=>set(i,{options:e.target.value.split(/[,，、]/).map(x=>x.trim()).filter(Boolean)})} placeholder="低，中，高"/></Field>}<Button type="button" ghost aria-label={`移除欄位 ${f.name||i+1}`} onClick={()=>onChange(value.filter((_,n)=>n!==i))}><Trash2 size={15}/>移除</Button></fieldset>)}
  {value.length<max&&<Button type="button" secondary className="small" onClick={()=>onChange([...value,{name:'',kind:'text',options:[]}])}><Plus size={14}/>加一個欄位</Button>}{!value.length&&<p className="small muted">每個角色都會交出看法、摘要、重點、反方理由和缺少的資料。需要別的欄位時再加，最多 {max} 個。</p>}</div>
}
export const KINDS={analysis:'分析（看資料，提出看法）',objection:'反方檢查（找出前面結論的漏洞）'}

/** known: what /research-roles answers. onMade(role): it is a draft until its prompt is put to use. */
export function NewRole({known,act,busy,onClose,onMade}){
 const {data:providers}=useLoad('/llm/providers'),taken=known.roles.map(x=>x.name),[chosen,setChosen]=useState(null),[form,setForm]=useState(null),[error,setError]=useState('')
 const set=x=>setForm(f=>({...f,...x}))
 function begin(t){
  const home=(providers||[]).filter(x=>x.enabled&&x.model),local=home.find(x=>x.kind==='ollama'),cloud=home.find(x=>x.kind!=='ollama'),like=known.roles.find(r=>r.id==='A6')?.route
  const free=n=>taken.includes(n)?free(n+' 2'):n
  setChosen(t);setForm({name:t?free(t.name):'',description:t?.about||'',kind:t?.kind||'analysis',text:t?.text||'',data:t?.data||[],fields:(t?.fields||[]).map(f=>({options:[],...f})),template:t?.id||'',max_calls:known.max_calls,
   route:like?{...like,think:t?.think||null}:local?{llm_mode:'local_only',local_provider_id:local.id,cloud_provider_id:null,think:t?.think||null}:{llm_mode:'cloud_only',local_provider_id:null,cloud_provider_id:cloud?.id||null,think:null}})
 }
 async function save(e){
  e.preventDefault();setError('')
  try{const {name,description,kind,text,data,fields,template,max_calls,route}=form,made=await act(()=>post('/research-roles',{name,description,kind,text,data,fields:fields.map(({name,kind,options})=>({name,kind,options:kind==='choice'?options:[]})),template,max_calls:Number(max_calls),route}),r=>`「${r.name}」已建立，prompt 還是草稿`);onMade(made)}catch(e){setError(e.message)}
 }
 if(!form)return <Modal title="新增角色" className="big" onClose={onClose}><div className="card-body"><p className="small muted">從範本開始，內容都可以改；也可以自己寫。</p><div className="templates">{known.templates.map(t=><button type="button" key={t.id} disabled={!providers} onClick={()=>begin(t)}><strong>{t.name}</strong><small>{t.about}</small></button>)}<button type="button" disabled={!providers} onClick={()=>begin(null)}><strong>自己寫</strong><small>從空白開始</small></button></div></div></Modal>
 return <Modal title={chosen?`新增角色：從「${chosen.name}」開始`:'新增角色'} className="big" onClose={onClose}><form className="form-stack" onSubmit={save}>
  <div className="form-grid"><Field label="名稱"><input required maxLength={20} value={form.name} onChange={e=>set({name:e.target.value})}/></Field><Field label="工作"><select value={form.kind} onChange={e=>set({kind:e.target.value})}>{Object.entries(KINDS).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></Field></div>
  <Field label="說明"><input maxLength={200} value={form.description} onChange={e=>set({description:e.target.value})}/></Field>
  <Field label="Prompt" hint={`${form.text.trim().length}／${known.max_text} 字。固定規則（只用給它的資料、不能自己寫數字和排名、每個重點要附證據）會自動加上。`}><textarea required rows={7} value={form.text} onChange={e=>set({text:e.target.value})}/></Field>
  <fieldset className="plain-set"><legend>可以讀的資料</legend><DataChoice all={known.data} value={form.data} onChange={data=>set({data})}/></fieldset>
  <fieldset className="plain-set"><legend>額外的輸出欄位</legend><FieldChoice kinds={known.field_kinds} max={known.max_fields} value={form.fields} onChange={fields=>set({fields})}/></fieldset>
  <ModelChoice route={form.route} onChange={route=>set({route})} providers={providers||[]}/>
  <Field label="24 小時內最多問幾次模型"><input type="number" min="1" max="1000" required value={form.max_calls} onChange={e=>set({max_calls:e.target.value})}/></Field>
  <ErrorBox message={error}/><div className="modal-actions"><Button type="button" ghost onClick={()=>setForm(null)}>換一個範本</Button><Button type="button" secondary onClick={onClose}>取消</Button><Button type="submit" className="yuzu" busy={busy} disabled={!form.data.length||!sound(form.route)}>建立角色</Button></div></form></Modal>
}
