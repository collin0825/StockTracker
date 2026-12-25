// 台股研究：the market and one's own shares at a glance, and everything about one stock.
import React,{useEffect,useState} from 'react'
import {ArrowRight,Download,Plus,Search,Star} from 'lucide-react'
import {ManualRefresh} from './manual-refresh'
import {StockFlows,day,short} from './flows-page'
import {api,dateTime,fmt,patch,post} from './api'
import {AVERAGES,Badge,Button,Can,Chart,DataTable,Empty,ErrorBox,ExternalLink,Failed,Heading,Item,Loading,Move,Notice,Panel,Tile,useLoad} from './components'

export function StockSelect({instruments,selected,setSelected,filter,none='選擇研究標的'}){
 const [query,setQuery]=useState(''),eligible=instruments.filter(filter||(()=>true)),current=eligible.find(x=>x.id===selected)
 let options=eligible.filter(x=>(x.code+x.name+x.market).toLowerCase().includes(query.trim().toLowerCase())).slice(0,60)
 if(current&&!options.includes(current))options=[current,...options]
 return <div className="stock-selector">{eligible.length>30&&<span className="search"><Search size={15}/><input aria-label="搜尋股票" placeholder="股號或名稱" value={query} onChange={e=>setQuery(e.target.value)}/></span>}<select aria-label="選擇股票" value={selected} onChange={e=>setSelected(e.target.value)}><option value="">{none}</option>{options.map(x=><option key={x.id} value={x.id}>{x.code} {x.name} · {x.market==='TWSE'?'上市':x.market==='TPEX'?'上櫃':x.market}</option>)}</select></div>
}
const phone=()=>innerWidth<=720
/** News with their source and time. */
export function News({items}){return <ul className="items news">{items.map(x=><Item key={x.id} title={<ExternalLink href={x.url}>{x.title}</ExternalLink>} sub={x.source+' · '+dateTime(x.at||x.published_at||x.first_seen_at)}/>)}</ul>}

// ---------- 研究總覽 ----------

/** Which industries institutions buy or sell faster than usual. */
function FlowGlance({flows}){
 const {sessions:s,quadrants}=flows;if(!s.ready)return <p className="muted small">還差 {s.missing} 個交易日的籌碼資料，補齊後會列出加速買進和賣出的產業。</p>
 return [['buying_more','rise','▲'],['selling_more','fall','▼']].map(([key,tone,mark])=>{const found=flows.groups.filter(g=>g.quadrant===key).sort((a,b)=>Math.abs(b.sum5)-Math.abs(a.sum5)).slice(0,3)
  return <div key={key} className={'tone '+tone}><b>{mark} {quadrants[key]}</b><span>{found.length?found.map((g,i)=><React.Fragment key={g.id}>{i>0&&'、'}<span className="nowrap">{g.name} {short(g.sum5)}</span></React.Fragment>):'目前沒有'}</span></div>})
}
function dataState(d,llm){
 const h=d.history_progress||{},open=(h.pending||0)+(h.running||0)
 return `${fmt(d.instruments)} 檔標的、${fmt(d.bars)} 筆日線，自選股保留三年，其他十八個月。`+(open||h.succeeded?`歷史補抓完成 ${fmt(h.succeeded||0)} 項${open?`，待執行 ${fmt(h.pending||0)} 項，執行中 ${fmt(h.running||0)} 項；免費來源有額度，會自動延後`:''}。`:'')+(llm?'報告會請模型研判。':'報告目前只用來源和規則。')
}
export function Overview(props){
 const {data,error}=useLoad('/dashboard',props.refresh),{data:flows}=useLoad('/market/flows?who=total',props.refresh),admin=props.me?.role==='admin'
 const index=data?.market_index,bars=index?.bars||[],last=bars.at(-1),before=bars.at(-2),list=data?.watchlist||[],cards=data?.watchcards||[]
 const study=id=>{props.setSelected(id);props.go('research/stock')}
 const move=(i,by)=>{const ids=list.map(x=>x.id);[ids[i],ids[i+by]]=[ids[i+by],ids[i]];props.act(()=>api('/watchlist/order',{method:'PUT',body:JSON.stringify({ids})}),'自選順序已保存').catch(()=>{})}
 return <>
  <Heading>{admin&&<ManualRefresh {...props}/>}</Heading>
  {!data?error?<Failed message={error}/>:<><Panel><Loading lines={6}/></Panel><Panel><Loading/></Panel></>:<>
  <Panel title={<>加權指數{last&&<Badge>收盤 · {last.date}</Badge>}</>} action={<div className="row-actions"><span className="ma-key"><i style={{background:AVERAGES.ma20}}/>MA20</span><span className="ma-key"><i style={{background:AVERAGES.ma60}}/>MA60</span>{admin&&<Button ghost onClick={()=>props.go('settings/admin/sources')}>管理大盤來源</Button>}</div>}>
   {last?<><div className="quote"><strong>{fmt(last.close,2)}</strong>{before&&<><Move pill value={last.close/before.close-1}/><span className="muted">{last.close>before.close?'+':last.close<before.close?'−':''}{fmt(Math.abs(last.close-before.close),2)} 點</span></>}</div>
    <Chart bars={bars} indicators={index.indicators} height={phone()?230:300} hideVolume/></>:<Empty title="還沒有大盤資料" text="收到證交所的收盤資料後會顯示。"/>}
  </Panel>
  <div className="section-head"><h2>前四檔自選股</h2>{!!list.length&&<span className="muted small">共追蹤 {list.length} 檔</span>}</div>
  {cards.length?<div className="watchcards">{cards.map((c,i)=>{const at=c.bars.at(-1);return <Panel key={c.instrument.id} title={<button type="button" className="stock-link" onClick={()=>study(c.instrument.id)}><strong>{i+1}. {c.instrument.code} {c.instrument.name}</strong></button>} description={`${c.industry} · ${at?.date||'歷史補抓中'}`} action={<div className="watch-price"><strong>{at?fmt(at.close,2):'—'}</strong><Move value={c.change}/></div>}><Chart bars={c.bars} indicators={c.indicators} height={170}/></Panel>})}
    {cards.length<4&&<Can needs="research:write"><button type="button" className="add-card" onClick={()=>props.go('research/stock')}><Plus size={18}/>加入自選股</button></Can>}</div>
   :<Panel><Empty title="還沒有自選股" text={<Can needs="research:write" otherwise="有自選股時，走勢會顯示在這裡。">加入之後，走勢會顯示在這裡，系統也會補抓三年的歷史。</Can>} action={<Can needs="research:write"><Button className="yuzu" onClick={()=>props.go('research/stock')}>選擇個股</Button></Can>}/></Panel>}
  <div className="two-columns">
   <Panel title="自選股顯示順序" description="前四檔會顯示走勢圖。">{list.length?<ul className="items">{list.map((x,i)=><Item key={x.id} title={<button type="button" className="stock-link" onClick={()=>study(x.id)}><strong>{x.code}</strong>{x.name}</button>} sub={x.industry} side={<Can needs="research:write"><span className="row-actions"><Button secondary className="small" aria-label={`上移 ${x.name}`} disabled={i===0||props.busy} onClick={()=>move(i,-1)}>上移</Button><Button secondary className="small" aria-label={`下移 ${x.name}`} disabled={i===list.length-1||props.busy} onClick={()=>move(i,1)}>下移</Button></span></Can>}/>)}</ul>:<div className="table-empty">還沒有自選股</div>}</Panel>
   <Panel title="籌碼與事件" description={flows?.sessions?.last&&`三大法人近 5 日，資料到 ${day(flows.sessions.last)}`} action={<Button ghost onClick={()=>props.go('research/flows')}>籌碼流向 <ArrowRight size={14}/></Button>}>
    <div className="glance">{flows?<FlowGlance flows={flows}/>:<Loading lines={2}/>}</div>
    {data.events?.length?<News items={data.events.slice(0,5)}/>:<div className="table-empty">還沒有收到消息</div>}
    <p className="panel-note">{dataState(data,props.system?.llm_enabled)}</p></Panel>
  </div></>}
 </>
}

// ---------- 個股研究 ----------

/** The five best bids and offers, when a live source is connected; prices are never made up. */
export function OrderBook({iid}){
 const [quote,setQuote]=useState(null),[status,setStatus]=useState('')
 useEffect(()=>{setQuote(null);setStatus('');if(!iid)return;let stopped=false,ws,timer
  function connect(){ws=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}/api/v1/ws/market`);ws.onopen=()=>ws.send(JSON.stringify({instrument_id:iid}));ws.onmessage=e=>{try{const x=JSON.parse(e.data);setQuote(x.quote);setStatus(x.status||'')}catch{}};ws.onclose=()=>{if(!stopped)timer=setTimeout(connect,10000)};ws.onerror=()=>ws.close()}
  connect();return()=>{stopped=true;clearTimeout(timer);ws?.close()}
 },[iid])
 const bids=quote?.bids||[],asks=quote?.asks||[]
 return <Panel title="即時五檔" action={<Badge>{quote?.mode==='live'?'即時':quote?.mode==='replay'?'重播':'待接入'}</Badge>} className="orderbook">
  {quote?<><div className="book-price"><span>最新成交</span><strong>{quote.last_price?fmt(quote.last_price,2):'—'}</strong>{status&&<small>{status}</small>}</div><div className="book-headers"><span>買量</span><span>委買價</span><span>委賣價</span><span>賣量</span></div>{Array.from({length:5},(_,i)=><div className="book-row" key={i}><span>{bids[i]?fmt(bids[i].volume):'—'}</span><b>{bids[i]?fmt(bids[i].price,2):'—'}</b><b>{asks[i]?fmt(asks[i].price,2):'—'}</b><span>{asks[i]?fmt(asks[i].volume):'—'}</span></div>)}<div className="book-footer">{quote.event_time&&dateTime(quote.event_time)}　量的單位：{quote.volume_unit||'由來源指定'}</div></>
   :<p className="panel-note">還沒有接盤中報價，所以不顯示五檔。</p>}
  <div className="book-links"><ExternalLink href="https://mis.twse.com.tw/stock/index">證交所市況</ExternalLink>{iid&&<ExternalLink href={'https://tw.stock.yahoo.com/quote/'+iid.split(':')[1]+(iid.startsWith('TPEX')?'.TWO':'.TW')}>Yahoo 台股</ExternalLink>}</div></Panel>
}
const UNIT={day:'日',week:'週',month:'月',year:'年'},BAR={day:'最近交易日',week:'本週',month:'本月',year:'今年'}
export function Research(props){
 const [timeframe,setTimeframe]=useState('day'),[averages,setAverages]=useState(['ma20','ma60','ma120','ma240']),[note,setNote]=useState(''),[looked,look]=useState(0)
 const {data:loaded,error}=useLoad(props.selected?'/instruments/'+props.selected+'/research?timeframe='+timeframe:null,props.refresh+looked),{data:notes}=useLoad(props.selected?'/notes?iid='+encodeURIComponent(props.selected):null,props.refresh)
 const about=loaded?.instrument.id===props.selected?loaded:null,data=about?.coverage.timeframe===timeframe?about:null
 const inst=about?.instrument||props.instruments.find(x=>x.id===props.selected),last=data?.bars.at(-1),coverage=about?.coverage,said=label=>about?.evidence.find(x=>x.label===label)?.value,unit=UNIT[timeframe]
 const mayFill=inst&&['TWSE','TPEX'].includes(inst.market)&&['stock','etf'].includes(inst.kind),filling=about?.filling||0,facts=(about?.facts||[]).filter(x=>x.dataset!=='history_month_coverage')
 useEffect(()=>{if(!filling)return;const timer=setInterval(()=>look(n=>n+1),8000);return()=>clearInterval(timer)},[filling>0])
 const fill=()=>props.act(()=>post('/instruments/'+props.selected+'/history',{}),'已經在背景開始補抓，完成的部分會自動顯示').catch(()=>{})
 return <>
  <Panel className="stock-bar"><StockSelect {...props}/>{inst&&<><div className="quote">{said('最近收盤')!=null&&<strong>{fmt(said('最近收盤'),2)}</strong>}<Move pill value={said('單日變動')} none=""/></div>
   <div className="row-actions"><Button needs="research:write" secondary={!inst.watched} className={inst.watched?'yuzu':''} aria-pressed={!!inst.watched} disabled={props.busy} onClick={()=>props.act(()=>patch('/instruments/'+inst.id+'/watch',{watched:!inst.watched}),'自選清單已更新').catch(()=>{})}><Star size={15} fill={inst.watched?'currentColor':'none'}/>{inst.watched?'已追蹤':'加入自選'}</Button>
    {mayFill&&!!coverage?.daily_bars&&<Button needs="research:write" secondary disabled={props.busy||filling>0} onClick={fill}><Download size={15}/>補抓{inst.watched?'三年':' 18 個月'}歷史</Button>}</div></>}</Panel>
  <ErrorBox message={error}/>
  {filling>0&&<Notice>背景正在補抓歷史日線，還有 {filling} 個月。免費來源有額度，用完時會自動延後。</Notice>}
  {about?.demo&&<Notice warn>這是合成的示範資料，價格和事件都不是真的。</Notice>}
  {!props.selected?<Panel><Empty title="選一檔股票" text="用上面的搜尋或選單。"/></Panel>:<><div className="market-layout"><Panel className="price-chart">
    <div className="chart-tools"><div className="tabs" role="group" aria-label="K 線週期">{Object.entries(UNIT).map(([key,label])=><button key={key} type="button" aria-pressed={timeframe===key} onClick={()=>setTimeframe(key)}>{label} K</button>)}</div>
     <div className="average-controls">{[[20,'月線'],[60,'季線'],[120,'半年線'],[240,'年線']].map(([n,name])=>{const key='ma'+n,value=data?.indicators[key]?.at(-1);return <label key={n} title={`${timeframe==='day'?name+'：':''}${n} 根${unit} K 收盤價的平均`}><input type="checkbox" checked={averages.includes(key)} onChange={()=>setAverages(xs=>xs.includes(key)?xs.filter(x=>x!==key):[...xs,key])}/><i style={{background:AVERAGES[key]}}/>MA{n}<b>{value!=null?fmt(value,2):data?'資料不足':'—'}</b></label>})}</div></div>
    {!data?error?null:<Loading lines={7}/>:data.bars.length?<Chart bars={data.bars} indicators={data.indicators} averages={averages} height={phone()?300:390}/>
     :<Empty title="這檔還沒有歷史日線" text={filling?'正在背景補抓，抓到的部分會自動顯示。':<Can needs="research:write" otherwise="有資料之後會自動顯示。">加入自選之後會自動補抓三年。</Can>} action={mayFill&&!filling&&<Button needs="research:write" disabled={props.busy} onClick={fill}><Download size={15}/>現在補抓</Button>}/>}
    {!!data?.bars.length&&<p className="panel-note">{coverage.first_date} 到 {coverage.last_date}，{fmt(coverage.daily_bars)} 根日線{timeframe!=='day'&&`，合成 ${fmt(coverage.display_bars)} 根${unit} K，最後一根可能還沒走完`}。價格沒有還原權息，除權息和分割時會跳空。{timeframe==='day'&&coverage.daily_bars<240&&`年線 MA240 要 240 根日線，目前 ${coverage.daily_bars} 根。`}</p>}
   </Panel>
   <div className="stacked"><Panel title={BAR[timeframe]} description={last?.date}><div className="tiles"><Tile label="收盤">{last?fmt(last.close,2):'—'}</Tile><Tile label="開盤">{last?fmt(last.open,2):'—'}</Tile><Tile label="最高">{last?fmt(last.high,2):'—'}</Tile><Tile label="最低">{last?fmt(last.low,2):'—'}</Tile><Tile label={mayFill?'成交量（張）':'成交量（股）'}>{last?fmt(last.volume/(mayFill?1000:1)):'—'}</Tile></div></Panel><OrderBook iid={props.selected}/></div></div>
  <StockFlows iid={props.selected} refresh={props.refresh}/>
  <div className="two-columns"><Panel title="消息與公告">{!about?<Loading/>:about.events.length?<News items={about.events}/>:<div className="table-empty">目前沒有提到這檔股票的消息</div>}</Panel>
   <Panel title="研究筆記"><Can needs="research:write"><form className="padded" onSubmit={e=>{e.preventDefault();props.act(async()=>{await post('/notes',{instrument_id:props.selected,content:note});setNote('')},'研究筆記已保存').catch(()=>{})}}><textarea required rows={3} aria-label="新的筆記" value={note} onChange={e=>setNote(e.target.value)} placeholder="為什麼看好或看壞？什麼情況代表想法錯了？"/><Button type="submit" secondary disabled={props.busy}>新增筆記</Button></form></Can>
    {notes?.length?<div className="notes">{notes.map(x=><article key={x.id}><small>{dateTime(x.created_at)}</small><p>{x.content}</p></article>)}</div>:<Can needs="research:write" otherwise={<div className="table-empty">還沒有筆記</div>}/>}</Panel></div>
  <details className="disclosure"><summary>資料來源與原始證據</summary><DataTable rows={about?.evidence||[]} columns={[{label:'項目',key:'label'},{label:'數值',render:x=>x.label==='單日變動'?<Move value={x.value}/>:fmt(x.value,2)},{label:'資料日期',key:'date'},{label:'來源',key:'source'}]}/>{facts.slice(0,5).map(x=><details className="fact" key={x.id}><summary>{x.dataset} · {x.source}</summary><pre>{JSON.stringify(x.payload,null,2)}</pre></details>)}</details></>}
 </>
}
