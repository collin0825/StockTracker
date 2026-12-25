import React,{useContext,useEffect,useState} from 'react'
import {Copy,KeyRound,Plus,RefreshCw,Trash2} from 'lucide-react'
import {api,post,put,fmt,dateTime} from './api'
import {when} from './ai-parts'
import {ask,Badge,Button,Can,Check,DataTable,ErrorBox,Failed,Field,FirstOf,Heading,Loading,Modal,Notice,Panel,Rights,Space,TabBar,Tile,useLoad} from './components'
import {AccountNote,Amount,kindLabel,money} from './money'
import {AccountAccess} from './family-page'
import {CURRENCIES} from './quick-entry'
import {useTab} from './site'

const del=path=>api(path,{method:'DELETE'}),today=()=>new Date(Date.now()+8*3600e3).toISOString().slice(0,10)
const KIND={expense:'支出',income:'收入',transfer:'轉帳'}

function AccountForm({initial,onClose,act}){
 const space=useContext(Space)
 const [form,setForm]=useState(initial||{name:'',kind:'bank',currency:'TWD',opening_balance:0,opening_date:today(),card_aliases:[],statement_day:null,due_day:null,archived:false}),[secret,setSecret]=useState(null),[error,setError]=useState('')
 const set=(k,v)=>setForm(f=>({...f,[k]:v}))
 return <Modal title={initial?'編輯帳戶':'新增帳戶'} onClose={onClose}><form className="form-stack" onSubmit={async e=>{e.preventDefault();setError('');const body={name:form.name,kind:form.kind,currency:form.currency,opening_balance:Number(form.opening_balance)||0,opening_date:form.opening_date||null,card_aliases:form.card_aliases.filter(Boolean),statement_day:form.statement_day||null,due_day:form.due_day||null,archived:!!form.archived,...space.personal&&form.kind==='credit_card'?{remind_due:!!(form.remind_due&&form.due_day)}:{},...initial?{version:initial.version}:{}};const save=async()=>{const a=await(initial?put('/ledger/accounts/'+initial.id,body):post('/ledger/accounts',body));if(secret!==null&&form.kind==='credit_card')await put(`/ledger/accounts/${a.id}/statement-password`,{password:secret});return a};try{await act(save,'帳戶已保存');onClose()}catch(x){setError(x.message)}}}>
  <ErrorBox message={error}/><div className="form-grid"><Field label="名稱"><input required value={form.name} onChange={e=>set('name',e.target.value)}/></Field><Field label="類型"><select value={form.kind} onChange={e=>set('kind',e.target.value)}>{Object.entries(kindLabel).map(([k,l])=><option key={k} value={k}>{l}</option>)}</select></Field></div>
  <Field label="幣別" hint={initial?'已有交易的帳戶不能更改幣別':'外幣帳戶以原幣記帳，淨值依台銀牌告中價換算成新台幣'}><select value={form.currency} onChange={e=>set('currency',e.target.value)}>{CURRENCIES.map(c=><option key={c} value={c}>{c}</option>)}</select></Field>
  <div className="form-grid"><Field label={form.kind==='credit_card'?'期初未繳金額':'期初餘額'}><input type="number" step="0.01" value={form.opening_balance} onChange={e=>set('opening_balance',e.target.value)}/></Field><Field label="期初日期" hint="此日之前的交易不計入餘額"><input type="date" value={form.opening_date||''} onChange={e=>set('opening_date',e.target.value)}/></Field></div>
  <Field label="Apple 錢包卡片名稱" hint="捷徑送來的 card 欄位與此相符時自動歸到這個帳戶；多個名稱用逗號分隔"><input value={form.card_aliases.join(',')} onChange={e=>set('card_aliases',e.target.value.split(',').map(x=>x.trim()))}/></Field>
  {form.kind==='credit_card'&&<div className="form-grid"><Field label="結帳日"><input type="number" min="1" max="31" value={form.statement_day||''} onChange={e=>set('statement_day',+e.target.value||null)}/></Field><Field label="繳款日"><input type="number" min="1" max="31" value={form.due_day||''} onChange={e=>set('due_day',+e.target.value||null)}/></Field></div>}
  {form.kind==='credit_card'&&<Field label="帳單 PDF 密碼" hint={secret===''&&initial?.statement_password?'保存後會移除密碼':'多半是身分證字號或生日。加密保存，只用來打開帳單，存好後不會再顯示'}><div className="input-row"><input type="password" name="statement-password" autoComplete="off" maxLength={100} value={secret||''} placeholder={initial?.statement_password&&secret===null?'已儲存；輸入新的可以更換':'沒有密碼就留空'} onChange={e=>setSecret(e.target.value||(initial?.statement_password?null:''))}/>{initial?.statement_password&&<Button type="button" ghost onClick={()=>setSecret(secret===''?null:'')}>{secret===''?'復原':'移除'}</Button>}</div></Field>}
  {form.kind==='credit_card'&&space.personal&&<div className="field"><Check checked={!!(form.remind_due&&form.due_day)} disabled={!form.due_day} onChange={e=>set('remind_due',e.target.checked)}>提醒我繳款</Check><small>{form.due_day?'每個月繳款日提醒，預設三天前和當天早上九點；到「提醒」可以改時間、填金額。':'先填繳款日，才能打開。'}</small></div>}
  {initial&&<Check checked={!!form.archived} onChange={e=>set('archived',e.target.checked)}>封存（不計入淨值）</Check>}<div className="modal-actions"><Button type="submit" className="yuzu">保存</Button></div></form></Modal>
}

function RouteEditor({label,value,providers,onChange}){
 const local=providers.filter(p=>p.kind==='ollama'),cloud=providers.filter(p=>p.kind!=='ollama')
 return <fieldset className="route"><legend>{label}</legend><Field label="模式"><select value={value.llm_mode} onChange={e=>onChange({...value,llm_mode:e.target.value})}><option value="off">關閉（只用商家記憶，其餘進待審核）</option><option value="local_only">只用地端</option><option value="local_then_cloud">地端優先，失敗改雲端</option><option value="cloud_only">只用雲端</option></select></Field>
  {value.llm_mode!=='off'&&<div className="form-grid">{value.llm_mode!=='cloud_only'&&<Field label="地端模型"><select value={value.local_provider_id||''} onChange={e=>onChange({...value,local_provider_id:e.target.value||null})}><option value="">選擇</option>{local.map(p=><option key={p.id} value={p.id}>{p.name} · {p.model||'未設定'}</option>)}</select></Field>}{value.llm_mode!=='local_only'&&<Field label="雲端模型"><select value={value.cloud_provider_id||''} onChange={e=>onChange({...value,cloud_provider_id:e.target.value||null})}><option value="">選擇</option>{cloud.map(p=><option key={p.id} value={p.id}>{p.name} · {p.model||'未設定'}</option>)}</select></Field>}</div>}</fieldset>
}

function Accounts({data,spaces,me,act}){
 const can=useContext(Rights),space=useContext(Space),[access,setAccess]=useState(null),[editing,setEditing]=useState(null)
 const names=x=>(x.grants||[]).filter(g=>g.kind==='space').map(g=>spaces.find(s=>s.id===g.id)?.name).filter(Boolean)
 const notes=x=>[names(x).length&&`已分享給 ${names(x).join('、')}`,x.grants?.some(g=>g.kind==='user')&&'對部分成員限制',x.statement_password&&'已存帳單密碼',x.remind_due&&x.due_day&&`每月 ${x.due_day} 日提醒繳款`].filter(Boolean).join(' · ')
 const state=x=><Badge status={x.archived?undefined:'ok'}>{x.archived?'封存':'使用中'}</Badge>
 return <><Panel title="帳戶" description="填了 Apple 錢包卡片名稱，捷徑送來的付款會自動歸到帳戶。" action={<Button needs="manage" className="yuzu" onClick={()=>setEditing({})}><Plus size={15}/>新增帳戶</Button>}>
  <DataTable rows={data} empty="尚未建立帳戶。" more={x=>x.name} card={x=>({title:<>{x.name}{x.archived&&state(x)}</>,sub:<>{kindLabel[x.kind]}{(x.card_aliases||[]).length>0&&' · '+x.card_aliases.join('、')}{notes(x)&&' · '+notes(x)}<AccountNote x={x}/></>,value:<Amount value={x.balance} currency={x.currency} twd={x.balance_twd}/>})} columns={[
   {label:'名稱',render:x=><div><strong>{x.name}</strong><AccountNote x={x}/>{notes(x)&&<small className="block muted">{notes(x)}</small>}</div>},{label:'類型',render:x=>kindLabel[x.kind]},{label:'錢包卡片名稱',render:x=>(x.card_aliases||[]).join('、')||'—'},
   {at:'num',label:'餘額',render:x=><Amount value={x.balance} currency={x.currency} twd={x.balance_twd}/>},{label:'狀態',render:state},
   {at:'do',label:'',render:x=>!x.shared_by&&<div className="row-actions">{x.access==='full'&&<Button needs="manage" ghost onClick={()=>setEditing(x)}>編輯</Button>}{can('ledger:write')&&(space.personal?spaces.some(s=>!s.archived):true)&&<Button ghost onClick={()=>setAccess(x)}>{space.personal?'分享給家人':can('own')?'誰看得到・持分':'我的持分'}</Button>}</div>}]}/></Panel>
  {access&&<AccountAccess account={access} spaces={spaces} me={me} act={act} onClose={()=>setAccess(null)}/>}
  {editing&&<AccountForm initial={editing.id?editing:null} onClose={()=>setEditing(null)} act={act}/>}</>
}

function Categories({data,act}){
 const can=useContext(Rights)('manage'),none={name:'',parent_id:'',kind:'expense',monthly_budget:''},[cat,setCat]=useState(none)
 const save=(x,change,message)=>act(()=>put('/ledger/categories/'+x.id,{name:x.name,parent_id:x.parent_id,kind:x.kind,monthly_budget:x.monthly_budget,description:x.description,sort:x.sort,archived:x.archived,version:x.version,...change}),message).catch(()=>{})
 return <Panel title="分類與月預算" description="大類的預算包含它的子分類；留空就不追蹤。">
  <Can needs="manage"><form className="line-form" onSubmit={e=>{e.preventDefault();act(()=>post('/ledger/categories',{...cat,parent_id:cat.parent_id||null,monthly_budget:cat.monthly_budget===''?null:Number(cat.monthly_budget)}),'已新增分類').then(()=>setCat(none)).catch(()=>{})}}>
   <Field label="新分類"><input required value={cat.name} onChange={e=>setCat({...cat,name:e.target.value})}/></Field>
   <Field label="放在"><select value={cat.parent_id} onChange={e=>setCat({...cat,parent_id:e.target.value})}><option value="">（大類）</option>{(data||[]).filter(c=>!c.parent_id).map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
   <Field label="類型"><select value={cat.kind} onChange={e=>setCat({...cat,kind:e.target.value})}>{Object.entries(KIND).map(([k,l])=><option key={k} value={k}>{l}</option>)}</select></Field>
   <Field label="月預算"><input type="number" min="0" placeholder="不追蹤" value={cat.monthly_budget} onChange={e=>setCat({...cat,monthly_budget:e.target.value})}/></Field>
   <Button type="submit" className="yuzu"><Plus size={15}/>新增</Button></form></Can>
  <DataTable rows={data} cards="budget-cards" columns={[{at:'what',label:'分類',render:x=><span className={x.parent_id?'sub-category':'category-name'}>{x.name}</span>},{at:'sort',label:'類型',render:x=>KIND[x.kind]},{at:'about',label:'說明',key:'description'},
   {at:'budget',label:'月預算',render:x=>x.kind!=='expense'?<span className="muted">—</span>:!can?x.monthly_budget==null?<span className="muted">不追蹤</span>:money(x.monthly_budget):<input key={x.version} type="number" min="0" aria-label={x.name+' 的月預算'} defaultValue={x.monthly_budget??''} placeholder="不追蹤" onBlur={e=>{const v=e.target.value===''?null:Number(e.target.value);if(v!==(x.monthly_budget??null))save(x,{monthly_budget:v},'預算已保存')}}/>},
   {at:'on',label:'',render:x=><Check disabled={!can} checked={!x.archived} onChange={e=>save(x,{archived:!e.target.checked},'已更新')}>使用中</Check>}]}/></Panel>
}

function Holdings({data,act}){
 const can=useContext(Rights)('wealth:write'),none={instrument_id:'',quantity:'',avg_cost:''},[hold,setHold]=useState(none)
 const remove=x=><button type="button" className="icon-button" aria-label={'刪除 '+x.name} onClick={async()=>await ask(`刪除持股「${x.code} ${x.name}」？`,{yes:'刪除',danger:true})&&act(()=>del('/wealth/holdings/'+x.id),'已刪除').catch(()=>{})}><Trash2 size={15}/></button>
 return <Panel title="實盤持股" description="以最近收盤價計入淨值。股數填 0 代表出清。">
  <Can needs="wealth:write"><form className="line-form three" onSubmit={e=>{e.preventDefault();act(()=>put('/wealth/holdings',{instrument_id:hold.instrument_id,quantity:Number(hold.quantity),avg_cost:Number(hold.avg_cost)||0}),'持股已保存').then(()=>setHold(none)).catch(()=>{})}}>
   <Field label="代號"><input required placeholder="例如 0050" value={hold.instrument_id} onChange={e=>setHold({...hold,instrument_id:e.target.value})}/></Field>
   <Field label="股數"><input required type="number" min="0" value={hold.quantity} onChange={e=>setHold({...hold,quantity:e.target.value})}/></Field>
   <Field label="平均成本"><input type="number" min="0" step="0.01" value={hold.avg_cost} onChange={e=>setHold({...hold,avg_cost:e.target.value})}/></Field>
   <Button type="submit" className="yuzu">儲存</Button></form></Can>
  <DataTable rows={data} empty="尚未登錄持股。" card={x=>({title:<>{x.name} <span className="muted">{x.code}</span></>,sub:`${fmt(x.quantity)} 股 · 成本 ${fmt(x.avg_cost,2)} · 收盤 ${x.price?`${fmt(x.price,2)}（${x.price_date.slice(5)}）`:'—'}`,value:money(x.market_value),action:can&&remove(x)})} columns={[{label:'標的',render:x=><strong>{x.code} {x.name}</strong>},{at:'num',label:'股數',render:x=>fmt(x.quantity)},{at:'num',label:'成本',render:x=>fmt(x.avg_cost,2)},{at:'num',label:'收盤',render:x=>x.price?<>{fmt(x.price,2)} <small className="muted">{x.price_date}</small></>:'—'},{at:'num',label:'市值',render:x=>money(x.market_value)},...can?[{at:'do',label:'',render:remove}]:[]]}/></Panel>
}

// The AI route, thresholds and embedding server are shared by everyone, so only admins see and change them.
function Ai({refresh,act}){
 const {data:settings}=useLoad('/ledger/settings',refresh),{data:providers}=useLoad('/llm/providers',refresh),{data:embedding}=useLoad('/ledger/embedding/status',refresh),[config,setConfig]=useState(null)
 useEffect(()=>{if(settings)setConfig(settings)},[settings])
 if(!config)return <Panel title="分類與顧問模型"><Loading/></Panel>
 const set=change=>setConfig({...config,...change}),number=(label,key,rest,hint)=><Field label={label} hint={hint}><input type="number" {...rest} value={config[key]} onChange={e=>set({[key]:+e.target.value})}/></Field>
 return <div className="two-columns"><Panel title="分類與顧問模型" description="用量和費用算在「模型與成本」的上限內。"><form className="form-stack" onSubmit={e=>{e.preventDefault();act(()=>put('/ledger/settings',config),'設定已保存').catch(()=>{})}}>
   <RouteEditor label="A9 記帳分類" value={config.classify_route} providers={providers||[]} onChange={v=>set({classify_route:v})}/>
   <RouteEditor label="A10 AI 財務顧問與策略草稿（所有人共用）" value={config.advisor_route} providers={providers||[]} onChange={v=>set({advisor_route:v})}/>
   <div className="form-grid">{number('向量相似門檻','similarity_threshold',{step:.01,min:.5,max:.99},'0.85 以上幾乎都是同商家')}{number('待審核門檻','review_threshold',{step:.05,min:0,max:1},'模型信心低於此值就進待審核')}
    {number('對帳日期容許（天）','match_window_days',{min:0,max:10})}<Field label="預算提醒門檻" hint="逗號分隔，如 0.8,1"><input defaultValue={config.budget_alert_levels.join(',')} onBlur={e=>set({budget_alert_levels:e.target.value.split(',').map(Number).filter(x=>x>0)})}/></Field></div>
   <Check checked={config.memorize_llm} onChange={e=>set({memorize_llm:e.target.checked})}>模型高信心結果也寫入商家記憶（下次零成本）</Check>
   <Check checked={config.budget_alerts} onChange={e=>set({budget_alerts:e.target.checked})}>開放預算提醒（每天 21:00，由每個人自己的 Telegram 發送）</Check>
   <Button type="submit" className="yuzu">保存設定</Button></form></Panel>
  <Panel title="Embedding server（bge-m3）" action={embedding&&<Badge status={embedding.ok?'ok':'error'}>{embedding.ok?'連線正常':'無法使用'}</Badge>}>{!embedding?<Loading/>:<div className="card-body">
   <div className="tiles"><Tile label="模型">{embedding.model||'—'}</Tile><Tile label="維度">{embedding.dimensions||'—'}</Tile><Tile label="延遲">{embedding.latency_ms!=null?embedding.latency_ms+' ms':'—'}</Tile><Tile label="主機">{embedding.host||'—'}</Tile>
    <Tile label="商家記憶">{fmt(embedding.memory?.embedded??0)}<small>{embedding.memory?.missing??0} 個待補</small></Tile><Tile label="公告與新聞段落">{fmt(embedding.document_chunks?.embedded??0)}<small>{embedding.document_chunks?.missing??0} 個待補</small></Tile></div>
   {embedding.message&&<Notice warn={!embedding.ok}>{embedding.message}</Notice>}
   <p className="small muted">停機時只會跳過相似比對，交易不會遺失。</p>
   <div className="row-actions"><Button secondary onClick={()=>act(()=>post('/market/rag/index'),'已排入 RAG 索引').catch(()=>{})}><RefreshCw size={15}/>索引新公告與新聞</Button><Button ghost onClick={async()=>await ask('換了 embedding 模型才需要重算。清除所有向量並重新計算？',{yes:'重算',danger:true})&&act(()=>post('/ledger/embeddings/rebuild'),'已排入重算').catch(()=>{})}>重算全部向量</Button></div></div>}</Panel></div>
}

function Memory({data,act}){
 const can=useContext(Rights)('manage'),from=x=>x.source==='user'?'手動':'模型'
 const remove=x=><button type="button" className="icon-button" aria-label={'刪除 '+x.merchant_norm} onClick={()=>act(()=>del('/ledger/memory/'+x.id),'已刪除').catch(()=>{})}><Trash2 size={15}/></button>
 return <Panel title="商家記憶" description="改過分類的商家會記在這裡；刪除後，下次重新判斷。">{!data?<Loading/>:<FirstOf all={data} few={20} unit="個商家">{rows=><DataTable rows={rows} empty="還沒有商家記憶。" card={x=>({title:x.merchant_norm,sub:`${x.category_name} · ${from(x)} · 命中 ${x.hits} 次${x.embedded?'':' · 向量待補'} · ${x.sample_raw}`,action:can&&remove(x)})} columns={[{label:'商家',render:x=><div><strong>{x.merchant_norm}</strong><small className="block muted">{x.sample_raw}</small></div>},{label:'分類',key:'category_name'},{label:'來源',render:from},{at:'num',label:'命中',key:'hits'},{label:'向量',render:x=>x.embedded?'✓':'待補'},...can?[{at:'do',label:'',render:remove}]:[]]}/>}</FirstOf>}</Panel>
}

function Keys({data,spaces,act}){
 const space=useContext(Space),[made,setMade]=useState(null),into=x=>!x.space_id?'個人':spaces.find(s=>s.id===x.space_id)?.name||'個人',state=x=>x.revoked_at?<Badge status="error">已撤銷</Badge>:<Badge status="ok">有效</Badge>
 const revoke=x=>!x.revoked_at&&<Button ghost onClick={async()=>await ask('撤銷後此金鑰立即失效。',{yes:'撤銷',danger:true})&&act(()=>del('/ledger/webhook-keys/'+x.id),'已撤銷').catch(()=>{})}>撤銷</Button>
 return <Panel title="Apple Pay 金鑰" description="iPhone 的捷徑用它把付款送進來。設定步驟在 docs/apple-pay-shortcut.md。" action={<Button className="yuzu" onClick={()=>act(()=>post('/ledger/webhook-keys',{name:'iPhone '+today(),space_id:space.personal?null:space.id}),'已產生金鑰').then(setMade).catch(()=>{})}><KeyRound size={15}/>產生新金鑰</Button>}>
  {(made||!space.personal)&&<div className="card-body">{made&&<div className="notice good"><strong>只顯示這一次：</strong> <code className="secret">{made.api_key}</code> <Button ghost onClick={()=>navigator.clipboard?.writeText(made.api_key)}><Copy size={14}/>複製</Button></div>}
   {!space.personal&&<Notice>在這裡產生的金鑰會把付款記到「{space.name}」，成員都看得到。要記到自己的帳本，請先切回「個人」再產生。若你之後不能在這本帳記帳，付款會改記到你的個人帳本，不會遺失。</Notice>}</div>}
  <DataTable rows={data} empty="尚未產生金鑰。" card={x=>({title:<>{x.name}{state(x)}</>,sub:<>記到 {into(x)} · <code>{x.prefix}…</code> · {when(x.created_at)} 建立 · {x.last_used_at?when(x.last_used_at)+' 使用':'尚未使用'}</>,action:revoke(x)})} columns={[{label:'名稱',render:x=><strong>{x.name}</strong>},{label:'記到',render:into},{label:'前綴',render:x=><code>{x.prefix}…</code>},{label:'建立',render:x=>dateTime(x.created_at)},{label:'最後使用',render:x=>x.last_used_at?dateTime(x.last_used_at):'尚未使用'},{label:'狀態',render:state},{at:'do',label:'',render:revoke}]}/></Panel>
}

export function LedgerSettings(props){
 const can=useContext(Rights),{refresh,act,spaces,me}=props
 const tabs=[['accounts','帳戶'],['categories','分類與預算'],...can('wealth:read')?[['holdings','實盤持股']]:[],...me?.role==='admin'?[['ai','AI 分類與顧問']]:[],['memory','商家記憶'],...can('add')?[['keys','Apple Pay 金鑰']]:[]],[tab,setTab]=useTab(tabs.map(x=>x[0]))
 const from={accounts:'/ledger/accounts',categories:'/ledger/categories',holdings:'/wealth/holdings',memory:'/ledger/memory',keys:'/ledger/webhook-keys'}[tab]
 return <><Heading/><TabBar pill label="記帳設定" items={tabs.map(([id,name])=>({id,name}))} current={tab} onPick={setTab}/>
  {tab==='ai'?<Ai refresh={refresh} act={act}/>:<Part key={tab} path={from} refresh={refresh}>{data=>{const its={data,spaces,me,act};return tab==='accounts'?<Accounts {...its}/>:tab==='categories'?<Categories {...its}/>:tab==='holdings'?<Holdings {...its}/>:tab==='memory'?<Memory {...its}/>:<Keys {...its}/>}}</Part>}</>
}
function Part({path,refresh,children}){const {data,error}=useLoad(path,refresh);return error&&!data?<Failed message={error}/>:children(data)}
