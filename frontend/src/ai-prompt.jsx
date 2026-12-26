// The text of one prompt: written, tried against the one in use, and put to use. The same editor on the page of the roles and in the settings of a block.
import React,{useContext,useEffect,useRef,useState} from 'react'
import {FlaskConical,History,Lock} from 'lucide-react'
import {api,del,post,put} from './api'
import {Again,Badge,Button,ErrorBox,Field,Loading,Modal,ask} from './components'
import {useGuard} from './site'
import {Changes,Refused,TrialProgress,changes,leftOut,span,sure,useTrial,when} from './ai-parts'

const numbered=(x,none)=>x?`第 ${x.version} 版`:none
const tried=x=>!x?'還沒試跑':x.outdated?'試跑之後又改過':x.status==='passed'?`試跑通過（${when(x.at)}）`:`試跑沒有通過：${x.why||x.status}`

function Side({title,side,against}){
 if(!side)return null
 const shared=against&&side.text&&changes(against,side.text).some(x=>x.is==='same'&&x.text.trim())
 return <section className={'compared'+(against!=null?' after':'')}><header><b>{title}</b>{!!side.seconds&&<small>{span(side.seconds)}</small>}</header>
  {side.status==='passed'?<div className="answer">{shared?<Changes before={against} after={side.text} gone={false}/>:side.text}</div>:side.status==='stopped'?<p className="muted small">{side.why}</p>:<Refused {...side}/>}
  {(!!side.omitted||leftOut(side.left_out))&&<small className="block muted">放不下而沒給模型看的資料：{leftOut(side.left_out)||side.omitted+' 項'}</small>}</section>
}

/** prompt: as the API shows it. scope: a flow, or '' for all of them. reach: names of the flows that get the text when it is put to use.
    onTry: tries the text in use, where there is a way to do that. main: whether trying is what the page is for. */
export function PromptEditor({prompt,scope='',scopeName='',reach=[],act,busy,onTry,main=false,limits}){
 const again=useContext(Again),mine=prompt.scopes.find(x=>x.scope===scope),shared=prompt.scopes.find(x=>x.scope===''),ownDefault=scope?prompt.defaults?.[scope]:null,used=mine?.active||(scope&&!ownDefault?shared?.active:null),base=used?.text??ownDefault??prompt.text,draft=mine?.draft,start=draft?.text??base
 const [text,setText]=useState(start),[note,setNote]=useState(draft?.note||''),[sample,setSample]=useState(''),[past,setPast]=useState(false),[look,setLook]=useState(null),[result,setResult]=useState(null),last=useRef(start)
 const path='/prompts/'+encodeURIComponent(prompt.id),dirty=text.trim()!==start.trim(),same=text.trim()===base.trim(),begun=!!used||!prompt.made,max=limits?.max_text
 const trial=useTrial(x=>{if(x.result?.draft)setResult(x.result);again();outlook()},x=>x.kind==='prompt_trial'&&x.prompt===prompt.id&&(x.flow_id||'')===scope)
 useGuard(dirty,`「${prompt.name}」的 prompt 還沒有存成草稿，離開後剛才改的文字會不見。`)
 // What was saved, put to use or thrown away elsewhere is shown, unless something else is being written here.
 useEffect(()=>{if(text===last.current)setText(start);last.current=start},[start])
 const outlook=()=>api(path+'/trial?scope='+encodeURIComponent(scope)).then(setLook).catch(()=>setLook(null))
 useEffect(()=>{outlook()},[prompt.id,scope])
 const save=()=>put(path+'/draft',{scope,text,note}).then(x=>{last.current=text;return x})
 async function attempt(){
  if(prompt.sample&&sample.trim().length<2){trial.fail('請先寫一個試跑用的例子');return}
  setResult(null);trial.fail('')
  if(dirty)try{await act(save,'草稿已儲存，開始試跑')}catch{return}
  trial.begin(path+'/trial',{scope,sample})
 }
 async function use(version,title){
  await act(()=>sure(confirm=>post(`${path}/versions/${version.id}/activate`,{confirm}),title,'仍要啟用'),x=>x?'已啟用，下一次執行就會用新的文字':'沒有啟用，原本的繼續使用').catch(()=>{})
 }
 async function activate(){
  let row=draft
  if(dirty)try{row=await act(save,'草稿已儲存')}catch{return}
  if(row)await use(row,'還沒有通過試跑')
 }
 async function restore(){if(await ask(scope?`「${scopeName}」以後改用共用的 prompt，專用的那一份會留在歷史版本。`:'改回程式原本的文字，現在這一版會留在歷史版本。',{title:scope?'改用共用版本':'恢復預設',yes:scope?'改用共用版本':'恢復預設'}))act(()=>post(path+'/default',{scope}),scope?'已改用共用版本':'已恢復預設').catch(()=>{})}
 const now=scope&&!mine?.active?`目前用共用的版本（${numbered(shared?.active,prompt.made?'還沒有啟用':'預設文字')}）`:numbered(mine?.active,prompt.made?'還沒有啟用過':'預設文字')+(mine?.active?` · ${mine.active.activated_by||'—'}在${when(mine.active.activated_at)}啟用`:'')
 return <div className="prompt">
  <p className="prompt-now"><span>使用中：{now}</span>{draft&&<Badge status={draft.passed?'ok':'pending'}>草稿 第 {draft.version} 版 · {tried(draft.trial)}</Badge>}</p>
  <Field label="Prompt" hint={max?`${text.trim().length}／${max} 字`:undefined}><textarea className="prompt-text" rows={9} value={text} onChange={e=>setText(e.target.value)} spellCheck={false}/></Field>
  {!same&&begun&&<details className="plain"><summary>看改了哪裡</summary><Changes before={base} after={text}/></details>}
  {!!prompt.rules&&<details className="plain"><summary>每次都會附上的固定規則（不能改）</summary><pre className="rules">{prompt.rules}</pre></details>}
  {prompt.sample&&<Field label="試跑用的例子" hint={prompt.sample}><input value={sample} maxLength={500} onChange={e=>setSample(e.target.value)}/></Field>}
  {!same&&<Field label="這一版改了什麼（可不填）"><input value={note} maxLength={200} onChange={e=>setNote(e.target.value)}/></Field>}
  <div className="row-actions">
   {same&&!draft&&onTry?<Button type="button" className={main?'yuzu':''} secondary={!main} busy={busy} onClick={onTry}><FlaskConical size={15}/>試跑這一步</Button>
    :<Button type="button" className={main?'yuzu':''} secondary={!main} busy={trial.starting||trial.going} disabled={busy||same&&!draft} onClick={attempt}><FlaskConical size={15}/>{begun?'試跑並比較':'試跑'}</Button>}
   {(draft||!same)&&<Button type="button" disabled={busy||trial.going} onClick={activate}>啟用{reach.length===1?`（${reach[0]}）`:reach.length>1?`（${reach.length} 個流程）`:''}</Button>}
   {dirty&&<Button type="button" secondary disabled={busy} onClick={()=>act(save,'草稿已儲存').catch(()=>{})}>儲存草稿</Button>}
   {draft?<Button type="button" ghost disabled={busy||trial.going} onClick={async()=>{if(!await ask('草稿的文字會刪除，使用中的版本不受影響。',{title:'放棄草稿',yes:'放棄草稿',danger:true}))return;act(()=>del(path+'/draft?scope='+encodeURIComponent(scope)),'草稿已刪除').then(()=>{last.current=base;setText(base);setNote('')}).catch(()=>{})}}>放棄草稿</Button>:dirty&&<Button type="button" ghost onClick={()=>setText(start)}>還原文字</Button>}
   <Button type="button" ghost onClick={()=>setPast(true)}><History size={15}/>歷史版本</Button>
   {mine?.active&&(scope?begun&&(shared?.active||!prompt.made):!prompt.made)&&<Button type="button" ghost disabled={busy} onClick={restore}>{scope?'改用共用版本':'恢復預設'}</Button>}
  </div>
  {reach.length>1&&(draft||!same)&&<p className="small muted">啟用後會影響：{reach.join('、')}</p>}
  {same&&!draft&&!onTry&&<p className="small muted">改了文字就能試跑，結果會和使用中的版本並排比較。</p>}
  {look?.wait?<p className="small muted">{look.wait.message}</p>:look&&(draft||!same)&&<p className="small muted">試跑用 {look.model} 問 {look.calls} 次，24 小時內還可以問 {look.left} 次；不會寄出，也不占正式額度。</p>}
  <TrialProgress at={trial}/>
  {(result||trial.trial?.mine&&trial.trial.result?.draft)&&(r=>r&&<div className="compare"><Side title={'使用中'+(r.active?.version?` · 第 ${r.active.version} 版`:'')} side={r.active}/><Side title="修改後" side={r.draft} against={r.active?.status==='passed'?r.active.text:''}/></div>)(result||trial.trial.result)}
  {past&&<Versions path={path} scope={scope} prompt={prompt} base={base} busy={busy} onClose={()=>setPast(false)} onUse={async x=>{setPast(false);await use(x,'換回這一版')}} onLoad={x=>{setText(x.text);setPast(false)}}/>}
 </div>
}

function Versions({path,scope,prompt,base,busy,onClose,onUse,onLoad}){
 const [rows,setRows]=useState(null),[error,setError]=useState('')
 useEffect(()=>{api(path+'/versions?scope='+encodeURIComponent(scope)).then(setRows).catch(e=>setError(e.message))},[])
 const NAME={active:'使用中',draft:'草稿',old:'舊版'}
 return <Modal title={`${prompt.name}的歷史版本`} className="big" onClose={onClose}><div className="versions"><ErrorBox message={error}/>{!rows&&!error?<Loading/>:rows?.map(x=><section key={x.id}><h3>第 {x.version} 版 <Badge status={x.status==='active'?'ok':x.status==='draft'?'pending':''}>{NAME[x.status]}</Badge><small className="muted">{x.created_by||'—'} · {when(x.updated_at||x.created_at)}</small></h3>
   {x.note&&<p className="small">{x.note}</p>}<p className="small muted">{tried(x.trial)}</p><details className="plain"><summary>{x.status==='active'?'看文字':'和使用中的比較'}</summary><Changes before={x.status==='active'?x.text:base} after={x.text}/></details>
   {x.status!=='active'&&<div className="row-actions">{x.status==='old'&&<Button type="button" secondary className="small" busy={busy} onClick={()=>onUse(x)}>換回這一版</Button>}<Button type="button" ghost onClick={()=>onLoad(x)}>拿來修改</Button></div>}</section>)}
  {rows&&!rows.length&&<p className="muted">{scope?'這個流程還沒有專用的版本。':prompt.made?'還沒有任何版本。':'還沒有改過，一直使用預設文字。'}</p>}</div></Modal>
}

/** One that can only be read, with the reason. */
export function PromptText({prompt}){
 return <div className="prompt"><div className="notice"><Lock size={14} className="inline-icon"/> {prompt.locked}</div><Field label="Prompt"><textarea className="prompt-text" rows={12} readOnly value={prompt.text}/></Field>{!!prompt.rules&&<details className="plain"><summary>每次都會附上的固定規則</summary><pre className="rules">{prompt.rules}</pre></details>}</div>
}
