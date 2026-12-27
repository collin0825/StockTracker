// 編排：the steps of a flow in layers. Every step reads the results of all layers above it, so there are no lines to draw.
// On a wide screen blocks are dragged with the mouse or the keyboard; every move has a button as well, which is all a phone has.
// This page is loaded only when it is opened: nothing else needs the drag-and-drop package.
import React,{useEffect,useMemo,useRef,useState} from 'react'
import {DndContext,DragOverlay,KeyboardSensor,MeasuringStrategy,MouseSensor,closestCenter,defaultDropAnimation,pointerWithin,useDraggable,useDroppable,useSensor,useSensors} from '@dnd-kit/core'
import {ArrowLeft,ChevronDown,Clock,FlaskConical,History,Plus,Undo2} from 'lucide-react'
import {del,post,put} from './api'
import {Badge,Button,Check,Empty,ErrorBox,Failed,Loading,Modal,Notice,Panel,ask,useLoad} from './components'
import {useGuard} from './site'
import {Handover,Kind,Refused,State,TrialProgress,later,leftOut,span,useTrial,when} from './ai-parts'
import {above,count,has,layerOf,moved,refused,stays,without} from './ai-layout'
import {FlowSettings} from './ai-times'
import {NewRole} from './ai-role-form'
import {BlockSettings} from './ai-block'

const wideScreen=matchMedia('(min-width:1180px)'),calm=matchMedia('(prefers-reduced-motion:reduce)')
function useWide(){const [wide,set]=useState(wideScreen.matches);useEffect(()=>{const f=()=>set(wideScreen.matches);wideScreen.addEventListener('change',f);return()=>wideScreen.removeEventListener('change',f)},[]);return wide}
const EMPTY={downloads:[],sources:[],layers:[],summary:false,send:false,routes:{},data:{}},same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)

export default function Editor({id,refresh,act,busy,go}){
 const {data,error}=useLoad(`/research-flows/${id}/editor`,refresh),{data:known,error:rolesError}=useLoad('/research-roles',refresh),{data:list}=useLoad('/research-flows',refresh)
 if((error&&!data)||(rolesError&&!known))return <><Back go={go}/><Failed message={error||rolesError}/></>
 if(!data||!known||!list)return <Panel><Loading lines={7}/></Panel>
 return <Board data={data} known={known} flow={list.flows.find(x=>x.id===id)} act={act} busy={busy} go={go}/>
}
const Back=({go})=><Button type="button" secondary onClick={()=>go('ai/flows')}><ArrowLeft size={15}/>流程</Button>

/** What to call a block and what it is, for those of the program and those somebody made. */
function useBlocks(data,known){
 return useMemo(()=>{
  const all=new Map(data.blocks.map(x=>[x.id,x]))
  for(const r of known.roles)if(r.made)all.set(r.id,{id:r.id,name:r.name,kind:'ai',agent:r.id,does:r.description,reads:r.reads,makes:r.makes,prompt:'role:'+r.id,off:!r.enabled,archived:r.archived,objection:r.kind==='objection',role:r})
  return id=>all.get(id)||{id,name:'已刪除的角色',kind:'ai',gone:true,does:'這個角色已經不在了，請把方塊移除。'}
 },[data.blocks,known.roles])
}

function Board({data,known,flow,act,busy,go}){
 const id=data.flow.id,stored=data.draft?.layout||data.current||EMPTY,block=useBlocks(data,known),name=x=>block(x).name,wide=useWide()
 const [layout,setLayout]=useState(stored),[saved,setSaved]=useState(stored),[past,setPast]=useState([]),[chosen,choose]=useState(null),[said,say]=useState(''),[drag,setDrag]=useState(null),[open,setOpen]=useState(''),[check,setCheck]=useState(data.check),[lastTried,setLastTried]=useState(null)
 const dirty=!same(layout,saved),limits={name,max_ai:data.max_ai,max_layers:data.max_layers},first=flow?.times.find(t=>t.enabled)||flow?.times[0],at=n=>first?later(first.start,n):null
 useGuard(dirty,`「${data.flow.name}」的編排還沒有存成草稿，離開後剛才的修改會不見。`)
 // What was stored elsewhere (activated, thrown away, changed on the page of a role) is shown, unless something is being changed here.
 useEffect(()=>{if(!dirty){setLayout(stored);setPast([])}setSaved(stored)},[JSON.stringify(stored)])
 useEffect(()=>{let on=true;const timer=setTimeout(()=>post(`/research-flows/${id}/check`,{layout}).then(x=>on&&setCheck(x)).catch(()=>{}),350);return()=>{on=false;clearTimeout(timer)}},[JSON.stringify(layout),data])
 const trial=useTrial(x=>{if(x.result?.steps)setLastTried(x.result)},x=>x.kind==='flow_trial'&&x.flow_id===id),result=trial.trial?.result?.steps?trial.trial.result:lastTried

 function change(next,what=''){if(same(next,layout))return;setPast(p=>[...p.slice(-49),layout]);setLayout(next);say(what)}
 const undo=()=>{if(!past.length)return;setLayout(past.at(-1));setPast(past.slice(0,-1));say('已復原上一步');if(chosen&&!has(past.at(-1),chosen))choose(null)}
 function place(x,target){
  const why=refused(layout,x,target,limits);if(why){say(why);return false}
  if(!stays(layout,x,target)){const next=moved(layout,x,target);change(next,`「${name(x)}」${has(layout,x)?'移到':'加到'}${where(next,x)}`)}
  return true
 }
 const where=(l,x)=>{const n=layerOf(l,x);return n<0?'下載資料':`第 ${n+1} 層`}
 const drop=x=>{change(without(layout,x),`已移除「${name(x)}」，可以按「復原」放回來`);choose(null);if(!wide)setOpen('')}
 const save=()=>put(`/research-flows/${id}/draft`,{layout,note:data.draft?.note||''}).then(x=>{setSaved(x.draft.layout);setLayout(x.draft.layout);setPast([]);setCheck(x.check);return x.draft})
 const pick=x=>{choose(x);if(!wide)setOpen('block')}

 const sensors=useSensors(useSensor(MouseSensor,{activationConstraint:{distance:6}}),useSensor(KeyboardSensor,{keyboardCodes:{start:['Space'],cancel:['Escape'],end:['Space','Enter']},coordinateGetter:steer}))
 function steer(event,{context,currentCoordinates}){
  const step={ArrowDown:1,ArrowRight:1,ArrowUp:-1,ArrowLeft:-1}[event.code];if(!step)return
  event.preventDefault()
  const {active,droppableRects,collisionRect,over}=context,box=collisionRect;if(!active||!box)return
  const places=[...droppableRects].filter(([k])=>!String(k).startsWith('at:')&&!refused(layout,String(active.id).replace('new:',''),String(k),limits)).map(([k,r])=>({k,y:r.top+r.height/2,x:r.left+r.width/2})).sort((a,b)=>a.y-b.y);if(!places.length)return
  const now=places.findIndex(p=>p.k===over?.id),y=box.top+box.height/2,next=now>=0?places[now+step]:step>0?places.find(p=>p.y>y)||places.at(-1):places.findLast(p=>p.y<y)||places[0]
  return next?{x:currentCoordinates.x+next.x-(box.left+box.width/2),y:currentCoordinates.y+next.y-y}:currentCoordinates
 }
 const NAME_OF=t=>{const [k,a]=String(t).split(':');return k==='gap'?layout.layers.length?`新的一層，在第 ${Number(a)+1} 層的位置`:'新的一層':k==='zone'?{downloads:'下載資料',report:'彙整',send:'寄出'}[a]:`第 ${Number(a)+1} 層`}
 const of=x=>String(x.id).replace('new:',''),fresh=useRef(false),spoken={onDragStart:({active})=>(fresh.current=true,`拿起「${name(of(active))}」。用上下方向鍵選位置，按空白鍵放下，按 Esc 取消。`),onDragOver:({active,over})=>{if(fresh.current){fresh.current=false;return}   // the place it was taken from, which would be read instead of how to go on
  return over?refused(layout,of(active),String(over.id),limits)||`放到${NAME_OF(over.id)}`:'這裡不能放'},onDragEnd:({active,over})=>!over?`「${name(of(active))}」放回原位`:refused(layout,of(active),String(over.id),limits)||`「${name(of(active))}」放在${NAME_OF(over.id)}`,onDragCancel:({active})=>`取消，「${name(of(active))}」放回原位`}
 function dropped({active,over}){setDrag(null);const x=of(active);if(!over){say(`「${name(x)}」沒有放在流程裡，已放回原位`);return}if(place(x,String(over.id))&&!has(layout,x))pick(x)}
 const zone=t=>drag&&!refused(layout,drag,t,limits)&&!stays(layout,drag,t),status=dirty?'還沒儲存':data.draft?`草稿 第 ${data.draft.version} 版`:data.current&&flow?.version?`使用中 第 ${flow.version} 版`:'使用中'
 const shared={layout,change,block,name,known,data,flow,act,busy,go,place,drop,limits,result,trial,at,check,dirty,run:only=>{setLastTried(null);trial.begin(`/research-flows/${id}/trial`,only?{only,layout}:{layout})}}
 const settings=chosen&&has(layout,chosen)?<BlockSettings key={chosen} id={chosen} {...shared}/>:null
 const adding=<AddList {...shared} drag={wide} say={say} onPick={x=>{setOpen('');pick(x)}} onNew={()=>setOpen('role')}/>
 const Step=x=>{const b=block(x),t=check?.time?.steps?.[x],tried=result?.steps?.find(s=>s.step===x);return <Block key={x} id={x} b={b} chosen={chosen===x} movable={wide&&x!=='report'&&x!=='send'} onOpen={()=>pick(x)} tried={tried?.status}
  line={x==='send'?'網站與個人 Telegram，每個人收到自己的自選股與策略':b.kind==='download'?sourcesOf(data,layout,x):b.kind==='program'?'程式，不問模型':`收到 ${above(layout,x).length} 份上游結果${t?.typical?` · 約 ${span(t.typical)}`:''}`}/>}
 return <DndContext sensors={sensors} collisionDetection={meet} measuring={{droppable:{strategy:MeasuringStrategy.Always}}} onDragStart={({active})=>{setDrag(of(active));say('')}} onDragCancel={()=>setDrag(null)} onDragEnd={dropped}
  accessibility={{announcements:spoken,screenReaderInstructions:{draggable:'按空白鍵拿起方塊，用上下方向鍵選位置，再按空白鍵放下，按 Esc 取消。按 Enter 打開設定。'}}}>
  <div className="panel editor-top"><Back go={go}/><h2>編排：{data.flow.name}</h2><Badge status={dirty||data.draft?'pending':'ok'}>{status}</Badge>
   {flow&&<Button type="button" secondary onClick={()=>setOpen('times')}><Clock size={15}/>{first?`${first.start} 開始 · ${first.cutoff} 截止${layout.send?` · ${at(data.flow.delivery_minutes)} 寄出`:''}`:'設定時間'}<ChevronDown size={14}/></Button>}
   <div className="row-actions"><Button type="button" ghost disabled={!past.length} onClick={undo}><Undo2 size={15}/>復原</Button><Button type="button" ghost onClick={()=>setOpen('versions')}><History size={15}/>版本</Button>{dirty&&<Button type="button" secondary busy={busy} onClick={()=>act(save,'草稿已儲存').catch(()=>{})}>儲存草稿</Button>}
    <Button type="button" secondary disabled={trial.going||!count(layout)} onClick={()=>setOpen('trial')}><FlaskConical size={15}/>試跑整個流程</Button><Button type="button" className="yuzu" disabled={busy||!dirty&&!data.draft} onClick={()=>setOpen('activate')}>啟用流程</Button></div></div>
  <TrialProgress at={trial}/>{result&&!trial.going&&!result.only&&<TrialResult result={result} onClose={()=>{setLastTried(null);trial.clear()}} onOpen={pick}/>}
  <p className="editor-said" role="status">{said}</p>
  <div className={'editor'+(wide?' wide':'')}>
   {wide&&<Panel className="editor-add">{adding}</Panel>}
   <div className="pipeline">
    <Zone id="zone:downloads" title={`${first?first.start+' ':''}下載資料`} lit={zone('zone:downloads')} busy={!!drag} empty="還沒有要下載的資料">{layout.downloads.map(Step)}</Zone>
    <Gap n={0} text={first?`${first.cutoff} 資料截止`:''} lit={zone('gap:0')}/>
    {layout.layers.map((layer,n)=><React.Fragment key={layer.join()}><Zone id={'layer:'+n} title={`第 ${n+1} 層`} lit={zone('layer:'+n)} busy={!!drag}>{layer.map((x,i)=><Before key={x} id={`at:${n}:${i}`} on={drag&&!refused(layout,drag,`at:${n}:${i}`,limits)&&!stays(layout,drag,`at:${n}:${i}`)}>{Step(x)}</Before>)}</Zone><Gap n={n+1} lit={zone('gap:'+(n+1))}/></React.Fragment>)}
    {layout.summary&&<Zone id="zone:report" title="彙整" side={check?.time&&at(0)&&layout.send?`最晚 ${later(at(data.flow.delivery_minutes),-Math.ceil(check.time.summary/60))} 開始`:''}>{Step('report')}</Zone>}
    {layout.send&&<><div className="gap plain" aria-hidden="true">↓</div><Zone id="zone:send" title={`${first?at(data.flow.delivery_minutes)+' ':''}寄出`}>{Step('send')}</Zone></>}
    {!count(layout)&&<Empty title="還沒有任何步驟" text={wide?'從左邊拖進來，或直接按一下加入。':'按「＋ 加入」選第一個步驟。'}/>}
    {!wide&&<Button type="button" className="wide" secondary onClick={()=>setOpen('add')}><Plus size={16}/>加入</Button>}
    <Verdict check={check} send={layout.send}/>
   </div>
   {wide&&<Panel className="editor-block">{settings||<Empty title="選一個方塊" text="按一下方塊，就能改 prompt、資料、模型，或單獨試跑。"/>}</Panel>}
  </div>
  <DragOverlay dropAnimation={calm.matches?null:defaultDropAnimation}>{drag&&<div className="step-block held"><strong>{name(drag)}</strong><Kind kind={block(drag).kind}/></div>}</DragOverlay>
  {!wide&&open==='block'&&settings&&<Modal title={name(chosen)} className="big" onClose={()=>setOpen('')}><div className="card-body">{settings}</div></Modal>}
  {!wide&&open==='add'&&<Modal title="加入步驟" className="sheet" light onClose={()=>setOpen('')}><div className="card-body">{adding}</div></Modal>}
  {open==='role'&&<NewRole known={known} act={act} busy={busy} onClose={()=>setOpen('')} onMade={r=>{setOpen('');const next=moved(layout,r.id,r.kind==='objection'||!layout.layers.length?'gap:'+layout.layers.length:'layer:'+(layout.layers.length-1));change(next,`「${r.name}」加到${where(next,r.id)}`);pick(r.id)}}/>}
  {open==='times'&&flow&&<FlowSettings flow={flow} act={act} busy={busy} onClose={()=>setOpen('')} onGone={()=>go('ai/flows')}/>}
  {open==='versions'&&<Versions data={data} name={name} act={act} busy={busy} onClose={()=>setOpen('')} onLoad={l=>{change(l,'已載入這一版，存成草稿後再啟用');setOpen('')}}/>}
  {open==='trial'&&<TryAll id={id} layout={layout} check={check} onClose={()=>setOpen('')} onStart={()=>{setOpen('');shared.run()}}/>}
  {open==='activate'&&<Activate id={id} flow={data.flow} layout={layout} dirty={dirty} draft={data.draft} save={save} act={act} busy={busy} onClose={()=>setOpen('')}/>}
 </DndContext>
}

/** The block under the pointer before the layer it is in; with the keyboard the nearest place. */
function meet(x){
 if(!x.pointerCoordinates)return closestCenter({...x,droppableContainers:x.droppableContainers.filter(c=>!String(c.id).startsWith('at:'))})
 const hit=pointerWithin(x),inside=hit.filter(c=>String(c.id).startsWith('at:'));return inside.length?inside:hit
}
const sourcesOf=(data,layout,x)=>{const n=data.sources.filter(s=>s.step===x&&layout.sources.includes(s.id)).length;return n?`${n} 個來源`:'還沒有選來源'}

function Zone({id,title,side,lit,busy,empty,children}){
 const {setNodeRef,isOver}=useDroppable({id})
 return <section ref={setNodeRef} data-place={id} className={'layer'+(lit?' can-drop':busy?' closed':'')+(lit&&isOver?' over':'')} aria-label={title}><header><h3>{title}</h3>{side&&<small>{side}</small>}</header><div className="blocks">{React.Children.count(children)?children:empty&&<small className="muted">{empty}</small>}</div></section>
}
function Gap({n,text,lit}){
 const {setNodeRef,isOver}=useDroppable({id:'gap:'+n})
 return <div ref={setNodeRef} data-place={'gap:'+n} className={'gap'+(lit?' can-drop':'')+(lit&&isOver?' over':'')}>{lit?'＋ 放在這裡新增一層':<>↓{text&&` ${text}`}</>}</div>
}
function Before({id,on,children}){
 const {setNodeRef,isOver}=useDroppable({id});return <div ref={setNodeRef} data-place={id} className={'before'+(on&&isOver?' over':'')}>{children}</div>
}
function Block({id,b,line,chosen,movable,onOpen,tried}){
 const {setNodeRef,listeners,attributes,isDragging}=useDraggable({id,disabled:!movable})
 return <button type="button" ref={setNodeRef} data-block={id} className={'step-block'+(chosen?' chosen':'')+(isDragging?' away':'')+(movable?' movable':'')} aria-pressed={chosen} {...(movable?{...listeners,'aria-describedby':attributes['aria-describedby'],'aria-roledescription':'可以拖拉的方塊'}:{})} onClick={onOpen}>
  <strong title={b.name}>{b.name.replace(/（.*）$/,'')}</strong><Kind kind={b.kind}/><small>{line}</small>{(b.off||b.archived||b.gone||tried)&&<span className="marks">{b.gone?<Badge status="failed">已刪除</Badge>:b.archived?<Badge status="failed">已封存</Badge>:b.off&&<Badge status="pending">已停用，會跳過</Badge>}{tried&&<State state={tried}>試跑{tried==='passed'?'通過':'沒通過'}</State>}</span>}</button>
}

/** What can still be added, and where it goes when it is pressed instead of dragged. */
function AddList({layout,data,known,block,place,change,drag,say,onPick,onNew}){
 const n=layout.layers.length,[to,setTo]=useState(''),target=to&&(to.startsWith('gap')?Number(to.slice(4))<=n:Number(to.slice(6))<n)?to:n?'layer:'+(n-1):'gap:0'
 const free=x=>!has(layout,x),groups=[['資料',data.blocks.filter(b=>b.kind==='download'&&free(b.id))],['程式',data.blocks.filter(b=>b.kind==='program'&&b.id!=='monitor'&&free(b.id))],['AI 角色',[...data.blocks.filter(b=>b.id==='digest'&&free(b.id)),...known.roles.filter(r=>r.made&&!r.archived&&free(r.id)).map(r=>block(r.id))]],['彙整與寄出',data.blocks.filter(b=>(b.id==='report'||b.id==='send'&&layout.summary)&&free(b.id))]]
 const inside=[...layout.downloads,...layout.layers.flat(),...(layout.summary?['report']:[]),...(layout.send?['send']:[])]
 function add(b){
  if(b.id==='report'||b.id==='send'){change(moved(layout,b.id,''),`已加入「${b.name}」`);onPick(b.id);return}
  if(place(b.id,b.kind==='download'?'zone:downloads':target))onPick(b.id)
 }
 return <div className="add-list"><h2>可以加入</h2>{groups.map(([title,rows])=>!!rows.length&&<div key={title}><h3>{title}</h3>{rows.map(b=><Addable key={b.id} b={b} drag={drag&&b.id!=='report'&&b.id!=='send'} onAdd={()=>add(b)}/>)}</div>)}
  {groups.every(([,x])=>!x.length)&&<p className="small muted">現有的步驟都已經加入。</p>}
  <label className="field"><span>按一下時加到</span><select value={target} onChange={e=>setTo(e.target.value)}>{layout.layers.map((_,i)=><option key={i} value={'layer:'+i}>第 {i+1} 層</option>)}<option value={'gap:'+n}>{n?'最下面新的一層':'新的一層'}</option></select></label>
  <Button type="button" secondary className="wide" onClick={onNew}><Plus size={15}/>新增自訂角色</Button>
  {!!inside.length&&<details className="plain"><summary>已加入 {inside.length} 個</summary><ul className="small muted plain-list">{inside.map(x=><li key={x}>{block(x).name}</li>)}</ul></details>}</div>
}
function Addable({b,drag,onAdd}){
 const {setNodeRef,listeners,attributes,isDragging}=useDraggable({id:'new:'+b.id,disabled:!drag})
 return <button type="button" ref={setNodeRef} data-add={b.id} className={'addable'+(isDragging?' away':'')+(drag?' movable':'')} title={b.does} {...(drag?{...listeners,'aria-describedby':attributes['aria-describedby'],'aria-roledescription':'可以拖拉的方塊'}:{})} onClick={onAdd}><span>{b.name}</span><Plus size={15} aria-hidden="true"/></button>
}

/** Whether there is time, whether the limits allow it, and what has to be put right. */
function Verdict({check,send}){
 if(!check)return null
 const t=check.time
 return <div className="verdict">{!!check.problems.length&&<div className="notice error"><strong>啟用之前要先處理</strong><ul>{check.problems.map(x=><li key={x}>{x}</li>)}</ul></div>}
  {check.ai_steps>0&&<div className={'notice '+(t.enough?'good':'warn')}><strong>{check.ai_steps} 個 AI 步驟，通常 {span(t.typical)}，最慢 {span(t.slow)}。</strong> 資料截止到{send?'寄出':'最後期限'}有 {span(t.available)}{t.enough?'，來得及。':'，最慢的時候來不及：做不完的角色會跳過，彙整仍然準時開始。'}</div>}
  {check.limits.filter(x=>!x.enough).map(x=><div className="notice warn" key={x.kind+x.id}>{x.kind==='model'?'模型':'角色'}「{x.name}」一天需要 {x.needed} 次，目前上限 {x.limit} 次。{x.can_raise?'啟用時可以一起調高。':'這是付費模型，上限要到「設定 → 模型與成本」調整。'}</div>)}
  {check.notices.map(x=><Notice warn key={x}>{x}</Notice>)}</div>
}

// ---------- dialogs ----------
function TryAll({id,layout,check,onClose,onStart}){
 const [look,setLook]=useState(null),[error,setError]=useState('');useEffect(()=>{post(`/research-flows/${id}/trial/outlook`,{layout}).then(setLook).catch(e=>setError(e.message))},[])
 const wrong=check?.problems||[]
 return <Modal title="試跑整個流程" className="ask" onClose={onClose}><div className="form-stack">{!look&&!error&&<Loading/>}<ErrorBox message={error}/>
  {look&&<><p>照畫面上的編排，用現在的資料依序跑每一個 AI 步驟，改過的 prompt 用草稿。會問模型 {look.calls} 次，通常 {span(look.typical)}，最慢 {span(look.slow)}。</p><p className="small muted">用 {look.model||'家裡的免費模型'}；24 小時內還可以試 {look.left} 次。不會寄出、不會存成報告，也不占正式的額度。</p>{look.wait&&<Notice warn>{look.wait.message}</Notice>}</>}
  {!!wrong.length&&<div className="notice error"><ul>{wrong.map(x=><li key={x}>{x}</li>)}</ul></div>}
  <div className="modal-actions"><Button type="button" secondary onClick={onClose}>取消</Button><Button type="button" className="yuzu" disabled={!look||!!look.wait||!!wrong.length||look.left<look.calls} onClick={onStart}>開始試跑</Button></div></div></Modal>
}
function TrialResult({result,onClose,onOpen}){
 const asked=result.steps.filter(x=>x.kind==='ai')
 return <Panel className="trial-result" title={result.status==='done'?result.passed?`試跑通過：${asked.length} 個 AI 步驟都沒問題`:'試跑有步驟沒通過':result.message||'試跑停下來了'} action={<Button type="button" ghost onClick={onClose}>收起</Button>}>
  <div className="trial-steps">{result.steps.map(x=><details key={x.step} className="plain" open={x.status==='blocked'}><summary><strong>{x.name}</strong> <State state={x.status}/> {!!x.seconds&&<small>{span(x.seconds)}</small>}</summary>
   {x.output?<Handover output={x.output}/>:<Refused {...x}/>}{x.why&&x.output&&<p className="small muted">{x.why}</p>}{x.again&&<p className="small muted">{x.again_kind==='no_think'?'第一次思考太久，改成不思考再問了一次。':'第一次未通過檢查，附上原因請模型重寫了一次。'}</p>}{!!x.trimmed?.length&&<p className="small muted">已拿掉未通過檢查的部分（{x.trimmed.join('、')}）後採用。</p>}{!!x.absent?.length&&<p className="small muted">缺少的結果：{x.absent.join('、')}</p>}{leftOut(x.left_out)&&<p className="small muted">放不下而沒給模型看的資料：{leftOut(x.left_out)}</p>}
   <Button type="button" ghost onClick={()=>onOpen(x.step)}>打開這個方塊</Button></details>)}</div></Panel>
}
function Activate({id,flow,layout,dirty,draft,save,act,busy,onClose}){
 const [check,setCheck]=useState(null),[error,setError]=useState(''),[prompts,setPrompts]=useState([]),[raise,setRaise]=useState(true)
 useEffect(()=>{post(`/research-flows/${id}/check`,{layout}).then(x=>{setCheck(x);setPrompts(x.drafts.filter(d=>d.required||d.passed).map(d=>d.version_id))}).catch(e=>setError(e.message))},[])
 async function go(){
  setError('')
  try{await act(async()=>{const row=dirty||!draft?await save():draft;return post(`/research-flows/${id}/versions/${row.id}/activate`,{confirm:true,raise_limits:raise&&check.can_raise,prompts})},'已啟用，從下一次執行開始');onClose()}catch(e){setError(e.message)}
 }
 const short=check?.limits.filter(x=>!x.enough)||[],asks=check?.questions.filter(x=>!(raise&&short.some(l=>l.can_raise&&x.includes(`「${l.name}」`))))||[]
 return <Modal title={`啟用「${flow.name}」的新編排`} onClose={onClose}><div className="form-stack">{!check&&!error&&<Loading/>}
  {check&&<>{check.problems.length?<div className="notice error"><strong>還不能啟用</strong><ul>{check.problems.map(x=><li key={x}>{x}</li>)}</ul></div>:<p>下一次執行就會用這個編排。正在執行的不受影響，隨時可以從「版本」換回來。</p>}
   {!!check.drafts.length&&<fieldset className="plain-set"><legend>一起啟用的 prompt 草稿</legend>{check.drafts.map(d=><Check key={d.version_id} disabled={d.required} checked={prompts.includes(d.version_id)} onChange={e=>setPrompts(e.target.checked?[...prompts,d.version_id]:prompts.filter(x=>x!==d.version_id))}><b>{d.name}</b> 第 {d.version} 版（{d.scope?'只有這個流程':'共用'}）· {d.passed?'試跑通過':d.trial&&!d.trial.outdated?`試跑沒有通過：${d.trial.why||''}`:d.trial?'試跑之後改過':'還沒試跑'}{d.required&&'。這個角色還沒有別的 prompt，一定要一起啟用'}{!!d.also.length&&<small className="block muted">也會影響：{d.also.map(x=>x.name).join('、')}</small>}</Check>)}</fieldset>}
   {!!short.length&&check.can_raise&&<Check checked={raise} onChange={e=>setRaise(e.target.checked)}><b>把次數上限調到足夠</b>{short.filter(x=>x.can_raise).map(x=><small className="block" key={x.kind+x.id}>{x.kind==='model'?'模型':'角色'}「{x.name}」：{x.limit} → {x.raise_to} 次</small>)}</Check>}
   {asks.map(x=><Notice warn key={x}>{x}。</Notice>)}</>}
  <ErrorBox message={error}/><div className="modal-actions"><Button type="button" secondary onClick={onClose}>取消</Button><Button type="button" className="yuzu" busy={busy} disabled={!check||!!check.problems.length} onClick={go}>{asks.length?'我知道了，仍要啟用':'啟用'}</Button></div></div></Modal>
}
function Versions({data,name,act,busy,onClose,onLoad}){
 const [error,setError]=useState(''),NAME={active:'使用中',draft:'草稿',old:'舊版'},line=l=>[l.downloads?.length&&`下載 ${l.downloads.length} 項`,...(l.layers||[]).map(x=>x.map(name).join('＋')),l.summary&&name('report'),l.send&&'寄出'].filter(Boolean).join(' → ')
 async function use(x){if(!await ask(x.origin?'改回這個流程原本的步驟。現在這一版會留在這裡，之後可以再換回來。':'改用這一版的編排。現在這一版會留在這裡，之後可以再換回來。',{title:`換回第 ${x.version} 版`,yes:'換回這一版'}))return;setError('');try{await act(()=>post(`/research-flows/${data.flow.id}/versions/${x.id}/activate`,{confirm:true}),'已換回，從下一次執行開始');onClose()}catch(e){setError(e.message)}}
 async function drop(){if(!await ask('草稿的編排會刪除，使用中的版本不受影響。',{title:'放棄草稿',yes:'放棄草稿',danger:true}))return;try{await act(()=>del(`/research-flows/${data.flow.id}/draft`),'草稿已刪除');onClose()}catch(e){setError(e.message)}}
 return <Modal title={`${data.flow.name}的版本`} className="big" onClose={onClose}><div className="versions"><ErrorBox message={error}/>{!data.versions.length&&<p className="muted">還沒有改過編排，一直使用原本的步驟。</p>}{data.versions.map(x=><section key={x.id}><h3>第 {x.version} 版 <Badge status={x.status==='active'?'ok':x.status==='draft'?'pending':''}>{NAME[x.status]}</Badge><small className="muted">{x.created_by||'—'} · {when(x.updated_at||x.created_at)}</small></h3>
  {(x.note||x.origin)&&<p className="small">{x.note||'原本的步驟'}</p>}<p className="small muted">{line(x.layout)}</p>{x.trial&&<p className="small muted">試跑：{x.trial.status==='passed'?'通過':'沒有全部通過'}（{when(x.trial.at)}）</p>}
  <div className="row-actions">{x.status==='old'&&<Button type="button" secondary className="small" busy={busy} onClick={()=>use(x)}>換回這一版</Button>}{x.status==='draft'?<Button type="button" ghost disabled={busy} onClick={drop}>放棄草稿</Button>:<Button type="button" ghost onClick={()=>onLoad({...EMPTY,...x.layout})}>拿來修改</Button>}</div></section>)}</div></Modal>
}
