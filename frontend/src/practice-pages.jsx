// 台股研究 without real money: trying a rule on the past, an account with practice money, and prices to watch.
import React,{useState} from 'react'
import {Play,Plus,RefreshCw} from 'lucide-react'
import {OrderBook,StockSelect} from './research-pages'
import {api,dateTime,fmt,patch,post,stockName,waitJob} from './api'
import {Badge,Button,Can,Chart,Check,DataTable,Empty,ErrorBox,Field,FirstOf,Heading,Item,Loading,Modal,Move,Notice,Panel,Stat,useLoad} from './components'

const RULES={ma_cross:'均線交叉',breakout:'區間突破'},COMMON=x=>['TWSE','TPEX'].includes(x.market)&&x.kind==='stock'

// ---------- 策略回測 ----------

export function Backtests(props){
 const {data:saved}=useLoad('/backtests',props.refresh),{data:strategies}=useLoad('/strategies')
 const [picked,pick]=useState(null),[error,setError]=useState(''),[params,setParams]=useState({strategy:'ma_cross',fast:20,slow:60,initial_cash:1000000,commission_bps:14.25,sell_tax_bps:30,slippage_bps:10,lot_size:1000,allocation:.9,max_volume_fraction:.01,allow_unverified_events:false})
 const set=(key,value)=>setParams(x=>({...x,[key]:value})),number=(key,label,more)=><Field label={label}><input type="number" value={params[key]} onChange={e=>set(key,+e.target.value)} {...more}/></Field>
 async function run(){setError('');try{await props.act(async()=>{const done=await waitJob(await post('/backtests',{instrument_id:props.selected,...params}));pick(await api('/backtests/'+done.backtest_id))},'回測完成')}catch(e){setError(e.message)}}
 const shown=picked||saved?.[0],r=shown?.result,m=r?.metrics
 const rule=x=>x.params.strategy_id?(strategies?.find(s=>s.id===x.params.strategy_id)?.name||'自訂策略')+' v'+x.params.strategy_version:RULES[x.params.strategy]||x.params.strategy
 return <><div className="backtest-layout">
  <Can needs="research:write"><Panel title="回測設定"><form className="form-stack" onSubmit={e=>{e.preventDefault();run()}}>
   <Field label="普通股"><StockSelect {...props} filter={x=>x.kind==='stock'}/></Field>
   <Field label="規則"><select value={params.strategy} onChange={e=>set('strategy',e.target.value)}>{Object.entries(RULES).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></Field>
   {number('initial_cash','初始資金',{min:1000})}
   <div className="form-grid">{number('fast',params.strategy==='breakout'?'進場區間（日）':'短均線（日）',{min:2,max:120})}{number('slow',params.strategy==='breakout'?'出場區間（日）':'長均線（日）',{min:3,max:250})}{number('lot_size','交易單位（股）',{min:1})}{number('commission_bps','手續費（萬分之）',{min:0,step:.01})}{number('sell_tax_bps','賣出稅（萬分之）',{min:0,step:.01})}{number('slippage_bps','滑價（萬分之）',{min:0,step:.01})}</div>
   <Check checked={params.allow_unverified_events} onChange={e=>set('allow_unverified_events',e.target.checked)}>公司事件還沒驗證也先試算</Check>
   <small className="muted">用沒有還原權息的原始價格計算，結果不是含息績效。</small>
   <Button className="yuzu" busy={props.busy} disabled={!props.selected}><Play size={15}/>執行回測</Button><ErrorBox message={error}/></form></Panel></Can>
  <div>{m?<><div className="stats-row"><Stat label="策略報酬" value={<Move value={m.total_return}/>}/><Stat label="同期持有不動" value={<Move value={m.benchmark_return}/>}/><Stat label="最大回撤" value={<Move value={m.max_drawdown}/>}/><Stat label="總交易成本" value={fmt(m.costs)}/></div>
    <Panel title="資金曲線" description={`${stockName(props.instruments,shown.instrument_id)} · ${rule(shown)} · ${dateTime(shown.created_at)}`} action={<div className="row-actions"><span className="ma-key"><i style={{background:'var(--chart-line)'}}/>策略</span><span className="ma-key"><i className="dashed"/>同期持有不動</span></div>}><Chart curve={r.equity} height={innerWidth<=720?230:300}/>{!!r.warnings.length&&<ul className="plain-list panel-note">{r.warnings.map(x=><li key={x}>{x}</li>)}</ul>}</Panel></>
   :<Panel className="backtest-empty">{saved?<Empty title="還沒有回測" text={<Can needs="research:write" otherwise="這裡會顯示回測的資金曲線、成本和每筆交易。">選好股票和規則後執行，會顯示資金曲線、成本和每筆交易。</Can>}/>:<Loading lines={6}/>}</Panel>}</div></div>
  {!!saved?.length&&<div className="wide-left">{r&&<Panel title={`成交明細 · ${m.fills} 筆`}><FirstOf all={r.fills}>{rows=><DataTable rows={rows} empty="這段期間沒有成交" card={x=>({title:<>{x.side==='buy'?'買進':'賣出'} {fmt(x.quantity)} 股<span className="muted"> 成交價 {fmt(x.price,2)}</span></>,sub:`訊號 ${x.signal_date} · 成交 ${x.date} · 手續費 ${fmt(x.commission)}${x.tax?` · 稅 ${fmt(x.tax)}`:''}`,value:x.pnl==null?null:<Move value={x.pnl}>{fmt(Math.abs(x.pnl))}</Move>})} columns={[{label:'訊號日',key:'signal_date'},{label:'成交日',key:'date'},{label:'方向',render:x=><Badge>{x.side==='buy'?'買進':'賣出'}</Badge>},{label:'股數',at:'num',render:x=>fmt(x.quantity)},{label:'成交價',at:'num',render:x=>fmt(x.price,2)},{label:'手續費／稅',at:'num',render:x=>`${fmt(x.commission)} / ${fmt(x.tax)}`},{label:'已實現損益',at:'num',render:x=>x.pnl==null?'—':<Move value={x.pnl}>{fmt(Math.abs(x.pnl))}</Move>}]}/>}</FirstOf></Panel>}
   <Panel title="已儲存的回測"><FirstOf all={saved} few={8}>{rows=><ul className="items">{rows.map(x=><Item key={x.id} chosen={x.id===shown?.id} onClick={()=>pick(x)} title={stockName(props.instruments,x.instrument_id)} sub={rule(x)+' · '+dateTime(x.created_at)} value={<Move value={x.result.metrics.total_return}/>}/>)}</ul>}</FirstOf></Panel></div>}</>
}

// ---------- 模擬帳戶 ----------

export function Paper(props){
 const {data,error}=useLoad('/paper/accounts',props.refresh),[create,setCreate]=useState(false),[name,setName]=useState('我的模擬組合'),[cash,setCash]=useState(1000000),[account,setAccount]=useState(''),blank={instrument_id:'',side:'buy',quantity:1000,reason:''},[order,setOrder]=useState(blank)
 const current=data?.find(x=>x.id===account)||data?.[0],waiting=current?.orders.filter(x=>x.status==='pending').length,which=id=>stockName(props.instruments,id)
 const position=x=>({title:which(x.instrument_id),sub:`${fmt(x.quantity)} 股 · 成本 ${fmt(x.cost)}`,value:fmt(x.market_value),side:<Move value={x.market_value-x.cost}>{fmt(Math.abs(x.market_value-x.cost))}</Move>})
 return <><Heading>{current&&<Button needs="research:write" secondary onClick={()=>setCreate(true)}><Plus size={15}/>建立模擬帳戶</Button>}</Heading><ErrorBox message={error}/>
  {!data?error?null:<Panel><Loading lines={5}/></Panel>:!current?<Panel><Empty title="還沒有模擬帳戶" text="用虛擬的錢練習買賣，和實際的帳完全分開。" action={<Button needs="research:write" className="yuzu" onClick={()=>setCreate(true)}><Plus size={15}/>建立模擬帳戶</Button>}/></Panel>:<>
   <div className="notice strip"><span>委託會在下一個交易日的行情入庫後，用開盤價成交。{waiting>0&&`現在有 ${waiting} 筆在等。`}</span><Button needs="research:write" secondary disabled={props.busy} onClick={()=>props.act(async()=>waitJob(await post('/paper/accounts/'+current.id+'/process')),'待成交的委託已檢查').catch(()=>{})}><RefreshCw size={15}/>處理待成交委託</Button></div>
   {data.length>1&&<div className="toolbar"><select aria-label="模擬帳戶" value={current.id} onChange={e=>setAccount(e.target.value)}>{data.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></div>}
   <div className="stats-row"><Stat label={data.length>1?'總資產':current.name+'總資產'} value={fmt(current.equity)}/><Stat label="可用現金" value={fmt(current.cash)}/><Stat label="累積報酬" value={<Move value={current.equity/current.initial_cash-1}/>}/><Stat label="持倉檔數" value={current.positions.length}/></div>
   <div className="two-columns"><Panel title="模擬持倉">{current.positions.length?<ul className="items">{current.positions.map(x=><Item key={x.id} {...position(x)}/>)}</ul>:<div className="table-empty">目前沒有持倉</div>}</Panel>
    <Can needs="research:write"><Panel title="建立模擬委託"><form className="form-stack" onSubmit={e=>{e.preventDefault();props.act(()=>post('/paper/accounts/'+current.id+'/orders',order),'模擬委託已建立').then(()=>setOrder(blank)).catch(()=>{})}}><Field label="標的"><StockSelect instruments={props.instruments} selected={order.instrument_id} setSelected={v=>setOrder({...order,instrument_id:v})} filter={COMMON} none="選擇普通股"/></Field><div className="form-grid"><Field label="方向"><select value={order.side} onChange={e=>setOrder({...order,side:e.target.value})}><option value="buy">買進</option><option value="sell">賣出</option></select></Field><Field label="股數"><input type="number" min="1000" step="1000" value={order.quantity} onChange={e=>setOrder({...order,quantity:+e.target.value})}/></Field></div><Field label="操作理由"><input value={order.reason} placeholder="記下進出場的依據" onChange={e=>setOrder({...order,reason:e.target.value})}/></Field><Button className="yuzu" type="submit" disabled={!order.instrument_id||props.busy}>加入模擬委託</Button></form></Panel></Can></div>
   <Panel title="委託紀錄">{current.orders.length?<FirstOf all={current.orders}>{rows=><ul className="items">{rows.map(x=><Item key={x.id} title={<>{which(x.instrument_id)} · {x.side==='buy'?'買進':'賣出'} {fmt(x.quantity)} 股</>} sub={[dateTime(x.submitted_at),x.reason].filter(Boolean).join(' · ')} value={<Badge status={x.status}/>} side={x.fill_price!=null&&`成交 ${fmt(x.fill_price,2)} · 費稅 ${fmt(x.fees)}`}/>)}</ul>}</FirstOf>:<div className="table-empty">還沒有委託</div>}</Panel></>}
  {create&&<Modal title="建立模擬帳戶" onClose={()=>setCreate(false)}><form className="form-stack" onSubmit={e=>{e.preventDefault();props.act(async()=>{const made=await post('/paper/accounts',{name,initial_cash:cash});setCreate(false);setAccount(made.id)},'模擬帳戶已建立').catch(()=>{})}}><Field label="帳戶名稱"><input value={name} onChange={e=>setName(e.target.value)} required/></Field><Field label="初始虛擬資金"><input type="number" min="1000" value={cash} onChange={e=>setCash(+e.target.value)}/></Field><Button className="yuzu" type="submit" busy={props.busy}>建立帳戶</Button></form></Modal>}</>
}

// ---------- 條件監控 ----------

export function Monitor(props){
 const {data,error}=useLoad('/monitor',props.refresh),[direction,setDirection]=useState('above'),[price,setPrice]=useState(''),[quote,setQuote]=useState(''),which=id=>stockName(props.instruments,id)
 return <><Notice warn>還沒有接盤中即時行情，規則會先存著，不會自動觸發。</Notice><ErrorBox message={error}/>
  <div className="wide-left"><div><Panel title="監控規則">
    <Can needs="research:write"><form className="toolbar rule-form" onSubmit={e=>{e.preventDefault();props.act(()=>post('/alert-rules',{instrument_id:props.selected,direction,price:+price,cooldown_minutes:30}),'規則已建立').then(()=>setPrice('')).catch(()=>{})}}><StockSelect {...props}/><select aria-label="觸發方向" value={direction} onChange={e=>setDirection(e.target.value)}><option value="above">價格 ≥</option><option value="below">價格 ≤</option></select><input aria-label="觸發價" placeholder="觸發價" type="number" step=".01" min=".01" required value={price} onChange={e=>setPrice(e.target.value)}/><Button className="yuzu" type="submit" disabled={!props.selected||props.busy}><Plus size={14}/>新增規則</Button></form></Can>
    {!data?<Loading/>:data.rules.length?<ul className="items">{data.rules.map(x=><Item key={x.id} title={`${which(x.instrument_id)} 價格 ${x.direction==='above'?'≥':'≤'} ${fmt(x.price,2)}`} sub={`觸發後 ${x.cooldown_minutes} 分鐘內不重複`} side={<Can needs="research:write" otherwise={x.enabled?'啟用中':'已停用'}><Check checked={x.enabled} disabled={props.busy} onChange={e=>props.act(()=>patch('/alert-rules/'+x.id,{enabled:e.target.checked}),'規則已更新').catch(()=>{})}>啟用</Check></Can>}/>)}</ul>:<div className="table-empty">還沒有規則</div>}</Panel>
   <Can needs="research:write"><Panel title="用一個價格測試規則" description="模擬收到這個價格，不會寄 Telegram。"><form className="toolbar" onSubmit={e=>{e.preventDefault();props.act(async()=>waitJob(await post('/monitor/quotes',{instrument_id:props.selected,price:+quote,event_time:new Date().toISOString(),mode:'replay'})),r=>r?.triggered?.length?`觸發了 ${r.triggered.length} 條規則`:'沒有規則被觸發').catch(()=>{})}}><span>{props.selected?which(props.selected):'先在上面選股票'}</span><input aria-label="測試價格" placeholder="測試價格" type="number" min=".01" step=".01" required value={quote} onChange={e=>setQuote(e.target.value)}/><Button secondary type="submit" disabled={!props.selected||props.busy}>測試</Button></form></Panel></Can></div>
   <div><Panel title="已觸發事件">{!data?<Loading/>:data.alerts.length?<FirstOf all={data.alerts}>{rows=><ul className="items">{rows.map(x=><Item key={x.id} title={<>{which(x.instrument_id)}<Badge>重播</Badge></>} sub={dateTime(x.created_at)+' · '+x.payload.label} value={fmt(x.payload.price,2)}/>)}</ul>}</FirstOf>:<div className="table-empty">還沒有觸發過</div>}</Panel><OrderBook iid={props.selected}/></div></div></>
}
