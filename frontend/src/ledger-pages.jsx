import React,{useContext,useRef,useState} from 'react'
import {Check as CheckIcon,Upload,PencilLine,Sparkles,Trash2,RefreshCw,Plus,Search,X,Users} from 'lucide-react'
import {api,post,patch,waitJob,fmt,dateTime} from './api'
import {ask,Heading,TabBar,Button,Field,Check,Badge,Empty,ErrorBox,Loading,Notice,Panel,Stat,Modal,DataTable,Rights,Space,useLoad} from './components'
import {Amount,BudgetBars,HiddenPart,SIGN,Unconverted,budgetTotal,inCurrency,kindLabel,money} from './money'
import {Balances,ShareDialog,SplitEditor,SplitNote} from './split-panel'
import {ReceiptItemsEditor,cleanReceiptItems,receiptSummary} from './receipt'
import {usable} from './offline'
import {useTab} from './site'
import {FilePicker,OtherBill,Reading,STATUS,StatementReview,Unlock,isCsv,signed,useStatement} from './statement'
import {SpendingCalendar,CategoryDonut,colorIn,groupSpending} from './spending-charts'

const del=path=>api(path,{method:'DELETE'})
const today=()=>new Date(Date.now()+8*3600e3).toISOString().slice(0,10)
const thisMonth=()=>today().slice(0,7)
// Where an entry came from, and how it got its category.
const SOURCE={manual:'手動',applepay:'Apple Pay',statement:'帳單匯入',shared:'分享'},LEARNED={memory_exact:'商家記憶',memory_vector:'相似商家',llm_local:'地端模型',llm_cloud:'雲端模型',rule:'規則'}

function CategorySelect({categories,value,onChange,kind,empty='選擇分類'}){return <select value={value||''} onChange={e=>onChange(e.target.value)} aria-label="分類"><option value="">{empty}</option>{categories.filter(c=>!c.archived&&(!kind||kind==='transfer'||c.kind===kind)&&!categories.some(x=>x.parent_id===c.id)).map(c=><option key={c.id} value={c.id}>{c.path}</option>)}</select>}

export function Ledger(props){
 const [month,choose]=useState(thisMonth()),[q,setQ]=useState(''),[status,setStatus]=useState(''),[day,setDay]=useState(''),[part,setPart]=useState(''),list=useRef(null),can=useContext(Rights),canWrite=can('edit_own'),space=useContext(Space),[splitting,setSplitting]=useState(null),[sharing,setSharing]=useState(null),[editing,edit]=useState(null)
 // Shared purchases count with one's own part, like in the charts above.
 const counts=x=>(x.currency==='TWD'?Number(x.amount):Number(x.amount_twd||0))*(x.shared?x.shared.own_amount/x.amount:1),mayShare=space.personal&&props.spaces.some(s=>!s.archived&&s.can.includes('add'))
 const by=x=>space.personal?'':(x.created_by===props.me.id?'你':space.members.find(m=>m.user_id===x.created_by)?.display_name||'')
 const setMonth=v=>{if(v){choose(v);setDay('');setPart('')}}
 const [y,m]=month.split('-').map(Number),end=new Date(Date.UTC(y,m,0)).toISOString().slice(0,10)
 const {data:summary}=useLoad('/ledger/summary?month='+month,props.refresh)
 const {data:categories}=useLoad('/ledger/categories',props.refresh)
 const groups=groupSpending(summary?.by_category,categories),group=groups.find(g=>g.key===part)
 // The charts count spending only, so a list opened from them does too: their sums must agree.
 const chosen=group?'&category_id='+group.ids.join(','):'',only=day||group?'&direction=expense':''
 const {data:rows,error}=useLoad(`/ledger/transactions?start=${day||month+'-01'}&end=${day||end}&limit=1000${only}${chosen}${status?'&status='+status:''}${q?'&q='+encodeURIComponent(q):''}`,props.refresh)
 const show=()=>list.current?.scrollIntoView({behavior:'smooth',block:'start'}),sum=(rows||[]).reduce((s,x)=>s+counts(x),0)
 const {data:accounts}=useLoad('/ledger/accounts',props.refresh),at=id=>accounts?.find(a=>a.id===id)
 const spent=(summary?.by_category||[]).reduce((s,x)=>s+x.amount,0)
 const budget=budgetTotal(summary?.budgets),color=colorIn(groups,categories),top=groups[0],often=summary?.top_merchants?.[0],place=x=>x.direction==='transfer'&&x.counter_account_id?`${at(x.account_id)?.name||'未指定'} → ${at(x.counter_account_id)?.name||'其他帳戶'}`:at(x.account_id)?.name||x.card_label||'未指定帳戶'
 async function remove(x){if(await ask(x.shared?'只刪除你個人帳本的這一筆？共用帳本那一份會留著；要一起拿掉，請先取消分享。':space.personal?`刪除「${x.merchant_raw}」這筆交易？`:`刪除「${x.merchant_raw}」這筆交易？這本帳的成員都會看到你刪除了它。`,{yes:'刪除',danger:true}))props.act(()=>del('/ledger/transactions/'+x.id+'?version='+x.version),'已刪除').catch(()=>{})}
 const time=x=>dateTime(x.occurred_at).slice(5,-3),table=[{at:'when',label:'時間',render:time},
  {at:'what',label:'商家與帳戶',render:x=><div><strong>{x.merchant_raw}</strong><small className="block muted"><span className="in-card">{time(x)} · </span>{place(x)}{x.is_reconciled?' · 已對帳':''}{by(x)&&<span className="recorded-by">{by(x)} 記</span>}</small>{x.note&&<small className="block muted">{x.note}</small>}<SplitNote tx={x} me={props.me}/></div>},
  {at:'category',label:'分類',render:x=>canWrite&&x.editable?<CategorySelect categories={categories||[]} kind={x.direction} value={x.category_id} onChange={v=>v&&props.act(()=>patch('/ledger/transactions/'+x.id,{category_id:v,version:x.version}),'已更新分類並記住此商家').catch(()=>{})}/>:x.category_name||'未分類'},
  {at:'source',label:'來源',render:x=><Badge status={x.status==='classified'?'ok':x.status==='needs_review'?'pending':'running'}>{[SOURCE[x.source],x.status==='classified'?LEARNED[x.classify_source]:x.status==='needs_review'?'待審核':'分類中',x.status==='classified'&&x.ai_confidence!=null&&x.classify_source!=='memory_exact'?Math.round(x.ai_confidence*100)+'%':''].filter(Boolean).join(' · ')}</Badge>},
  {at:'amount',label:'金額',render:x=><b><Amount value={x.amount} currency={x.currency} twd={x.amount_twd} billed={x.billed} arrived={x.counter_amount&&inCurrency(x.counter_amount,at(x.counter_account_id)?.currency)} sign={SIGN[x.direction]}/></b>},
  ...!canWrite?[]:[{at:'do',label:'',render:x=>x.editable&&<div className="row-actions"><button className="icon-button" aria-label={'編輯 '+x.merchant_raw} title="編輯" onClick={()=>edit(x)}><PencilLine size={16}/></button>{x.direction!=='transfer'&&(space.personal?mayShare||x.shared:space.members.filter(m=>!m.left).length>1||x.paid_by)&&<button className="icon-button" aria-label={space.personal?'分享到共用帳本':'分帳'} title={space.personal?'分享到共用帳本':'分帳'} onClick={()=>space.personal?setSharing(x):setSplitting(x)}><Users size={16}/></button>}<button className="icon-button" aria-label="刪除交易" title="刪除" onClick={()=>remove(x)}><Trash2 size={16}/></button></div>}]]
 return <><Heading><input type="month" value={month} onChange={e=>setMonth(e.target.value)} aria-label="月份"/><Button needs="add" className="yuzu desktop-only" onClick={props.add}><Plus size={15}/>記一筆</Button></Heading>
  <ErrorBox message={error}/><Unconverted count={summary?.unconverted}/><HiddenPart hidden={summary?.hidden}/>
  <div className="stats-row"><Stat label={`${y} 年 ${m} 月支出`} value={summary?money(spent):'…'} detail={(summary?.by_category||[]).reduce((s,x)=>s+x.count,0)+' 筆'}/><Stat label="待審核" value={(summary?.counts?.needs_review||0)+' 筆'} detail={(summary?.counts?.pending||0)+' 筆分類中'}/><Stat label="最高分類" value={top?.name||'—'} detail={top?`${money(top.amount)}（${Math.round(top.amount/spent*100)}%）`:''}/><Stat label="剩餘預算" value={budget?money(budget.left):'—'} detail={budget?`總預算 ${money(budget.budget)}（已用 ${Math.round(budget.ratio*100)}%）`:'還沒有設定預算'}/></div>
  <div className="two-columns"><Panel title="每天的支出"><SpendingCalendar month={month} days={summary?.by_day} selected={day} onSelect={setDay} onShow={show}/></Panel>
   <Panel title="花在哪裡" description={often?.count>1?`最常消費：${often.merchant}（${often.count} 次）`:''}>{groups.length?<><CategoryDonut groups={groups} selected={part} onSelect={setPart}/>{group&&<div className="calendar-foot padded"><span>{group.count} 筆 · {money(group.amount)}</span><button type="button" className="text-button" onClick={show}>看交易</button></div>}
    <details className="padded"><summary>全部分類的金額</summary><DataTable rows={summary?.by_category||[]} columns={[{label:'分類',key:'category'},{at:'num',label:'金額',render:x=>money(x.amount)},{at:'num',label:'占比',render:x=>spent?Math.round(x.amount/spent*100)+'%':'—'},{at:'num',label:'筆數',key:'count'}]}/></details></>:<Empty title="這個月還沒有支出"/>}</Panel></div>
  {!space.personal&&<Balances month={month} refresh={props.refresh} act={props.act} me={props.me}/>}
  <details className="disclosure"><summary>預算{budget?`：用了 ${Math.round(budget.ratio*100)}%，還有 ${money(budget.left)}`:''}</summary><div className="padded"><BudgetBars rows={summary?.budgets} colorOf={r=>color(r.category_id)} action={<Button needs="manage" secondary onClick={()=>props.go('settings/ledger/categories')}>設定預算</Button>}/></div></details>
  <div ref={list} className="scroll-target"/><Panel title={<>交易明細{rows&&<Badge>{rows.length} 筆</Badge>}</>} action={<div className="panel-tools"><div className="tabs" role="group" aria-label="狀態">{[['','全部'],['needs_review','待審核'],['pending','分類中'],['classified','已分類']].map(([k,l])=><button type="button" key={k} aria-pressed={status===k} onClick={()=>setStatus(k)}>{l}</button>)}</div><input type="search" placeholder="搜尋商家或備註" aria-label="搜尋商家或備註" value={q} onChange={e=>setQ(e.target.value)}/></div>}>{(day||group)&&<div className="active-filters">{day&&<button type="button" onClick={()=>setDay('')}>{Number(day.slice(5,7))}/{Number(day.slice(8))}<X size={13} aria-label="取消日期"/></button>}{group&&<button type="button" onClick={()=>setPart('')}>{group.name}<X size={13} aria-label="取消分類"/></button>}<span>{rows?`${rows.length} 筆支出 · ${money(sum)}`:'讀取中…'}</span></div>}
   <DataTable cards="tx-cards" rows={rows} empty={day||group||status||q?'沒有符合的交易。':'這個月份沒有交易。'} columns={table}/></Panel>
  {editing&&<EditTransaction tx={editing} place={place(editing)} categories={categories||[]} accounts={accounts||[]} act={props.act} onClose={()=>edit(null)}/>}{splitting&&<SplitEditor tx={splitting} me={props.me} act={props.act} onClose={()=>setSplitting(null)}/>}{sharing&&<ShareDialog tx={sharing} spaces={props.spaces} me={props.me} act={props.act} onClose={()=>setSharing(null)}/>}
 </>
}

/** What may still be changed about something recorded. The amount and the shop may not: statements are compared with them. */
function EditTransaction({tx,place,categories,accounts,act,onClose}){
 const hasReceipt=Array.isArray(tx.receipt_items)
 const initItems=hasReceipt?tx.receipt_items.map(x=>({...x,amount:x.amount==null?'':String(Number(x.amount))})):null
 const [form,setForm]=useState({direction:tx.direction,category_id:tx.category_id||'',account_id:tx.account_id||'',note:tx.note||'',all:true,items:initItems}),[error,setError]=useState(''),[busy,setBusy]=useState(false),set=x=>{setError('');setForm(f=>({...f,...x}))},moved=form.category_id!==(tx.category_id||'')
 const [autoNote,setAutoNote]=useState(()=>hasReceipt?receiptSummary(initItems,tx.receipt_number||'',tx.receipt_more||0):'')
 function onItems(nextItems){
  const nextAuto=receiptSummary(nextItems,tx.receipt_number||'',tx.receipt_more||0)
  setForm(f=>{
   let note=f.note
   if(note===autoNote)note=nextAuto
   else if(autoNote&&(f.items?.length||tx.receipt_number)&&note.includes(autoNote)){
    const replaced=note.replace(autoNote,()=>nextAuto)
    if(replaced.length<=500)note=replaced
   }
   return {...f,items:nextItems,note}
  })
  setAutoNote(nextAuto);setError('')
 }
 async function save(e){
  e.preventDefault();const body={version:tx.version}
  if(form.direction!==tx.direction)body.direction=form.direction
  if(form.account_id!==(tx.account_id||''))body.account_id=form.account_id||null
  if(hasReceipt){
   const cleaned=cleanReceiptItems(form.items),orig=cleanReceiptItems(initItems)
   if(JSON.stringify(cleaned)!==JSON.stringify(orig))body.receipt_items=cleaned
  }
  if(form.note!==(tx.note||''))body.note=form.note
  if(moved&&form.category_id){body.category_id=form.category_id;body.apply_to_same_merchant=form.all}
  if(Object.keys(body).length===1){onClose();return}
  setBusy(true);try{await act(()=>patch('/ledger/transactions/'+tx.id,body),'已更新交易');onClose()}catch(x){setError(x.message)}finally{setBusy(false)}
 }
 return <Modal title="編輯交易" onClose={onClose}><form className="form-stack" onSubmit={save}><ErrorBox message={error}/>
  <div className="settle"><span><strong>{tx.merchant_raw}</strong><small className="block muted">{dateTime(tx.occurred_at).slice(0,-3)} · {place}</small></span><b><Amount value={tx.amount} currency={tx.currency} twd={tx.amount_twd} billed={tx.billed} sign={SIGN[form.direction]}/></b></div>
  <div className="field"><span>類型</span><div className="tabs" role="group" aria-label="類型">{[['expense','支出'],['income','收入'],['transfer','轉帳']].map(([k,l])=><button type="button" key={k} aria-pressed={form.direction===k} onClick={()=>set({direction:k,category_id:k===tx.direction?tx.category_id||'':''})}>{l}</button>)}</div></div>
  <Field label="分類"><CategorySelect categories={categories} kind={form.direction} value={form.category_id} onChange={v=>set({category_id:v})}/></Field>
  {moved&&!!form.category_id&&<Check checked={form.all} onChange={e=>set({all:e.target.checked})}>同一個商家的其他交易也改成這個分類</Check>}
  <Field label="帳戶"><select value={form.account_id} onChange={e=>set({account_id:e.target.value})}><option value="">未指定</option>{accounts.filter(a=>usable(a)||a.id===tx.account_id).map(a=><option key={a.id} value={a.id}>{a.name}</option>)}</select></Field>
  {hasReceipt&&<div className="entry-receipt"><ReceiptItemsEditor items={form.items} currency={tx.currency} total={tx.amount} more={tx.receipt_more||0} onChange={onItems}/></div>}
  <Field label="備註"><input value={form.note} maxLength={500} onChange={e=>set({note:e.target.value})}/></Field>
  <small className="muted">金額或商家記錯了，請刪除這一筆再重新記。</small>
  <div className="modal-actions"><Button type="submit" className="yuzu" busy={busy}>保存</Button></div></form></Modal>
}

export function Review(props){
 const {data,error}=useLoad('/ledger/review',props.refresh)
 const {data:categories}=useLoad('/ledger/categories',props.refresh)
 const items=data?.items||[],suggested=items.filter(x=>x.editable&&x.status==='needs_review'&&x.suggested_category_name)
 const learn=(x,id,said)=>props.act(()=>patch('/ledger/transactions/'+x.id,{category_id:id,version:x.version}),said).catch(()=>{})
 return <><Heading note="確認一次後，同一個商家之後會自動分類。">{!!suggested.length&&<Button className="yuzu" onClick={()=>props.act(()=>post('/ledger/review/confirm-suggestions',{ids:suggested.map(x=>x.id)}),'已採用建議分類').catch(()=>{})}><CheckIcon size={15}/>全部採用建議（{suggested.length}）</Button>}<Button needs="edit_any" secondary onClick={()=>props.act(()=>post('/ledger/classify-pending'),'已重新排入分類').catch(()=>{})}><RefreshCw size={15}/>重跑分類中項目</Button></Heading>
  <ErrorBox message={error}/>
  <div className="stats-row compact"><Stat label="待審核" value={data?.counts?.needs_review||0}/><Stat label="分類中" value={data?.counts?.pending||0}/><Stat label="已分類" value={data?.counts?.classified||0}/><Stat label="自動化比例" value={data?.counts?.classified?Math.round(100*data.counts.classified/Object.values(data.counts).reduce((a,b)=>a+b,0))+'%':'—'}/></div>
  <Panel>{!data?!error&&<Loading/>:!items.length?<Empty title="沒有待審核的交易"/>:<ul className="review-list">{items.map(x=><li key={x.id}>
   <div className="review-what"><p><strong>{x.merchant_raw}</strong><b className="nowrap"><Amount value={x.amount} currency={x.currency} twd={x.amount_twd}/></b></p>
    <small className="muted">{dateTime(x.occurred_at).slice(0,-3)}{x.merchant_norm&&x.merchant_norm!==x.merchant_raw?` · 視為「${x.merchant_norm}」`:''}</small>
    <small className="muted">{x.status==='pending'?'':x.suggested_category_name?[x.classify_detail?.reason,x.ai_confidence!=null?`信心 ${Math.round(x.ai_confidence*100)}%`:''].filter(Boolean).join(' · '):(x.classify_detail?.stages||[]).includes('llm:off')?'沒有開啟模型分類，請選一個分類':'沒有建議，請選一個分類'}</small></div>
   <div className="review-do">{x.status==='pending'?<Badge status="running">分類中</Badge>:x.suggested_category_name&&<Button secondary disabled={!x.editable} onClick={()=>learn(x,x.classify_detail.suggested_category_id,'已採用建議')}><CheckIcon size={15}/>{x.suggested_category_name}</Button>}
    {x.editable?<CategorySelect categories={categories||[]} kind={x.direction} value="" empty={x.suggested_category_name?'改為其他分類':undefined} onChange={v=>v&&learn(x,v,'已分類並記住此商家')}/>:<small className="muted">其他成員記的</small>}</div></li>)}</ul>}</Panel>
 </>
}

export function Imports(props){
 const space=useContext(Space),phone=matchMedia('(pointer:coarse)').matches
 const {data:accounts}=useLoad('/ledger/accounts',props.refresh)
 const {data:history}=useLoad('/ledger/imports',props.refresh)
 const [account,setAccount]=useState(''),[file,setFile]=useState(null),[mapping,setMapping]=useState({date:'',description:'',amount:''}),[result,setResult]=useState(null),[error,setError]=useState('')
 const reading=useStatement(),{found}=reading,cards=(accounts||[]).filter(a=>usable(a)&&a.kind==='credit_card'),foreign=x=>accounts?.find(a=>a.id===x.import.account_id)?.currency
 function chosen(files){setResult(null);setError('');if(files.some(isCsv)){reading.stop();setFile(files.find(isCsv))}else{setFile(null);reading.read(files)}}
 async function run(){setError('');try{const text=await file.text();const r=await props.act(()=>post('/ledger/imports',{account_id:account,csv_text:text,filename:file.name,mapping}),'帳單已匯入並完成對帳');setResult(r);setFile(null)}catch(e){setError(e.message)}}
 const step=result?3:reading.busy||reading.locked?1:found?2:0
 return <><Heading note="信用卡帳單可以用 PDF、照片或 CSV，銀行帳戶用 CSV。金額相同、日期差 3 天內、商家相似就視為同一筆，不會重複記帳。"/>
  <ol className="steps" aria-label="進度">{['選擇帳單',reading.locked?'輸入密碼':'讀取','核對','完成'].map((name,i)=><li key={i} aria-current={i===step?'step':undefined} className={i<step?'done':''}><span>{i+1}</span>{name}</li>)}</ol>
  <div className="imports-page"><div className="two-columns"><Panel title="匯入">{reading.locked?<Unlock locked={reading.locked} onUnlock={reading.unlock} onStop={reading.stop}/>:<div className="form-stack padded"><ErrorBox message={error||reading.error}/>
   {reading.busy?<Reading text={reading.busy} onStop={reading.stop}/>:<FilePicker onFiles={chosen} phone={phone}/>}
   {file?<><p className="small"><strong>{file.name}</strong></p><Field label="帳戶"><select value={account} onChange={e=>setAccount(e.target.value)}><option value="">選擇信用卡或銀行帳戶</option>{(accounts||[]).filter(usable).map(a=><option key={a.id} value={a.id}>{a.name} · {kindLabel[a.kind]}</option>)}</select></Field>
    <details><summary className="muted small">自訂欄位名稱（自動偵測失敗時）</summary><div className="form-grid">{[['date','日期欄'],['description','說明欄'],['amount','金額欄']].map(([k,l])=><Field key={k} label={l}><input value={mapping[k]} onChange={e=>setMapping(m=>({...m,[k]:e.target.value}))}/></Field>)}</div></details>
    <Button className="yuzu" disabled={!account||!file} busy={props.busy} onClick={run}><Upload size={15}/>匯入並對帳</Button></>
   :<small className="muted">PDF 和照片讀完會先列出每一行給你確認。檔案只在這台主機讀取，讀完就丟；掃描檔和照片由家裡的模型讀，每頁約十幾秒。有密碼的 PDF 會請你輸入，也可以在「記帳設定 → 帳戶」先存好。</small>}</div>}</Panel>
   <Panel title="匯入紀錄" className="imports-past">{!history?<Loading/>:!history.length?<Empty title="還沒有匯入過"/>:<div className="padded">{history.map(x=><p key={x.id} className="settle"><span><strong>{x.filename}</strong><small className="block muted">{dateTime(x.created_at).slice(0,-3)} · {x.rows} 筆：對到 {x.matched}、新增 {x.created}、略過 {x.skipped}</small></span></p>)}</div>}</Panel></div>
  {found&&!reading.busy&&(found.rows.length?<StatementReview found={found} cards={cards} password={reading.password} act={props.act} onStop={reading.stop} onMore={(files,now)=>reading.read(files,now)} onDone={r=>{reading.stop();setResult(r)}}/>:<OtherBill found={found} personal={space.personal} act={props.act} onStop={reading.stop}/>)}
  {result&&<Panel title={`結果：對到 ${result.import.matched}、新增 ${result.import.created}、略過 ${result.import.skipped}`} description={[result.reminder?.text,result.errors?.length?`${result.errors.length} 行無法解析：`+result.errors.slice(0,3).map(e=>'第'+e.line+'行 '+e.error).join('；'):''].filter(Boolean).join(' ')}><DataTable rows={result.results} columns={[{label:'日期',key:'date'},{label:'說明',key:'description'},{label:'金額',render:x=><>{signed(x.direction==='expense'?x.amount:-x.amount,foreign(result))}{x.billed&&<small className="block muted">{inCurrency(x.billed.amount,x.billed.currency)}，原本估 {money(x.billed.estimated)}</small>}</>},{label:'結果',render:x=><Badge status={x.status==='matched'?'ok':''}>{STATUS[x.status]}</Badge>},{label:'對到的記錄',render:x=>x.known_as?<>{x.known_as}{x.score!=null&&<small className="block muted">相似 {Math.round(x.score*100)}%</small>}</>:'—'}]}/></Panel>}
 </div></>
}

export function Advisor(props){
 const space=useContext(Space),can=useContext(Rights),kinds=[['finance','記帳 × 台股問答',['wealth:read','ledger:read']],['rag','財報／新聞檢索',['research:read']]].filter(x=>x[2].every(can)),[tab,setTab]=useTab(kinds.map(x=>x[0])),[question,setQuestion]=useState('我這三個月外食花了多少？如果下個月砍掉 20%，多出來的預算能買幾股 0050？'),[symbol,setSymbol]=useState(''),[result,setResult]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false)
 const {data:history}=useLoad(kinds[0]?.[0]==='finance'?'/wealth/questions':null,props.refresh)
 const {data:stats}=useLoad(can('research:read')?'/market/rag/stats':null,props.refresh)
 const [search,setSearch]=useState(null),[asked,setAsked]=useState(0)
 const {data:quota}=useLoad('/ai/quota',props.refresh+asked),daily=quota?.daily_calls,left=daily?.limit==null?null:Math.max(0,daily.limit-daily.used-quota.waiting)
 async function ask(){setBusy(true);setError('');setResult(null);try{
   if(tab==='finance'){const r=await post('/wealth/ask',{question});await waitJob({id:r.job_id});setResult({kind:'finance',...await api('/wealth/questions/'+r.question_id)})}
   else{const job=await post('/market/rag/ask',{question,symbol:symbol||null});setResult({kind:'rag',...await waitJob(job)})}
  }catch(e){setError(e.message)}finally{setBusy(false);setAsked(x=>x+1)}}
 async function find(){setError('');try{setSearch(await api('/market/rag/search?q='+encodeURIComponent(question)+(symbol?'&symbol='+encodeURIComponent(symbol):'')))}catch(e){setError(e.message)}}
 return <><Heading note="數字都由程式計算，依據列在回答下面。"/>{!space.personal&&tab==='finance'&&<Notice>會用「{space.name}」中你看得到的資料回答；問題與回答只有你自己看得到。</Notice>}
  <TabBar pill label="AI 財務顧問" items={kinds.map(([id,name])=>({id,name}))} current={tab} onPick={k=>{setTab(k);setResult(null);setSearch(null)}}/>
  {left===0&&<Notice warn>過去 24 小時的 {daily.limit} 次額度用完了。最早的提問滿 24 小時後會陸續恢復，也可以請系統管理員調高。</Notice>}
  {quota&&!quota.model_ready&&<Notice warn>{props.me?.role==='admin'?<>還沒有替財務顧問選擇模型。<a href="#settings/ledger/ai">到「AI 分類與顧問」選擇</a></>:'系統管理員還沒有設定模型，目前不能提問。'}</Notice>}
  <Panel><div className="form-stack padded"><ErrorBox message={error}/><Field label="問題"><textarea rows={3} value={question} onChange={e=>setQuestion(e.target.value)}/></Field>
   {tab==='rag'&&<Field label="限定個股（可省略）"><input value={symbol} onChange={e=>setSymbol(e.target.value)} placeholder="2330"/></Field>}
   <div className="row-actions"><Button className="yuzu" busy={busy} disabled={left===0||!!quota&&!quota.model_ready} onClick={ask}><Sparkles size={15}/>詢問</Button>{tab==='rag'&&<Button secondary onClick={find}><Search size={15}/>只檢索不問模型</Button>}</div>
   {tab==='rag'&&stats&&<small className="muted">已索引 {fmt(stats.indexed_events)} / {fmt(stats.events)} 則事件 · {fmt(stats.chunks)} 段（向量 {fmt(stats.embedded)}）</small>}
   {tab==='finance'&&<small className="muted">{left!=null&&`過去 24 小時已用 ${daily.used}／${daily.limit} 次模型呼叫（每題約 2 次）。`}{props.me?.role==='admin'?'可在「外部 MCP」加入其他資料服務的工具。':''}</small>}</div></Panel>
  {result?.kind==='finance'&&<Panel title="回答" description={result.status==='failed'?result.error:''}><div className="padded"><p className="answer">{result.answer?.answer}</p></div><h3 className="padded small muted">數據依據</h3>{(result.results||[]).map(r=><details key={r.id} className="evidence" open={result.answer?.used_calls?.includes(r.id)}><summary>#{r.id} {r.tool.startsWith('ext:')?'外部服務（未經本系統驗證）· '+r.tool.slice(4):r.tool} {JSON.stringify(r.args)}</summary><pre>{JSON.stringify(r.error||r.result,null,1)}</pre></details>)}</Panel>}
  {result?.kind==='rag'&&<Panel title="回答" description={result.message||''}><div className="padded">{result.answer&&<p className="answer">{result.answer}</p>}</div><Hits rows={result.citations?.length?result.citations:result.hits}/></Panel>}
  {search&&<Panel title={'檢索結果（'+(search[0]?.mode==='vector'?'語意':'關鍵字')+'）'}><Hits rows={search}/></Panel>}
  {tab==='finance'&&!!history?.length&&<Panel title="最近的問題"><DataTable rows={history} columns={[{label:'時間',render:x=>dateTime(x.created_at)},{label:'問題',key:'question'},{label:'狀態',render:x=><Badge status={x.status==='answered'?'ok':x.status}>{x.status==='answered'?'已回答':undefined}</Badge>},{label:'回答',render:x=><small>{x.answer?.answer?.slice(0,80)||x.error}</small>}]}/></Panel>}
 </>
}
function Hits({rows}){return <DataTable rows={rows||[]} empty="沒有相關段落。" columns={[{label:'日期',render:x=>x.published_at?.slice(0,10)},{label:'來源',render:x=><a href={x.url} target="_blank" rel="noopener noreferrer">{x.source}</a>},{label:'段落',render:x=><div><strong>{x.title}</strong><small className="block muted">{x.content.slice(0,180)}</small></div>},{label:'分數',render:x=>x.score==null?'—':x.score.toFixed(2)}]}/>}
