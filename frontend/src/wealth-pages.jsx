import React,{useContext,useEffect,useRef,useState} from 'react'
import {createChart,AreaSeries,LineSeries} from 'lightweight-charts'
import {Wallet,CreditCard,Landmark,PiggyBank,Check as CheckIcon,Upload,Sparkles,KeyRound,Trash2,RefreshCw,Plus,Search,Copy,X,Users} from 'lucide-react'
import {api,post,put,patch,waitJob,fmt,dateTime} from './api'
import {Button,Can,Field,Check,Badge,Empty,ErrorBox,Notice,Panel,Stat,Modal,DataTable,Rights,Space,useLoad} from './components'
import {AccountAccess} from './family-page'
import {Balances,ShareDialog,SplitEditor,SplitFields,SplitNote,newSplit,splitBody} from './split-panel'
import {Heading} from './research-pages'
import {SpendingCalendar,CategoryDonut,groupSpending} from './spending-charts'

const money=v=>v==null?'—':'NT$'+fmt(v)
const inCurrency=(v,code)=>v==null?'—':!code||code==='TWD'?money(v):code+' '+fmt(v,2)
const CURRENCIES=['TWD','USD','JPY','EUR','CNY','HKD','GBP','AUD','CAD','CHF','SGD','KRW','THB','NZD','SEK','ZAR','MYR','IDR','PHP','VND']
// Foreign amounts show the original value first and the converted TWD value under it.
function Amount({value,currency,twd,sign=''}){return currency&&currency!=='TWD'?<>{sign}{inCurrency(value,currency)}<small className="block muted nowrap">{twd==null?'等待匯率':'≈ '+money(twd)}</small></>:<>{sign}{money(value)}</>}
function Unconverted({accounts,count}){return accounts?.length||count?<Notice>{accounts?.length?'缺少匯率，未完整計入淨值的帳戶：'+accounts.join('、')+'。':''}{count?`本月有 ${count} 筆外幣交易等待匯率，尚未計入支出。`:''}系統每半小時會重試取得匯率。</Notice>:null}
const del=path=>api(path,{method:'DELETE'})
const today=()=>new Date(Date.now()+8*3600e3).toISOString().slice(0,10)
const thisMonth=()=>today().slice(0,7)
const sourceLabel={memory_exact:'商家記憶',memory_vector:'向量相似',llm_local:'地端模型',llm_cloud:'雲端模型',user:'手動',review:'待審核',rule:'規則'}
const kindLabel={bank:'銀行',cash:'現金',credit_card:'信用卡',securities:'證券戶'}

function NetWorthChart({series}){
 const ref=useRef(null)
 useEffect(()=>{
  if(!ref.current||!series?.length)return
  const chart=createChart(ref.current,{height:260,layout:{background:{color:'#10151d'},textColor:'#b1c0d5'},grid:{vertLines:{color:'#1c2737'},horzLines:{color:'#263346'}},rightPriceScale:{borderColor:'#34435b'},timeScale:{borderColor:'#34435b'}})
  const area=chart.addSeries(AreaSeries,{lineColor:'#55ddff',topColor:'rgba(85,221,255,.28)',bottomColor:'rgba(85,221,255,.02)',lineWidth:2,title:'淨值'})
  area.setData(series.map(x=>({time:x.date,value:x.net_worth})))
  const debt=chart.addSeries(LineSeries,{color:'#ff6b81',lineWidth:1,lineStyle:2,title:'卡債'})
  debt.setData(series.map(x=>({time:x.date,value:x.liabilities})))
  chart.timeScale().fitContent()
  const ro=new ResizeObserver(e=>chart.applyOptions({width:e[0].contentRect.width}));ro.observe(ref.current)
  return()=>{ro.disconnect();chart.remove()}
 },[series])
 if(!series?.length)return <Empty title="尚無淨值紀錄" text="新增帳戶後，每晚 23:50 自動保存快照。"/>
 return <div className="chart" ref={ref} role="img" aria-label="每日淨值與信用卡未繳曲線"/>
}

// Money spent from accounts this person may not look into: said once, so that the budget is not a riddle.
function HiddenPart({hidden}){return hidden?.count?<Notice>另有 {hidden.count} 筆、共 {money(hidden.amount)} 的支出來自沒有對你公開的帳戶，未列入這裡的金額與預算。</Notice>:null}
const LEVEL={balance:'只看餘額',read:'可以看交易'}
// Why an account is here when it is not simply one of this ledger's.
function AccountNote({x}){const text=x.shared_by?`${x.shared_by_name} 分享 · ${LEVEL[x.access]}`:x.access==='share'?`${x.space_name} · 我的 ${fmt(x.percent,x.percent%1?2:0)}%`:LEVEL[x.access]?'你'+(x.access==='read'?'只能查看':'只看得到餘額'):'';return text?<small className="block muted">{text}</small>:null}
const usable=a=>!a.archived&&a.access==='full'&&!a.shared_by   // accounts a new transaction can go to

function SharedAccount({account,onClose}){
 const {data,error}=useLoad(`/ledger/transactions?account_id=${account.id}&limit=200`)
 return <Modal title={account.name} onClose={onClose}><div className="form-stack"><Notice>{account.shared_by_name} 的個人帳戶，最近 200 筆；只能看，也不算進共用帳本的支出。</Notice><ErrorBox message={error}/><DataTable cards="tx-cards" rows={data||[]} empty="沒有交易。" columns={[{label:'時間',render:x=>dateTime(x.occurred_at).slice(0,-3)},{label:'商家',render:x=><strong>{x.merchant_raw}</strong>},{label:'金額',render:x=><Amount value={x.amount} currency={x.currency} twd={x.amount_twd} sign={x.direction==='income'?'+':x.direction==='transfer'?'⇄ ':''}/>},{label:'分類',render:x=>x.category_name||'未分類'}]}/></div></Modal>
}

function BudgetBars({rows}){
 if(!rows?.length)return <Empty title="尚未設定預算" text="到「記帳設定 → 分類」替分類填入月預算。"/>
 return <div className="budget-list">{rows.map(r=>{const ratio=Math.min(r.ratio||0,1.2);return <div key={r.category_id} className="budget-row"><div className="budget-label"><strong>{r.category}</strong><span>{money(r.spent)} / {money(r.budget)}</span></div><div className="budget-track"><div className={'budget-fill '+((r.ratio||0)>=1?'over':(r.ratio||0)>=.8?'warn':'')} style={{width:(ratio/1.2*100)+'%'}}/><div className="budget-mark"/></div><small className="muted">{r.ratio==null?'—':Math.round(r.ratio*100)+'%'}{r.pace?` · 步調 ${r.pace.toFixed(2)}×`:''}</small></div>})}</div>
}

export function WealthOverview(props){
 const can=useContext(Rights),space=useContext(Space),[looking,look]=useState(null)
 const {data,error}=useLoad('/wealth/overview',props.refresh)
 return <><Heading eyebrow="PERSONAL WEALTH OS" title="總資產總覽" subtitle={space.personal?'現金、實盤持股與未繳卡費整合為同一個淨值；模擬帳戶分開列示。':'這本帳的帳戶，加上成員選擇分享過來的個人帳戶。'}><Button needs="wealth:write" secondary onClick={()=>props.act(()=>post('/wealth/snapshots'),'已保存今日淨值快照').catch(()=>{})}><PiggyBank size={15}/>保存快照</Button></Heading>
  <ErrorBox message={error}/><Unconverted accounts={data?.unconverted_accounts} count={data?.month?.unconverted}/><HiddenPart hidden={data?.month?.hidden}/>
  <div className="stats-row"><Stat label="總淨值" value={money(data?.net_worth)} detail={data?.as_of?'截至 '+data.as_of+Object.entries(data.fx||{}).filter(([,r])=>r.rate).map(([c,r])=>` · 1 ${c}＝${fmt(r.rate,r.rate<1?4:2)}${r.stale?'（'+r.date+'）':''}`).join(''):''}/><Stat label="現金與存款" value={money(data?.cash)} detail="銀行、現金、證券戶交割金"/><Stat label="持股市值" value={money(data?.securities)} detail={data?.unpriced_holdings?.length?'缺報價：'+data.unpriced_holdings.join('、'):'最近收盤價計價'}/><Stat label="信用卡未繳" value={money(data?.liabilities)} detail="消費 − 刷退 − 繳款"/></div>
  <div className="two-columns"><Panel title="淨值曲線" description="每日快照；最後一點為即時計算。"><NetWorthChart series={data?.series}/></Panel>
   <Panel title={'本月預算 · '+(data?.month?.start?.slice(0,7)||'')} description={`支出 ${money(data?.month?.spending)} · 收入 ${money(data?.month?.income)}`} action={data?.review?.needs_review&&can('edit_own')?<button className="text-button" onClick={()=>props.go('review')}>{data.review.needs_review} 筆待審核</button>:null}><div className="padded"><BudgetBars rows={data?.budgets}/></div></Panel></div>
  <div className="two-columns"><Panel title="帳戶"><DataTable cards rows={(data?.accounts||[]).filter(x=>!x.archived)} empty="尚未建立帳戶；到「記帳設定」新增銀行與信用卡。" columns={[{label:'帳戶',render:x=><span className="source-name">{x.kind==='credit_card'?<CreditCard size={15}/>:x.kind==='securities'?<Landmark size={15}/>:<Wallet size={15}/>}<span>{x.name}<AccountNote x={x}/>{x.shared_by&&x.access==='read'&&<button type="button" className="text-button" onClick={()=>look(x)}>看交易</button>}</span></span>},{label:'類型',render:x=>kindLabel[x.kind]},{label:'餘額',render:x=><b className={x.kind==='credit_card'&&x.balance>0?'rise':''}><Amount value={x.balance} currency={x.currency} twd={x.balance_twd}/></b>},{label:'未對帳',render:x=>x.kind==='credit_card'?x.unreconciled??'—':'—'}]}/></Panel>
   <Panel title="實盤持股" description="手動維護；模擬帳戶不計入淨值。"><DataTable cards rows={data?.holdings||[]} empty="尚未登錄持股。" columns={[{label:'標的',render:x=>x.code+' '+x.name},{label:'股數',render:x=>fmt(x.quantity)},{label:'收盤',render:x=>x.price?fmt(x.price,2):'—'},{label:'市值',render:x=>money(x.market_value)},{label:'未實現',render:x=><b className={x.unrealized>0?'rise':x.unrealized<0?'fall':''}>{money(x.unrealized)}</b>}]}/></Panel></div>
  <Panel title="本月支出結構"><DataTable rows={data?.month?.by_parent||[]} columns={[{label:'大類',key:'category'},{label:'金額',render:x=>money(x.amount)},{label:'筆數',key:'count'}]} empty="本月尚無支出。"/></Panel>
  {!!data?.paper_accounts?.length&&<Notice>模擬帳戶：{data.paper_accounts.map(x=>x.name+' '+money(x.equity)).join('、')}（不計入淨值）</Notice>}
  {looking&&<SharedAccount account={looking} onClose={()=>look(null)}/>}
 </>
}

// datetime-local works in local time; toISOString() would show UTC (eight hours early in Taiwan).
const localNow=()=>{const d=new Date();return new Date(d-d.getTimezoneOffset()*60e3).toISOString().slice(0,16)}
function TxForm({accounts,categories,onClose,act,ledgers,ledger,choose,me}){
 const together=ledger.members.filter(m=>!m.left).length>1,[split,setSplit]=useState(()=>newSplit(ledger.members,me))
 const [form,setForm]=useState({amount:'',merchant:'',direction:'expense',currency:'',occurred_at:localNow(),account_id:'',category_id:'',note:''}),[error,setError]=useState('')
 const set=(k,v)=>setForm(f=>({...f,[k]:v}))
 const own=accounts.find(a=>a.id===form.account_id)?.currency||'TWD'
 return <Modal title="新增交易" onClose={onClose}><form className="form-stack" onSubmit={async e=>{e.preventDefault();setError('');try{await act(()=>post('/ledger/transactions?space='+ledger.id,{...form,amount:form.amount,occurred_at:new Date(form.occurred_at).toISOString(),currency:form.currency||null,account_id:form.account_id||null,category_id:form.category_id||null,split:together&&form.direction!=='transfer'?splitBody(split):null}),ledgers.length>1?`已記到「${ledger.name}」`:'已新增交易');onClose()}catch(x){setError(x.message)}}}>
  <ErrorBox message={error}/>{ledgers.length>1&&<Field label="記到哪本帳" hint={ledger.id===ledgers[0].id?'':'這本帳的成員都看得到這筆'}><select value={ledger.id} onChange={e=>{choose(e.target.value);setSplit(newSplit(ledgers.find(x=>x.id===e.target.value).members,me));setForm(f=>({...f,account_id:'',category_id:''}))}}>{ledgers.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></Field>}
  <div className="form-grid"><Field label="金額"><input required inputMode="decimal" value={form.amount} onChange={e=>set('amount',e.target.value)}/></Field><Field label="類型"><select value={form.direction} onChange={e=>set('direction',e.target.value)}><option value="expense">支出</option><option value="income">收入</option><option value="transfer">轉帳</option></select></Field></div>
  <Field label="幣別" hint={(form.currency||own)!=='TWD'?'支出統計會依當日匯率換算成新台幣':''}><select value={form.currency} onChange={e=>set('currency',e.target.value)}><option value="">跟隨帳戶（{own}）</option>{CURRENCIES.map(c=><option key={c} value={c}>{c}</option>)}</select></Field>
  <Field label="商家／說明"><input required value={form.merchant} onChange={e=>set('merchant',e.target.value)}/></Field>
  <div className="form-grid"><Field label="時間"><input type="datetime-local" value={form.occurred_at} onChange={e=>set('occurred_at',e.target.value)}/></Field><Field label="帳戶"><select value={form.account_id} onChange={e=>set('account_id',e.target.value)}><option value="">未指定</option>{accounts.map(a=><option key={a.id} value={a.id}>{a.name}</option>)}</select></Field></div>
  <Field label="分類" hint="留空會交給自動分類"><select value={form.category_id} onChange={e=>set('category_id',e.target.value)}><option value="">自動分類</option>{categories.map(c=><option key={c.id} value={c.id}>{c.path}</option>)}</select></Field>
  {together&&form.direction!=='transfer'&&<><Check checked={split.on} onChange={e=>setSplit({...split,on:e.target.checked})}>要分帳（有人先付，大家分攤）</Check>{split.on&&<SplitFields value={split} onChange={setSplit} members={ledger.members} me={me} amount={form.amount} currency={form.currency||own}/>}</>}
  <Field label="備註"><input value={form.note} onChange={e=>set('note',e.target.value)}/></Field><div className="modal-actions"><Button type="submit">保存</Button></div></form></Modal>
}

function CategorySelect({categories,value,onChange,kind}){return <select value={value||''} onChange={e=>onChange(e.target.value)} aria-label="分類"><option value="">選擇分類</option>{categories.filter(c=>!c.archived&&(!kind||kind==='transfer'||c.kind===kind)&&!categories.some(x=>x.parent_id===c.id)).map(c=><option key={c.id} value={c.id}>{c.path}</option>)}</select>}

// Opened from anywhere: the + of the phone navigation, the ledger page, or the shortcut of the installed app.
export function AddTransaction({refresh,act,onClose,ledgers,me}){
 const space=useContext(Space),[id,choose]=useState(space.id),ledger=ledgers.find(x=>x.id===id)||ledgers[0]
 const {data:accounts}=useLoad('/ledger/accounts?space='+ledger.id,refresh),{data:categories}=useLoad('/ledger/categories?space='+ledger.id,refresh)
 return <TxForm me={me} ledgers={ledgers} ledger={ledger} choose={choose} accounts={(accounts||[]).filter(usable)} categories={(categories||[]).filter(c=>!c.archived&&!(categories||[]).some(x=>x.parent_id===c.id))} onClose={onClose} act={act}/>
}

export function Ledger(props){
 const [month,choose]=useState(thisMonth()),[q,setQ]=useState(''),[status,setStatus]=useState(''),[day,setDay]=useState(''),[part,setPart]=useState(''),list=useRef(null),can=useContext(Rights),canWrite=can('edit_own'),space=useContext(Space),[splitting,setSplitting]=useState(null),[sharing,setSharing]=useState(null)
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
 const {data:accounts}=useLoad('/ledger/accounts',props.refresh)
 const spent=(summary?.by_category||[]).reduce((s,x)=>s+x.amount,0)
 return <><Heading eyebrow="AI LEDGER" title="記帳總覽" subtitle={space.personal?'Apple Pay 自動入帳、帳單匯入與手動交易；分類可隨時修正，系統會記住商家。':'成員一起記的帳。每一筆都看得出是誰記的。'}><input type="month" value={month} onChange={e=>setMonth(e.target.value)} aria-label="月份"/><Button needs="add" className="desktop-only" onClick={props.add}><Plus size={15}/>新增交易</Button></Heading>
  <ErrorBox message={error}/><Unconverted count={summary?.unconverted}/><HiddenPart hidden={summary?.hidden}/>
  <div className="stats-row"><Stat label="本月支出" value={money(spent)} detail={(summary?.by_category||[]).reduce((s,x)=>s+x.count,0)+' 筆'}/><Stat label="待審核" value={summary?.counts?.needs_review||0} detail={(summary?.counts?.pending||0)+' 筆分類中'}/><Stat label="最高分類" value={summary?.by_category?.[0]?.category||'—'} detail={money(summary?.by_category?.[0]?.amount)}/><Stat label="最常消費" value={summary?.top_merchants?.[0]?.merchant||'—'} detail={summary?.top_merchants?.[0]?summary.top_merchants[0].count+' 次':''}/></div>
  <div className="two-columns"><Panel title="每天的支出"><SpendingCalendar month={month} days={summary?.by_day} selected={day} onSelect={setDay} onShow={show}/></Panel>
   <Panel title="花在哪裡">{groups.length?<><CategoryDonut groups={groups} selected={part} onSelect={setPart}/>{group&&<div className="calendar-foot padded"><span>{group.count} 筆 · {money(group.amount)}</span><button type="button" className="text-button" onClick={show}>看交易</button></div>}
    <details className="padded"><summary>全部分類的金額</summary><DataTable rows={summary?.by_category||[]} columns={[{label:'分類',key:'category'},{label:'金額',render:x=>money(x.amount)},{label:'占比',render:x=>spent?Math.round(x.amount/spent*100)+'%':'—'},{label:'筆數',key:'count'}]}/></details></>:<Empty title="這個月還沒有支出"/>}</Panel></div>
  {!space.personal&&<Balances month={month} refresh={props.refresh} act={props.act} me={props.me}/>}
  <Panel title="預算"><div className="padded"><BudgetBars rows={summary?.budgets}/></div></Panel>
  <div ref={list} className="scroll-target"/><Panel title="交易明細">{(day||group)&&<div className="active-filters">{day&&<button type="button" onClick={()=>setDay('')}>{Number(day.slice(5,7))}/{Number(day.slice(8))}<X size={13} aria-label="取消日期"/></button>}{group&&<button type="button" onClick={()=>setPart('')}>{group.name}<X size={13} aria-label="取消分類"/></button>}<span>{rows?`${rows.length} 筆支出 · ${money(sum)}`:'讀取中…'}</span></div>}<div className="toolbar"><div className="tabs">{[['','全部'],['needs_review','待審核'],['pending','分類中'],['classified','已分類']].map(([k,l])=><button key={k} className={status===k?'active':''} onClick={()=>setStatus(k)}>{l}</button>)}</div><input placeholder="搜尋商家或備註" value={q} onChange={e=>setQ(e.target.value)}/></div>
   <DataTable cards="tx-cards" rows={rows||[]} empty={day||group?'沒有符合的交易。':'這個月份沒有交易。'} columns={[{label:'時間',render:x=>dateTime(x.occurred_at).slice(0,-3)},{label:'商家',render:x=><div><strong>{x.merchant_raw}</strong><small className="block muted">{x.card_label||kindLabel[accounts?.find(a=>a.id===x.account_id)?.kind]||''}{x.is_reconciled?' · 已對帳':''}{by(x)&&<span className="recorded-by">{by(x)} 記</span>}</small><SplitNote tx={x} me={props.me}/></div>},{label:'金額',render:x=><b className={x.direction==='income'?'fall':''}><Amount value={x.amount} currency={x.currency} twd={x.amount_twd} sign={x.direction==='income'?'+':x.direction==='transfer'?'⇄ ':''}/></b>},
    {label:'分類',render:x=>canWrite&&x.editable?<CategorySelect categories={categories||[]} kind={x.direction} value={x.category_id} onChange={v=>v&&props.act(()=>patch('/ledger/transactions/'+x.id,{category_id:v,version:x.version}),'已更新分類並記住此商家').catch(()=>{})}/>:x.category_name||'未分類'},
    {label:'來源',render:x=><Badge status={x.status==='classified'?'ok':x.status==='needs_review'?'pending':'running'}>{sourceLabel[x.classify_source]||(x.status==='pending'?'分類中':'—')}{x.ai_confidence!=null&&x.classify_source!=='memory_exact'?' '+Math.round(x.ai_confidence*100)+'%':''}</Badge>},
    ...!canWrite?[]:[{label:'',render:x=>x.editable&&<div className="row-actions">{x.direction!=='transfer'&&(space.personal?mayShare||x.shared:space.members.filter(m=>!m.left).length>1||x.paid_by)&&<button className="icon-button" aria-label={space.personal?'分享到共用帳本':'分帳'} title={space.personal?'分享到共用帳本':'分帳'} onClick={()=>space.personal?setSharing(x):setSplitting(x)}><Users size={14}/></button>}<button className="icon-button" aria-label="刪除交易" onClick={()=>confirm(x.shared?'只刪除你個人帳本的這一筆？共用帳本那一份會留著；要一起拿掉，請先取消分享。':space.personal?'刪除這筆交易？':'刪除這筆交易？這本帳的成員都會看到你刪除了它。')&&props.act(()=>del('/ledger/transactions/'+x.id+'?version='+x.version),'已刪除').catch(()=>{})}><Trash2 size={14}/></button></div>}]]}/></Panel>
  {splitting&&<SplitEditor tx={splitting} me={props.me} act={props.act} onClose={()=>setSplitting(null)}/>}{sharing&&<ShareDialog tx={sharing} spaces={props.spaces} me={props.me} act={props.act} onClose={()=>setSharing(null)}/>}
 </>
}

export function Review(props){
 const {data,error}=useLoad('/ledger/review',props.refresh)
 const {data:categories}=useLoad('/ledger/categories',props.refresh)
 const items=data?.items||[],suggested=items.filter(x=>x.editable&&x.status==='needs_review'&&x.suggested_category_name)
 return <><Heading eyebrow="REVIEW QUEUE" title="待審核清單" subtitle="AI 沒把握的交易在這裡確認；確認一次，同商家之後會直接命中商家記憶。">{!!suggested.length&&<Button onClick={()=>props.act(()=>post('/ledger/review/confirm-suggestions',{ids:suggested.map(x=>x.id)}),'已採用建議分類').catch(()=>{})}><CheckIcon size={15}/>全部採用建議（{suggested.length}）</Button>}<Button needs="edit_any" secondary onClick={()=>props.act(()=>post('/ledger/classify-pending'),'已重新排入分類').catch(()=>{})}><RefreshCw size={15}/>重跑分類中項目</Button></Heading>
  <ErrorBox message={error}/>
  <div className="stats-row compact"><Stat label="待審核" value={data?.counts?.needs_review||0}/><Stat label="分類中" value={data?.counts?.pending||0}/><Stat label="已分類" value={data?.counts?.classified||0}/><Stat label="自動化比例" value={data?.counts?.classified?Math.round(100*data.counts.classified/Object.values(data.counts).reduce((a,b)=>a+b,0))+'%':'—'}/></div>
  <Panel><DataTable cards rows={items} empty="沒有待審核的交易。" columns={[{label:'時間',render:x=>dateTime(x.occurred_at).slice(0,-3)},{label:'商家',render:x=><div><strong>{x.merchant_raw}</strong><small className="block muted">正規化：{x.merchant_norm}</small></div>},{label:'金額',render:x=><Amount value={x.amount} currency={x.currency} twd={x.amount_twd}/>},
   {label:'AI 建議',render:x=>x.status==='pending'?<Badge status="running">分類中</Badge>:x.suggested_category_name?<div><Button ghost disabled={!x.editable} onClick={()=>props.act(()=>patch('/ledger/transactions/'+x.id,{category_id:x.classify_detail.suggested_category_id,version:x.version}),'已採用建議').catch(()=>{})}><CheckIcon size={14}/>{x.suggested_category_name}</Button><small className="block muted">{x.ai_confidence!=null?'信心 '+Math.round(x.ai_confidence*100)+'% · ':''}{x.classify_detail?.reason||''}</small></div>:<small className="muted">{(x.classify_detail?.stages||[]).includes('llm:off')?'未啟用模型分類':'沒有建議'}</small>},
   {label:'改為',render:x=>!x.editable?<small className="muted">其他成員記的</small>:<CategorySelect categories={categories||[]} kind={x.direction} value="" onChange={v=>v&&props.act(()=>patch('/ledger/transactions/'+x.id,{category_id:v,version:x.version}),'已分類並記住此商家').catch(()=>{})}/>}]}/></Panel>
 </>
}

export function Imports(props){
 const {data:accounts}=useLoad('/ledger/accounts',props.refresh)
 const {data:history}=useLoad('/ledger/imports',props.refresh)
 const [account,setAccount]=useState(''),[file,setFile]=useState(null),[mapping,setMapping]=useState({date:'',description:'',amount:''}),[result,setResult]=useState(null),[error,setError]=useState('')
 const statusLabel={matched:'已對到',created:'新增',payment:'繳款',already_imported:'已匯入過'}
 async function run(){setError('');try{const text=await file.text();const r=await props.act(()=>post('/ledger/imports',{account_id:account,csv_text:text,filename:file.name,mapping}),'帳單已匯入並完成對帳');setResult(r)}catch(e){setError(e.message)}}
 return <><Heading eyebrow="RECONCILIATION" title="帳單匯入與對帳" subtitle="月底匯入信用卡／銀行 CSV：金額相同、日期 ±3 天、商家相似即視為同一筆，不會重複記帳。"/>
  <Notice>PDF 帳單多半以身分證字號加密且各銀行格式不同；請先在網銀下載 CSV（或把 PDF 表格另存 CSV）。系統會自動找「消費日／摘要／新臺幣金額」等欄位，並支援民國年。</Notice>
  <div className="two-columns"><Panel title="匯入"><div className="form-stack padded"><ErrorBox message={error}/><Field label="帳戶"><select value={account} onChange={e=>setAccount(e.target.value)}><option value="">選擇信用卡或銀行帳戶</option>{(accounts||[]).filter(usable).map(a=><option key={a.id} value={a.id}>{a.name} · {kindLabel[a.kind]}</option>)}</select></Field>
   <Field label="CSV 檔案"><input type="file" accept=".csv,text/csv" onChange={e=>setFile(e.target.files[0]||null)}/></Field>
   <details><summary className="muted small">自訂欄位名稱（自動偵測失敗時）</summary><div className="form-grid">{[['date','日期欄'],['description','說明欄'],['amount','金額欄']].map(([k,l])=><Field key={k} label={l}><input value={mapping[k]} onChange={e=>setMapping(m=>({...m,[k]:e.target.value}))}/></Field>)}</div></details>
   <Button disabled={!account||!file} busy={props.busy} onClick={run}><Upload size={15}/>匯入並對帳</Button></div></Panel>
   <Panel title="匯入紀錄"><DataTable rows={history||[]} empty="尚無匯入。" columns={[{label:'時間',render:x=>dateTime(x.created_at)},{label:'檔案',key:'filename'},{label:'筆數',key:'rows'},{label:'對到',key:'matched'},{label:'新增',key:'created'},{label:'略過',key:'skipped'}]}/></Panel></div>
  {result&&<Panel title={`結果：對到 ${result.import.matched}、新增 ${result.import.created}、略過 ${result.import.skipped}`} description={result.errors?.length?`${result.errors.length} 行無法解析：`+result.errors.slice(0,3).map(e=>'第'+e.line+'行 '+e.error).join('；'):''}><DataTable rows={result.results} columns={[{label:'日期',key:'date'},{label:'說明',key:'description'},{label:'金額',render:x=>money(x.amount)},{label:'結果',render:x=><Badge status={x.status==='matched'?'ok':''}>{statusLabel[x.status]}</Badge>},{label:'相似度',render:x=>x.score==null?'—':Math.round(x.score*100)+'%'}]}/></Panel>}
 </>
}

export function Advisor(props){
 const space=useContext(Space),can=useContext(Rights),kinds=[['finance','記帳 × 台股問答',['wealth:read','ledger:read']],['rag','財報／新聞檢索',['research:read']]].filter(x=>x[2].every(can)),[tab,setTab]=useState(kinds[0]?.[0]),[question,setQuestion]=useState('我這三個月外食花了多少？如果下個月砍掉 20%，多出來的預算能買幾股 0050？'),[symbol,setSymbol]=useState(''),[result,setResult]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false)
 const {data:history}=useLoad(kinds[0]?.[0]==='finance'?'/wealth/questions':null,props.refresh)
 const {data:stats}=useLoad(can('research:read')?'/market/rag/stats':null,props.refresh)
 const [search,setSearch]=useState(null),[asked,setAsked]=useState(0)
 const {data:quota}=useLoad('/ai/quota',props.refresh+asked),daily=quota?.daily_calls,left=daily?.limit==null?null:Math.max(0,daily.limit-daily.used-quota.waiting)
 async function ask(){setBusy(true);setError('');setResult(null);try{
   if(tab==='finance'){const r=await post('/wealth/ask',{question});await waitJob({id:r.job_id});setResult({kind:'finance',...await api('/wealth/questions/'+r.question_id)})}
   else{const job=await post('/market/rag/ask',{question,symbol:symbol||null});setResult({kind:'rag',...await waitJob(job)})}
  }catch(e){setError(e.message)}finally{setBusy(false);setAsked(x=>x+1)}}
 async function find(){setError('');try{setSearch(await api('/market/rag/search?q='+encodeURIComponent(question)+(symbol?'&symbol='+encodeURIComponent(symbol):'')))}catch(e){setError(e.message)}}
 return <><Heading eyebrow="CROSS-MODULE AI" title="AI 財務顧問" subtitle="模型只負責挑選查詢工具與撰寫回答；所有數字由程式計算並附在下方，可逐項核對。"/>{!space.personal&&tab==='finance'&&<Notice>會用「{space.name}」中你看得到的資料回答；問題與回答只有你自己看得到。</Notice>}
  <div className="tabs page-tabs">{kinds.map(([k,l])=><button key={k} className={tab===k?'active':''} onClick={()=>{setTab(k);setResult(null);setSearch(null)}}>{l}</button>)}</div>
  <Panel><div className="form-stack padded"><ErrorBox message={error}/><Field label="問題"><textarea rows={3} value={question} onChange={e=>setQuestion(e.target.value)}/></Field>
   {tab==='rag'&&<Field label="限定個股（可省略）"><input value={symbol} onChange={e=>setSymbol(e.target.value)} placeholder="2330"/></Field>}
   <div className="row-actions"><Button busy={busy} disabled={left===0} onClick={ask}><Sparkles size={15}/>詢問</Button>{tab==='rag'&&<Button secondary onClick={find}><Search size={15}/>只檢索不問模型</Button>}</div>
   {tab==='rag'&&stats&&<small className="muted">已索引 {fmt(stats.indexed_events)} / {fmt(stats.events)} 則事件 · {fmt(stats.chunks)} 段（向量 {fmt(stats.embedded)}）</small>}
   {tab==='finance'&&<small className="muted">{left!=null&&`過去 24 小時已用 ${daily.used}／${daily.limit} 次模型呼叫（每題約 2 次）。`}{props.me?.role==='admin'?'模型在「記帳設定 → AI 分類與顧問」選擇；可在「外部 MCP」加入其他資料服務的工具。':quota&&!quota.model_ready?'系統管理員尚未設定模型。':'模型由系統管理員設定。'}</small>}</div></Panel>
  {result?.kind==='finance'&&<Panel title="回答" description={result.status==='failed'?result.error:''}><div className="padded"><p className="answer">{result.answer?.answer}</p></div><h3 className="padded small muted">數據依據</h3>{(result.results||[]).map(r=><details key={r.id} className="evidence" open={result.answer?.used_calls?.includes(r.id)}><summary>#{r.id} {r.tool.startsWith('ext:')?'外部服務（未經本系統驗證）· '+r.tool.slice(4):r.tool} {JSON.stringify(r.args)}</summary><pre>{JSON.stringify(r.error||r.result,null,1)}</pre></details>)}</Panel>}
  {result?.kind==='rag'&&<Panel title="回答" description={result.message||''}><div className="padded">{result.answer&&<p className="answer">{result.answer}</p>}</div><Hits rows={result.citations?.length?result.citations:result.hits}/></Panel>}
  {search&&<Panel title={'檢索結果（'+(search[0]?.mode==='vector'?'語意':'關鍵字')+'）'}><Hits rows={search}/></Panel>}
  {tab==='finance'&&!!history?.length&&<Panel title="最近的問題"><DataTable rows={history} columns={[{label:'時間',render:x=>dateTime(x.created_at)},{label:'問題',key:'question'},{label:'狀態',render:x=><Badge status={x.status==='answered'?'ok':x.status}>{x.status}</Badge>},{label:'回答',render:x=><small>{x.answer?.answer?.slice(0,80)||x.error}</small>}]}/></Panel>}
 </>
}
function Hits({rows}){return <DataTable rows={rows||[]} empty="沒有相關段落。" columns={[{label:'日期',render:x=>x.published_at?.slice(0,10)},{label:'來源',render:x=><a href={x.url} target="_blank" rel="noopener noreferrer">{x.source}</a>},{label:'段落',render:x=><div><strong>{x.title}</strong><small className="block muted">{x.content.slice(0,180)}</small></div>},{label:'分數',render:x=>x.score==null?'—':x.score.toFixed(2)}]}/>}

function AccountForm({initial,onClose,act}){
 const [form,setForm]=useState(initial||{name:'',kind:'bank',currency:'TWD',opening_balance:0,opening_date:today(),card_aliases:[],statement_day:null,due_day:null,archived:false}),[error,setError]=useState('')
 const set=(k,v)=>setForm(f=>({...f,[k]:v}))
 return <Modal title={initial?'編輯帳戶':'新增帳戶'} onClose={onClose}><form className="form-stack" onSubmit={async e=>{e.preventDefault();setError('');const body={name:form.name,kind:form.kind,currency:form.currency,opening_balance:Number(form.opening_balance)||0,opening_date:form.opening_date||null,card_aliases:form.card_aliases.filter(Boolean),statement_day:form.statement_day||null,due_day:form.due_day||null,archived:!!form.archived,...initial?{version:initial.version}:{}};try{await act(()=>initial?put('/ledger/accounts/'+initial.id,body):post('/ledger/accounts',body),'帳戶已保存');onClose()}catch(x){setError(x.message)}}}>
  <ErrorBox message={error}/><div className="form-grid"><Field label="名稱"><input required value={form.name} onChange={e=>set('name',e.target.value)}/></Field><Field label="類型"><select value={form.kind} onChange={e=>set('kind',e.target.value)}>{Object.entries(kindLabel).map(([k,l])=><option key={k} value={k}>{l}</option>)}</select></Field></div>
  <Field label="幣別" hint={initial?'已有交易的帳戶不能更改幣別':'外幣帳戶以原幣記帳，淨值依台銀牌告中價換算成新台幣'}><select value={form.currency} onChange={e=>set('currency',e.target.value)}>{CURRENCIES.map(c=><option key={c} value={c}>{c}</option>)}</select></Field>
  <div className="form-grid"><Field label={form.kind==='credit_card'?'期初未繳金額':'期初餘額'}><input type="number" step="0.01" value={form.opening_balance} onChange={e=>set('opening_balance',e.target.value)}/></Field><Field label="期初日期" hint="此日之前的交易不計入餘額"><input type="date" value={form.opening_date||''} onChange={e=>set('opening_date',e.target.value)}/></Field></div>
  <Field label="Apple 錢包卡片名稱" hint="捷徑送來的 card 欄位與此相符時自動歸到這個帳戶；多個名稱用逗號分隔"><input value={form.card_aliases.join(',')} onChange={e=>set('card_aliases',e.target.value.split(',').map(x=>x.trim()))}/></Field>
  {form.kind==='credit_card'&&<div className="form-grid"><Field label="結帳日"><input type="number" min="1" max="31" value={form.statement_day||''} onChange={e=>set('statement_day',+e.target.value||null)}/></Field><Field label="繳款日"><input type="number" min="1" max="31" value={form.due_day||''} onChange={e=>set('due_day',+e.target.value||null)}/></Field></div>}
  {initial&&<Check checked={!!form.archived} onChange={e=>set('archived',e.target.checked)}>封存（不計入淨值）</Check>}<div className="modal-actions"><Button type="submit">保存</Button></div></form></Modal>
}

function RouteEditor({label,value,providers,onChange}){
 const local=providers.filter(p=>p.kind==='ollama'),cloud=providers.filter(p=>p.kind!=='ollama')
 return <div className="form-stack"><h3>{label}</h3><Field label="模式"><select value={value.llm_mode} onChange={e=>onChange({...value,llm_mode:e.target.value})}><option value="off">關閉（只用商家記憶，其餘進待審核）</option><option value="local_only">只用地端</option><option value="local_then_cloud">地端優先，失敗改雲端</option><option value="cloud_only">只用雲端</option></select></Field>
  {value.llm_mode!=='off'&&<div className="form-grid">{value.llm_mode!=='cloud_only'&&<Field label="地端模型"><select value={value.local_provider_id||''} onChange={e=>onChange({...value,local_provider_id:e.target.value||null})}><option value="">選擇</option>{local.map(p=><option key={p.id} value={p.id}>{p.name} · {p.model||'未設定'}</option>)}</select></Field>}{value.llm_mode!=='local_only'&&<Field label="雲端模型"><select value={value.cloud_provider_id||''} onChange={e=>onChange({...value,cloud_provider_id:e.target.value||null})}><option value="">選擇</option>{cloud.map(p=><option key={p.id} value={p.id}>{p.name} · {p.model||'未設定'}</option>)}</select></Field>}</div>}</div>
}

export function LedgerSettings(props){
 const can=useContext(Rights),space=useContext(Space),canWrite=can('manage'),canAdd=can('add'),[access,setAccess]=useState(null),[tab,setTab]=useState('accounts'),[editing,setEditing]=useState(null),[newKey,setNewKey]=useState(null),[config,setConfig]=useState(null)
 const {data:accounts}=useLoad('/ledger/accounts',props.refresh)
 const {data:categories}=useLoad('/ledger/categories',props.refresh)
 const {data:keys}=useLoad(canAdd?'/ledger/webhook-keys':null,props.refresh)
 // The AI route, thresholds and embedding server are shared by everyone, so only admins see and change them.
 const admin=props.me?.role==='admin'
 const {data:settings}=useLoad(admin?'/ledger/settings':null,props.refresh)
 const {data:providers}=useLoad(admin?'/llm/providers':null,props.refresh)
 const {data:embedding}=useLoad(admin?'/ledger/embedding/status':null,props.refresh)
 const {data:memory}=useLoad('/ledger/memory',props.refresh)
 const {data:holdings}=useLoad(can('wealth:read')?'/wealth/holdings':null,props.refresh)
 useEffect(()=>{if(settings)setConfig(settings)},[settings])
 const [cat,setCat]=useState({name:'',parent_id:'',kind:'expense',monthly_budget:''}),[hold,setHold]=useState({instrument_id:'',quantity:'',avg_cost:''})
 const parents=(categories||[]).filter(c=>!c.parent_id)
 const tabs=[['accounts','帳戶'],['categories','分類與預算'],...(can('wealth:read')?[['holdings','實盤持股']]:[]),...(admin?[['ai','AI 分類與顧問']]:[]),['memory','商家記憶'],...(canAdd?[['keys','Apple Pay 金鑰']]:[])]
 return <><Heading eyebrow="LEDGER SETTINGS" title="記帳設定" subtitle="帳戶、分類預算、持股、模型路由與 iOS 捷徑金鑰。"/>
  <div className="tabs page-tabs">{tabs.map(([k,l])=><button key={k} className={tab===k?'active':''} onClick={()=>setTab(k)}>{l}</button>)}</div>
  {tab==='accounts'&&<Panel title="帳戶" action={<Button needs="manage" onClick={()=>setEditing({})}><Plus size={15}/>新增帳戶</Button>}><DataTable rows={accounts||[]} empty="尚未建立帳戶。" columns={[{label:'名稱',render:x=><div>{x.name}<AccountNote x={x}/>{x.grants?.some(g=>g.kind==='space')&&<small className="block muted">已分享給 {x.grants.filter(g=>g.kind==='space').map(g=>props.spaces.find(s=>s.id===g.id)?.name).filter(Boolean).join('、')}</small>}{x.grants?.some(g=>g.kind==='user')&&<small className="block muted">對部分成員限制</small>}</div>},{label:'類型',render:x=>kindLabel[x.kind]},{label:'錢包卡片名稱',render:x=>(x.card_aliases||[]).join('、')||'—'},{label:'餘額',render:x=><Amount value={x.balance} currency={x.currency} twd={x.balance_twd}/>},{label:'狀態',render:x=>x.archived?'封存':'使用中'},{label:'',render:x=>!x.shared_by&&<div className="row-actions">{x.access==='full'&&<Button needs="manage" ghost onClick={()=>setEditing(x)}>編輯</Button>}{can('ledger:write')&&(space.personal?props.spaces.some(s=>!s.archived):true)&&<Button ghost onClick={()=>setAccess(x)}>{space.personal?'分享給家人':can('own')?'誰看得到・持分':'我的持分'}</Button>}</div>}]}/></Panel>}
  {access&&<AccountAccess account={access} spaces={props.spaces} me={props.me} act={props.act} onClose={()=>setAccess(null)}/>}
  {editing&&<AccountForm initial={editing.id?editing:null} onClose={()=>setEditing(null)} act={props.act}/>}
  {tab==='categories'&&<Panel title="分類與月預算" description="預算填在大類會包含其子分類；留空代表不追蹤。"><Can needs="manage"><form className="toolbar" onSubmit={e=>{e.preventDefault();props.act(()=>post('/ledger/categories',{...cat,parent_id:cat.parent_id||null,monthly_budget:cat.monthly_budget===''?null:Number(cat.monthly_budget)}),'已新增分類').then(()=>setCat({name:'',parent_id:'',kind:'expense',monthly_budget:''})).catch(()=>{})}}><input required placeholder="新分類名稱" value={cat.name} onChange={e=>setCat({...cat,name:e.target.value})}/><select value={cat.parent_id} onChange={e=>setCat({...cat,parent_id:e.target.value})}><option value="">（大類）</option>{parents.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select><select value={cat.kind} onChange={e=>setCat({...cat,kind:e.target.value})}><option value="expense">支出</option><option value="income">收入</option><option value="transfer">轉帳</option></select><input type="number" placeholder="月預算" value={cat.monthly_budget} onChange={e=>setCat({...cat,monthly_budget:e.target.value})}/><Button type="submit"><Plus size={15}/>新增</Button></form></Can>
   <DataTable rows={categories||[]} columns={[{label:'分類',render:x=><span style={{paddingLeft:x.parent_id?18:0}}>{x.parent_id?'└ ':''}{x.name}</span>},{label:'類型',render:x=>({expense:'支出',income:'收入',transfer:'轉帳'})[x.kind]},{label:'說明',key:'description'},{label:'月預算',render:x=>x.kind!=='expense'?'—':!canWrite?x.monthly_budget==null?'不追蹤':money(x.monthly_budget):<input key={x.version} type="number" min="0" defaultValue={x.monthly_budget??''} placeholder="不追蹤" onBlur={e=>{const v=e.target.value===''?null:Number(e.target.value);if(v!==(x.monthly_budget??null))props.act(()=>put('/ledger/categories/'+x.id,{name:x.name,parent_id:x.parent_id,kind:x.kind,monthly_budget:v,description:x.description,sort:x.sort,archived:x.archived,version:x.version}),'預算已保存').catch(()=>{})}}/>},{label:'',render:x=><Check disabled={!canWrite} checked={!x.archived} onChange={e=>props.act(()=>put('/ledger/categories/'+x.id,{name:x.name,parent_id:x.parent_id,kind:x.kind,monthly_budget:x.monthly_budget,description:x.description,sort:x.sort,archived:!e.target.checked,version:x.version}),'已更新').catch(()=>{})}>使用中</Check>}]}/></Panel>}
  {tab==='holdings'&&<Panel title="實盤持股" description="以最近收盤價計入淨值。股數填 0 代表出清。"><Can needs="wealth:write"><form className="toolbar" onSubmit={e=>{e.preventDefault();props.act(()=>put('/wealth/holdings',{instrument_id:hold.instrument_id,quantity:Number(hold.quantity),avg_cost:Number(hold.avg_cost)||0}),'持股已保存').then(()=>setHold({instrument_id:'',quantity:'',avg_cost:''})).catch(()=>{})}}><input required placeholder="代號，如 0050" value={hold.instrument_id} onChange={e=>setHold({...hold,instrument_id:e.target.value})}/><input required type="number" min="0" placeholder="股數" value={hold.quantity} onChange={e=>setHold({...hold,quantity:e.target.value})}/><input type="number" min="0" step="0.01" placeholder="平均成本" value={hold.avg_cost} onChange={e=>setHold({...hold,avg_cost:e.target.value})}/><Button type="submit"><Plus size={15}/>保存</Button></form></Can>
   <DataTable rows={holdings||[]} empty="尚未登錄持股。" columns={[{label:'標的',render:x=>x.code+' '+x.name},{label:'股數',render:x=>fmt(x.quantity)},{label:'成本',render:x=>fmt(x.avg_cost,2)},{label:'收盤',render:x=>x.price?fmt(x.price,2)+'（'+x.price_date+'）':'—'},{label:'市值',render:x=>money(x.market_value)},...can('wealth:write')?[{label:'',render:x=><button className="icon-button" aria-label="刪除" onClick={()=>props.act(()=>del('/wealth/holdings/'+x.id),'已刪除').catch(()=>{})}><Trash2 size={14}/></button>}]:[]]}/></Panel>}
  {tab==='ai'&&admin&&config&&<div className="two-columns"><Panel title="分類與顧問模型" description="沿用模型與成本頁的配額、預算控制；記帳分類建議另建一組 Ollama 設定並調高每日呼叫數。"><div className="form-stack padded">
    <RouteEditor label="A9 記帳分類" value={config.classify_route} providers={providers||[]} onChange={v=>setConfig({...config,classify_route:v})}/>
    <RouteEditor label="A10 AI 財務顧問與策略草稿（所有人共用）" value={config.advisor_route} providers={providers||[]} onChange={v=>setConfig({...config,advisor_route:v})}/>
    <div className="form-grid"><Field label="向量相似門檻" hint="bge-m3 實測：0.85 以上幾乎都是同商家"><input type="number" step="0.01" min="0.5" max="0.99" value={config.similarity_threshold} onChange={e=>setConfig({...config,similarity_threshold:+e.target.value})}/></Field><Field label="待審核門檻" hint="模型信心低於此值進待審核"><input type="number" step="0.05" min="0" max="1" value={config.review_threshold} onChange={e=>setConfig({...config,review_threshold:+e.target.value})}/></Field></div>
    <div className="form-grid"><Field label="對帳日期容許（天）"><input type="number" min="0" max="10" value={config.match_window_days} onChange={e=>setConfig({...config,match_window_days:+e.target.value})}/></Field><Field label="預算提醒門檻" hint="逗號分隔，如 0.8,1"><input defaultValue={config.budget_alert_levels.join(',')} onBlur={e=>setConfig({...config,budget_alert_levels:e.target.value.split(',').map(Number).filter(x=>x>0)})}/></Field></div>
    <Check checked={config.memorize_llm} onChange={e=>setConfig({...config,memorize_llm:e.target.checked})}>模型高信心結果也寫入商家記憶（下次零成本）</Check><Check checked={config.budget_alerts} onChange={e=>setConfig({...config,budget_alerts:e.target.checked})}>開放預算提醒（每天 21:00，由每個人自己的 Telegram bot 發送）</Check>
    <Button onClick={()=>props.act(()=>put('/ledger/settings',config),'設定已保存').catch(()=>{})}>保存設定</Button></div></Panel>
   <Panel title="Embedding server（bge-m3）" action={<Badge status={embedding?.ok?'ok':'error'}>{embedding?.ok?'連線正常':'無法使用'}</Badge>}><div className="padded form-stack"><div className="inline-stats"><span>模型 <b>{embedding?.model}</b></span><span>維度 <b>{embedding?.dimensions||'—'}</b></span><span>延遲 <b>{embedding?.latency_ms!=null?embedding.latency_ms+' ms':'—'}</b></span><span>主機 <b>{embedding?.host||'—'}</b></span></div>{embedding?.message&&<Notice>{embedding.message}</Notice>}
    <small className="muted">商家記憶：{embedding?.memory?.embedded??0} 已向量化／{embedding?.memory?.missing??0} 待補；RAG 段落：{embedding?.document_chunks?.embedded??0}／{embedding?.document_chunks?.missing??0}。server 停機時只會跳過向量比對，交易不會遺失。</small>
    <div className="row-actions"><Button secondary onClick={()=>props.act(()=>post('/market/rag/index'),'已排入 RAG 索引').catch(()=>{})}><RefreshCw size={15}/>索引新公告與新聞</Button><Button ghost onClick={()=>confirm('換了 embedding 模型才需要重算。清除所有向量並重新計算？')&&props.act(()=>post('/ledger/embeddings/rebuild'),'已排入重算').catch(()=>{})}>重算全部向量</Button></div></div></Panel></div>}
  {tab==='memory'&&<Panel title="商家記憶" description="手動改分類或高信心模型結果會寫在這裡；刪除後下次會重新判斷。"><DataTable rows={memory||[]} empty="還沒有商家記憶。" columns={[{label:'商家',render:x=><div><strong>{x.merchant_norm}</strong><small className="block muted">{x.sample_raw}</small></div>},{label:'分類',key:'category_name'},{label:'來源',render:x=>x.source==='user'?'手動':'模型'},{label:'命中',key:'hits'},{label:'向量',render:x=>x.embedded?'✓':'待補'},...canWrite?[{label:'',render:x=><button className="icon-button" aria-label="刪除" onClick={()=>props.act(()=>del('/ledger/memory/'+x.id),'已刪除').catch(()=>{})}><Trash2 size={14}/></button>}]:[]]}/></Panel>}
  {tab==='keys'&&<Panel title="Apple Pay Webhook 金鑰" description="iOS 捷徑以 X-API-Key 標頭送出；資料庫只保存 SHA-256。設定步驟見 docs/apple-pay-shortcut.md。" action={<Button onClick={()=>props.act(()=>post('/ledger/webhook-keys',{name:'iPhone '+today(),space_id:space.personal?null:space.id}),'已產生金鑰').then(setNewKey).catch(()=>{})}><KeyRound size={15}/>產生新金鑰</Button>}>{!space.personal&&<div className="padded"><Notice>在這裡產生的金鑰會把付款記到「{space.name}」，成員都看得到。要記到自己的帳本，請先切回「個人」再產生。若你之後不能在這本帳記帳，付款會改記到你的個人帳本，不會遺失。</Notice></div>}
   {newKey&&<div className="padded"><Notice><strong>只顯示這一次：</strong><code className="secret">{newKey.api_key}</code> <Button ghost onClick={()=>navigator.clipboard?.writeText(newKey.api_key)}><Copy size={14}/>複製</Button></Notice></div>}
   <DataTable rows={keys||[]} empty="尚未產生金鑰。" columns={[{label:'名稱',key:'name'},{label:'記到',render:x=>!x.space_id?'個人':props.spaces.find(s=>s.id===x.space_id)?.name||'個人'},{label:'前綴',render:x=><code>{x.prefix}…</code>},{label:'建立',render:x=>dateTime(x.created_at)},{label:'最後使用',render:x=>x.last_used_at?dateTime(x.last_used_at):'尚未使用'},{label:'狀態',render:x=>x.revoked_at?<Badge status="error">已撤銷</Badge>:<Badge status="ok">有效</Badge>},{label:'',render:x=>!x.revoked_at&&<Button ghost onClick={()=>confirm('撤銷後此金鑰立即失效，確定？')&&props.act(()=>del('/ledger/webhook-keys/'+x.id),'已撤銷').catch(()=>{})}>撤銷</Button>}]}/></Panel>}
 </>
}
