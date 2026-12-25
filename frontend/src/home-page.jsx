// The first page: what one owns, what has to be done next, the money of this month, shares, and accounts.
import React,{useContext,useMemo,useState} from 'react'
import {ArrowRight,Check as CheckIcon,PiggyBank,Plus} from 'lucide-react'
import {fmt,pct,post} from './api'
import {Badge,Button,Can,Empty,ErrorBox,Failed,Heading,Loading,Move,Notice,Panel,Rights,Space,TabBar,useLoad,useWidth} from './components'
import {AccountIcon,AccountNote,Amount,Bar,BudgetBars,HiddenPart,SIGN,SharedAccount,Unconverted,kindLabel,money} from './money'
import {accountsOf,amountText,doneWord,left,short,usePaid,weekday} from './reminders-page'
import {colorIn,groupSpending} from './spending-charts'
import {memberName} from './split-panel'

const DAY=864e5,at=d=>Date.parse(d+'T00:00:00Z'),RANGES=[['7D',7],['30D',30],['90D',90],['1Y',365]]
const monthDay=d=>`${Number(d.slice(5,7))}/${Number(d.slice(8,10))}`

// ---------- net worth over time ----------

/** A few round values that the curve lies between, and how to write them. */
function scale(values){
 const low=Math.min(...values),high=Math.max(...values),span=Math.max(high-low,Math.abs(high)*.01,100),step=(([a,b])=>[1,2,2.5,5,10].find(x=>x*b>=a)*b)((x=>[x,10**Math.floor(Math.log10(x))])(span/2)),from=Math.floor(low/step)*step,ticks=[]
 for(let v=from;ticks.length<2||v<high+step*.001&&ticks.length<6;v+=step)ticks.push(v)
 if(ticks.at(-1)<high)ticks.push(ticks.at(-1)+step)
 const wan=Math.max(...ticks.map(Math.abs))>=1e5
 return {ticks,label:v=>wan?Number((v/1e4).toFixed(2)).toLocaleString('zh-TW')+'萬':fmt(v)}
}
function WorthChart({series,days}){
 const [box,width]=useWidth(),[on,choose]=useState(null),H=190,L=58,R=10,T=12,B=26,last=series.at(-1),end=at(last.date)
 const rows=series.filter(x=>at(x.date)>=end-days*DAY),start=at(rows[0].date),{ticks,label}=scale(rows.map(x=>x.net_worth)),low=ticks[0],high=ticks.at(-1)
 const x=d=>end===start?width-R:L+(at(d)-start)/(end-start)*(width-L-R),y=v=>T+(high-v)/(high-low)*(H-T-B),line=rows.map(r=>`${x(r.date).toFixed(1)} ${y(r.net_worth).toFixed(1)}`).join('L')
 const shown=rows[Math.min(on??rows.length-1,rows.length-1)],middle=width>420&&rows.length>4&&rows[Math.floor(rows.length/2)]
 const move=e=>{const px=e.clientX-e.currentTarget.getBoundingClientRect().left;let best=0;rows.forEach((r,i)=>{if(Math.abs(x(r.date)-px)<Math.abs(x(rows[best].date)-px))best=i});choose(best)}
 const keys=e=>{const step={ArrowLeft:-1,ArrowRight:1}[e.key];if(step){e.preventDefault();choose(i=>Math.max(0,Math.min(rows.length-1,(i??rows.length-1)+step)))}}
 const text=`${monthDay(shown.date)} 淨值 ${money(shown.net_worth)}，信用卡未繳 ${money(shown.liabilities)}`
 return <div className="worth-chart" ref={box} tabIndex={0} role="slider" aria-label="淨值走勢" aria-valuemin={0} aria-valuemax={rows.length-1} aria-valuenow={rows.indexOf(shown)} aria-valuetext={text} onPointerMove={move} onPointerDown={move} onPointerLeave={()=>choose(null)} onKeyDown={keys} onBlur={()=>choose(null)}>
  {width>0&&<svg width={width} height={H} aria-hidden="true">
   <defs><linearGradient id="worth" x1="0" x2="0" y1="0" y2="1"><stop offset="0" className="from"/><stop offset="1" className="to"/></linearGradient></defs>
   {ticks.map(t=><g key={t}><line className="grid" x1={L} x2={width-R} y1={y(t)} y2={y(t)}/><text x={L-8} y={y(t)+4} textAnchor="end">{label(t)}</text></g>)}
   {rows.length>1&&<><path className="under" d={`M${line}L${x(last.date)} ${y(low)}L${x(rows[0].date)} ${y(low)}Z`}/><path className="line" d={'M'+line}/><text x={L} y={H-6}>{monthDay(rows[0].date)}</text>{middle&&<text x={x(middle.date)} y={H-6} textAnchor="middle">{monthDay(middle.date)}</text>}</>}
   <text x={width-R} y={H-6} textAnchor="end">{monthDay(last.date)}</text>
   {on!=null&&<line className="cross" x1={x(shown.date)} x2={x(shown.date)} y1={T} y2={H-B}/>}
   <circle cx={x(shown.date)} cy={y(shown.net_worth)} r="4.5"/></svg>}
  {on!=null&&<div className="worth-tip" style={{left:Math.max(84,Math.min(width-84,x(shown.date))),top:Math.max(0,y(shown.net_worth)-12)}}><span>{shown.date}</span><b>{money(shown.net_worth)}</b><span>卡費未繳 {money(shown.liabilities)}</span></div>}
 </div>
}

/** Against the last evening of the month before; yellow and amber, because green and red belong to shares. */
function Change({now,series,start}){
 const before=series.filter(x=>x.date<start).at(-1);if(!before)return <div className="hero-pill">從本月開始記錄</div>
 const by=now-before.net_worth,recent=at(start)-at(before.date)<=31*DAY,than=recent?'比上月':`比 ${monthDay(before.date)}`,part=before.net_worth>0?`（${by<0?'−':'+'}${pct(Math.abs(by/before.net_worth))}）`:''
 return Math.round(by)===0?<div className="hero-pill">{recent?'和上月':'和 '+monthDay(before.date)+' '}相同</div>:<div className={'hero-pill'+(by<0?' down':'')}>{than}{by<0?'少':'多'} <b>{money(Math.abs(by))}{part}</b></div>
}

function Hero({data,name,save}){
 const [range,choose]=useState('30D'),total=Math.max(data.cash,0)+data.securities+Math.max(data.liabilities,0)||1
 const parts=[['現金與存款',data.cash,'cash',''],['實盤持股',data.securities,'shares',data.unpriced_holdings?.length?'缺報價：'+data.unpriced_holdings.join('、'):''],['信用卡未繳',data.liabilities,'debt','']]
 const rates=Object.entries(data.fx||{}).filter(([,r])=>r.rate).map(([c,r])=>` · 1 ${c}＝${fmt(r.rate,r.rate<1?4:2)}${r.stale?'（'+r.date+'）':''}`).join('')
 return <section className="hero" aria-label="總淨資產"><div>
   <div className="hero-top"><span>總淨資產</span><span className="hero-book">{name}</span></div>
   <strong className="hero-amount">{money(data.net_worth)}</strong><Change now={data.net_worth} series={data.series} start={data.month.start}/>
   <div className="hero-bar" aria-hidden="true">{parts.map(([l,v,k])=>v>0&&<i key={k} className={k} style={{width:v/total*100+'%'}}/>)}</div>
   <dl className="hero-parts">{parts.map(([l,v,k,missing])=><div key={k}><dt><i className={k}/>{l}</dt><dd>{k==='debt'&&v>0?'−':''}{money(v)}</dd>{missing&&<small>{missing}</small>}</div>)}</dl>
   <p className="hero-date">截至 {data.as_of}{rates}{save&&<button type="button" className="text-button phone-only" onClick={save}>保存快照</button>}</p></div>
  <div className="hero-curve"><header><span>淨值走勢</span><div className="tabs" role="group" aria-label="期間">{RANGES.map(([k])=><button type="button" key={k} aria-pressed={range===k} onClick={()=>choose(k)}>{k}</button>)}</div></header>
   {data.series.length>1?<WorthChart series={data.series} days={RANGES.find(x=>x[0]===range)[1]}/>:<p className="hero-none">每晚 23:50 記下當天的淨值，明天開始就看得到曲線。</p>}</div></section>
}

/** Nobody has recorded anything yet. */
function FirstSteps({name,props}){
 const can=useContext(Rights),steps=[['manage','新增銀行、現金和信用卡','新增帳戶',()=>props.go('settings/ledger/accounts')],['add','記下第一筆花費','記一筆',props.add],['wealth:write','登錄實盤持股','登錄持股',()=>props.go('settings/ledger/holdings')]].filter(x=>can(x[0]))
 return <section className="hero" aria-label="總淨資產"><div><div className="hero-top"><span>總淨資產</span><span className="hero-book">{name}</span></div><strong className="hero-amount">NT$0</strong><div className="hero-pill">還沒有帳戶</div><p className="hero-date">有了帳戶之後，每晚 23:50 會記下當天的淨值，並畫成曲線。</p></div>
  {!!steps.length&&<div className="hero-steps"><h2>{['','一','兩','三'][steps.length]}步開始</h2><ol>{steps.map(([k,text,label,run],i)=><li key={k}><span>{text}</span><Button className={i?'secondary':''} onClick={run}>{label}</Button></li>)}</ol></div>}</section>
}

// ---------- what has to be done ----------

function Todo({tone='',mark,small,title,text,children,onClick}){
 const inside=<><span className={'todo-mark '+tone}>{mark}{small&&<small>{small}</small>}</span><span className="todo-what"><strong>{title}</strong>{text&&<small>{text}</small>}</span>{children}</>
 return onClick?<button type="button" className="todo" onClick={onClick}>{inside}</button>:<div className="todo">{inside}</div>
}
function Next({props,review}){
 const can=useContext(Rights),space=useContext(Space),bills=space.personal?(props.due?.items||[]).filter(x=>['overdue','soon'].includes(x.state)):[]
 const {data:accounts}=useLoad(bills.length?accountsOf(props.me):null,props.refresh),[paid,dialog]=usePaid(props,accounts||[])
 // A report without the model is news for whoever looks after the model, and only until the next one goes out well.
 const {data:flows}=useLoad(can('admin')&&props.system?.llm_enabled?'/research-flows':null,props.refresh)
 const without=(flows?.flows||[]).filter(f=>f.enabled&&f.last_sent&&!f.last_sent.ai&&f.last_sent.expected&&Date.now()-Date.parse(f.last_sent.at)<4*DAY)
 const sort=!!review&&can('edit_own'),most=sort||without.length?2:3   // three beside each other, or two and two
 if(!bills.length&&!without.length&&!sort)return null
 return <section className="next" aria-label="接下來需要處理"><header className="section-head"><h2>接下來需要處理</h2>{!!bills.length&&<button type="button" className="text-button" onClick={()=>props.go('reminders')}>全部提醒{bills.length>most?`（${bills.length} 件 7 天內到期）`:''}<ArrowRight size={15}/></button>}</header><div className="todos">
  {bills.slice(0,most).map(x=><Todo key={x.id} tone={x.state==='overdue'?'late':'soon'} mark={short(x.due_on)} small={weekday(x.due_on)} title={<>{x.name}{x.amount!=null&&<> <span className="nowrap">{amountText(x.amount,x.currency)}</span></>}</>} text={left(x.days_left)+(x.rhythm?' · '+x.rhythm:'')}><Button needs="ledger:write" secondary disabled={props.busy||!accounts} onClick={()=>paid(x)}><CheckIcon size={15}/>{doneWord(x)}</Button></Todo>)}
  {sort&&<Todo mark={review} title={`${review} 筆待審核`} text="確認一次，之後同一個商家會自動分類" onClick={()=>props.go('ledger/review')}><span className="todo-go">去確認</span></Todo>}
  {without.map(f=><Todo key={f.id} tone="late" mark="AI" title={`${f.name}寄出的是沒有 AI 的版本`} text={f.last_sent.rule||f.last_sent.why} onClick={()=>props.go('ai/flows')}><span className="todo-go">看原因</span></Todo>)}
 </div>{dialog}</section>
}

// ---------- this month ----------

function Month({data,categories,props}){
 const m=data.month,rows=data.budgets||[],named=n=>(categories||[]).find(c=>!c.parent_id&&c.name===n),spent=m.by_parent||[]
 // The colours of the chart on the ledger page: worked out from the same sums.
 const groups=useMemo(()=>groupSpending(spent.map(x=>({category_id:named(x.category)?.id||null,amount:x.amount,count:x.count})),categories),[data,categories]),color=colorIn(groups,categories)
 const covered=new Set(rows.map(r=>r.category.split('／')[0])),rest=spent.filter(x=>!covered.has(x.category)&&x.amount>0),kept=m.income>0?Math.round((m.income-m.spending)/m.income*100):null
 const link=<Button needs="manage" ghost onClick={()=>props.go('settings/ledger/categories')}>{rows.length?'調整預算':'設定預算'}</Button>
 return <Panel title={`本月收支與預算 · ${m.start.slice(0,7)}`} description={`收入 ${money(m.income)} · 支出 ${money(m.spending)}${kept==null?'':` · 結餘率 ${kept}%`}`} action={link}><div className="padded">
  {!!rows.length&&<BudgetBars short rows={rows} colorOf={r=>color(r.category_id)} countOf={r=>r.category.includes('／')?null:spent.find(x=>x.category===r.category)?.count||0}/>}
  {!rows.length&&!rest.length&&<Can needs="add" otherwise={<Empty title="這個月還沒有支出"/>}><Empty title="這個月還沒有支出" text="記下第一筆之後，這裡會顯示錢花在哪裡。"/></Can>}
  {!!rest.length&&!!rows.length&&<p className="budget-other">沒有設預算：{rest.map(x=>`${x.category} ${money(x.amount)}`).join('、')}</p>}
  {!!rest.length&&!rows.length&&<div className="budget-list">{rest.map(x=>{const c=named(x.category),tint=c?color(c.id):'var(--cat-other)';return <div key={x.category} className="budget-row"><div className="budget-label"><span className="budget-name"><i style={{background:tint}}/><strong>{x.category}</strong><small className="muted">{x.count} 筆</small></span><b>{money(x.amount)}</b></div><Bar ratio={x.amount/m.spending} color={tint}/></div>})}</div>}
 </div></Panel>
}

// ---------- shares, or what else belongs beside the month ----------

function Shares({data,index,fresh,props}){
 const can=useContext(Rights),[all,showAll]=useState(false),rows=[...data.holdings||[]].sort((a,b)=>(b.market_value||0)-(a.market_value||0)),paper=data.paper_accounts||[],priced=rows.filter(x=>x.unrealized!=null),gain=priced.reduce((s,x)=>s+x.unrealized,0),open=can('research:write')
 const row=x=>{const inside=<><span><strong>{x.code} {x.name}</strong><small>{fmt(x.quantity)} 股 · {x.price?`收盤 ${fmt(x.price,2)}`:'還沒有報價'}</small></span><span><strong>{money(x.market_value)}</strong>{x.unrealized!=null&&<small><Move value={x.unrealized}>{money(Math.abs(x.unrealized))}{x.cost>0&&`（${pct(Math.abs(x.unrealized/x.cost))}）`}</Move></small>}</span></>
  return open?<button type="button" key={x.id} onClick={()=>{props.setSelected(x.instrument_id);props.go('research/stock')}}>{inside}</button>:<div key={x.id}>{inside}</div>}
 return <section className="cockpit" aria-label="台股與持股">
  {index&&<header><div><small>台股加權 · {monthDay(index.date)} 收盤</small><p><strong>{fmt(index.close,2)}</strong> <Move value={index.change} none=""/></p></div><Button className="small" onClick={()=>props.go('research')}>看研究</Button></header>}
  {rows.length?<><div className="cockpit-line"><span>我的持股（共 {rows.length} 檔）</span>{!!priced.length&&<span>未實現 <Move value={gain}>{money(Math.abs(gain))}</Move></span>}</div><div className="cockpit-rows">{(all?rows:rows.slice(0,5)).map(row)}</div></>:<div className="cockpit-line"><span>還沒有登錄持股。登錄之後，市值會計入淨值。</span>{!fresh&&<Button needs="wealth:write" className="small" onClick={()=>props.go('settings/ledger/holdings')}>登錄持股</Button>}</div>}
  {(!!rows.length||!!paper.length)&&<footer><span>{rows.length?`實盤市值 ${money(data.securities)}`:''}{paper.map(x=><small key={x.id}>{x.name}（模擬，不計入淨值）{money(x.equity)}</small>)}</span><div className="row-actions">{rows.length>5&&<Button className="small" onClick={()=>showAll(!all)}>{all?'只看前 5 檔':`看全部 ${rows.length} 檔`}</Button>}{!!rows.length&&<Button needs="wealth:write" className="small" onClick={()=>props.go('settings/ledger/holdings')}>維護持股</Button>}</div></footer>}</section>
}
function Settling({month,props}){
 const space=useContext(Space),{data,error}=useLoad('/ledger/balances?month='+month,props.refresh),members=(data?.members||[]).map(m=>({...m,display_name:m.name})),name=id=>memberName(members,props.me,id),open=members.filter(m=>Math.abs(m.balance)>=.5)
 return <Panel title="分帳結算" description={space.members.filter(m=>!m.left).map(m=>m.display_name).join('、')} action={<button type="button" className="text-button" onClick={()=>props.go('ledger')}>看明細<ArrowRight size={15}/></button>}><div className="padded"><ErrorBox message={error}/>
  {!data?!error&&<Loading/>:open.length?<><ul className="owe-list">{open.map(m=><li key={m.user_id}><span>{name(m.user_id)}{m.left?'（已離開）':''}</span><strong className={m.balance>0?'gets':'owes'}>{m.balance>0?'可以收回 ':'還要付 '}{money(Math.abs(m.balance))}</strong></li>)}</ul>{(data.suggestions||[]).map((x,i)=><p key={i} className="settle"><span>建議：{name(x.from_user)} 還給 {name(x.to_user)}</span><b>{money(x.amount)}</b></p>)}</>:<p className="muted">大家都結清了。</p>}
  {members.some(m=>m.month)&&<div className="settle-month"><h3>本月各自分攤</h3>{members.filter(m=>m.month).map(m=><p key={m.user_id} className="settle"><span>{name(m.user_id)}</span><b>{money(m.month)}</b></p>)}</div>}</div></Panel>
}
function Latest({month,props}){
 const {data,error}=useLoad(`/ledger/transactions?start=${month}-01&limit=200`,props.refresh)
 return <Panel title="本月消費概覽" description={data?`本月 ${data.length>=200?'200 筆以上':data.length+' 筆'}交易`:''} action={<button type="button" className="text-button" onClick={()=>props.go('ledger')}>看明細<ArrowRight size={15}/></button>}><div className="padded"><ErrorBox message={error}/>
  {!data?!error&&<Loading/>:data.length?data.slice(0,6).map(x=><p key={x.id} className="settle"><span><strong>{x.merchant_raw}</strong><small className="block muted">{monthDay(new Date(Date.parse(x.occurred_at)+8*36e5).toISOString())} · {x.category_name||'未分類'}</small></span><b className="nowrap"><Amount value={x.amount} currency={x.currency} twd={x.amount_twd} billed={x.billed} sign={SIGN[x.direction]}/></b></p>):<p className="muted">這個月還沒有交易。</p>}</div></Panel>
}

// ---------- accounts ----------

function Accounts({rows,props}){
 const [all,showAll]=useState(false),[looking,look]=useState(null)
 return <section aria-label="帳戶餘額"><header className="section-head"><h2>帳戶餘額（{rows.length}）</h2><div className="row-actions">{rows.length>4&&<button type="button" className="text-button" aria-expanded={all} onClick={()=>showAll(!all)}>{all?'只看前 4 個':`展開全部 ${rows.length} 個`}</button>}<Can needs="manage"><button type="button" className="text-button" onClick={()=>props.go('settings/ledger/accounts')}>管理帳戶</button></Can></div></header>
  {rows.length?<div className="accounts">{(all?rows:rows.slice(0,4)).map(x=><div key={x.id} className="account"><span className="stock-avatar"><AccountIcon kind={x.kind}/></span><div><span>{x.name}</span><strong><Amount value={x.balance} currency={x.currency} twd={x.balance_twd}/></strong>
   <small>{x.kind==='credit_card'?<>{x.balance>0?<b>未繳卡費</b>:'信用卡'}{!!x.unreconciled&&` · ${x.unreconciled} 筆未對帳`}</>:x.name===kindLabel[x.kind]?'':kindLabel[x.kind]}</small><AccountNote x={x}/>{x.shared_by&&x.access==='read'&&<button type="button" className="text-button" onClick={()=>look(x)}>看交易</button>}</div></div>)}</div>:<Panel><Empty title="還沒有帳戶"/></Panel>}
  {looking&&<SharedAccount account={looking} onClose={()=>look(null)}/>}</section>
}

export function Home(props){
 const can=useContext(Rights),space=useContext(Space),research=can('research:read'),ledger=can('ledger:read')
 const {data,error}=useLoad('/wealth/overview?days=370',props.refresh),{data:categories}=useLoad(ledger?'/ledger/categories':null,props.refresh),{data:index}=useLoad(research&&space.personal?'/market/index':null,props.refresh)
 const save=can('wealth:write')?()=>props.act(()=>post('/wealth/snapshots'),'已保存今天的淨值').catch(()=>{}):null
 if(!data)return error?<Failed message={error}/>:<div className="home"><div className="hero waiting-hero"><Loading lines={4}/><Loading lines={4}/></div><Panel><Loading lines={4}/></Panel></div>
 const accounts=data.accounts.filter(x=>!x.archived),name=space.personal?'個人帳本':space.name,month=data.month.start.slice(0,7),empty=!accounts.length&&!data.holdings.length&&!data.month.by_parent.length,shares=data.holdings.length>0||research&&space.personal
 return <div className="home"><Heading>{save&&!empty&&<Button secondary className="desktop-only" onClick={save}><PiggyBank size={15}/>保存快照</Button>}</Heading>
  <ErrorBox message={error}/><Unconverted accounts={data.unconverted_accounts} count={data.month.unconverted}/><HiddenPart hidden={data.month.hidden}/>
  {empty?<FirstSteps name={name} props={props}/>:<Hero data={data} name={name} save={save}/>}
  <Next props={props} review={data.review?.needs_review}/>
  {(!empty||index)&&<div className={'two-columns'+(empty?' one':'')}>{!empty&&<Month data={data} categories={categories} props={props}/>}<div className="beside">{!space.personal&&ledger&&<Settling month={month} props={props}/>}{shares?<Shares data={data} index={index} fresh={empty} props={props}/>:space.personal&&ledger&&<Latest month={month} props={props}/>}</div></div>}
  {!empty&&<Accounts rows={accounts} props={props}/>}
 </div>
}
