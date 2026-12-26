// 研究報告：what was sent, or would be, to this person: the market, the industries, their own shares and strategies.
import React,{useContext,useEffect,useState} from 'react'
import {ArrowRight,ChevronDown,Download,FileText,Send} from 'lucide-react'
import {News} from './research-pages'
import {short} from './flows-page'
import {dateTime,fetchBlob,fmt,pct,post,waitJob} from './api'
import {Badge,Button,Can,DataTable,Empty,ErrorBox,ExternalLink,Failed,FirstOf,Heading,Item,Loading,Move,Panel,Stat,useLoad} from './components'
import {Route} from './site'
import {useTheme} from './theme'
import {ManualRefresh} from './manual-refresh'

/** The text of a report by its headings (【…】); addresses are left out, the pages below have them as links. */
function sections(content){
 const parts=[{title:'',lines:[]}]
 for(const line of (content||'').split('\n')){const heading=line.match(/^【(.+)】$/);if(heading)parts.push({title:heading[1],lines:[]});else if(!/^https?:\/\//.test(line))parts.at(-1).lines.push(line)}
 for(const x of parts)while(x.lines.length&&!x.lines.at(-1).trim())x.lines.pop()
 return parts.filter(x=>x.lines.some(Boolean))
}
const Prose=({items})=>items.map((s,i)=><section className="report-section" key={i}>{s.title&&<h3>{s.title}</h3>}<div className="report-prose">{s.lines.map((line,n)=><p key={n}>{line||'\u00a0'}</p>)}</div></section>)
/** An estimate in dollars; red and green only say the sign again. */
const Net=({value})=><span className={'nowrap '+(value>0?'rise':value<0?'fall':'')}>{short(value)}</span>
const big=v=>v==null?'—':fmt(v/1e8,1)+' 億'

function Figure({report}){
 const theme=useTheme(),[open,setOpen]=useState(false),[url,setUrl]=useState(''),[error,setError]=useState('')
 useEffect(()=>{if(!open)return;let on=true,made='';setUrl('');setError('')
  fetchBlob('/reports/'+report.id+'/chart.png?theme='+theme+(innerWidth<=720?'&narrow=true':'')).then(blob=>{if(on)setUrl(made=URL.createObjectURL(blob))}).catch(e=>on&&setError(e.message))
  return()=>{on=false;if(made)URL.revokeObjectURL(made)}
 },[report.id,theme,open])
 return <details className="disclosure" onToggle={e=>setOpen(e.currentTarget.open)}><summary>圖表（和 Telegram 收到的相同）</summary><ErrorBox message={error}/>{url?<><img className="report-image" src={url} alt="大盤走勢、產業強弱、成交熱度和法人方向"/><a className="chart-download" href={url} download={report.id+'.png'}><Download size={14}/>下載 PNG</a></>:!error&&<Loading/>}</details>
}
function Industry({x}){
 return <li><details className="more-of"><summary className="item"><span className="item-what"><strong>{x.industry}</strong><small>成交比重 {pct(x.turnover_share)} · 消息 {x.news_count} 則</small></span><span className="item-value"><b><Move value={x.change}/></b><small>法人 <Net value={x.institutional_net_estimate_twd}/></small></span><ChevronDown size={16} className="open-mark"/></summary>
  <dl className="facts"><div><dt>上漲／下跌</dt><dd>{x.advancers} / {x.decliners}，共 {x.stocks} 檔</dd></div><div><dt>成交金額</dt><dd>{big(x.turnover_twd)}</dd></div><div><dt>外資</dt><dd><Net value={x.foreign_net_estimate_twd}/></dd></div><div><dt>投信</dt><dd><Net value={x.trust_net_estimate_twd}/></dd></div><div><dt>自營商</dt><dd><Net value={x.dealer_net_estimate_twd}/></dd></div><div><dt>有法人資料</dt><dd>{x.chip_covered} / {x.stocks} 檔</dd></div><div><dt>有成交金額</dt><dd>{x.turnover_covered} / {x.stocks} 檔</dd></div><div><dt>資料日期</dt><dd>{x.dates.join('、')}</dd></div></dl>
  {!!x.news.length&&<News items={x.news.map(n=>({...n,at:n.published_at}))}/>}</details></li>
}
function Strategy({x}){
 if(x.status!=='available')return <div className="pick"><strong>{x.name} v{x.version}</strong><p className="muted small">這個交易日沒有選股結果。</p></div>
 return <div className="pick"><strong>{x.name} v{x.version}</strong><small className="muted">{x.as_of} · 符合 {x.summary.matched} 檔 · 新增 {x.diff.added?.length||0}、退出 {x.diff.removed?.length||0}</small>
  <ul className="items">{x.rows.map(r=><Item key={r.instrument.id} title={r.instrument.code+' '+r.instrument.name} sub={r.reasons.join('、')} value={fmt(r.score,1)+' 分'}/>)}</ul></div>
}
function KeyGuide({guide,go}){
 if(!guide)return null
 return <details className="disclosure"><summary>免費 API 金鑰 · {guide.entries.filter(x=>!x.configured).length} 項選配還沒設定</summary><div className="padded"><p>{guide.note}</p><p className="muted small">不用金鑰就有的：{guide.no_key_sources.join('、')}</p></div><DataTable rows={guide.entries} columns={[{label:'來源',render:x=><><strong>{x.name.toUpperCase()}</strong><small className="block muted">{x.reference}</small></>},{label:'補強內容',key:'purpose'},{label:'免費限制',key:'limits'},{label:'狀態',render:x=><Badge status={x.configured?'ok':''}>{x.configured?'已設定':x.priority}</Badge>},{label:'申請',render:x=><ExternalLink href={x.url}>官方說明</ExternalLink>}]}/><div className="padded"><Button secondary onClick={()=>go('settings/admin/sources')}>到資料來源設定金鑰</Button></div></details>
}
export function Reports(props){
 const admin=props.me?.role==='admin',{data,error}=useLoad('/reports',props.refresh),{data:guide}=useLoad(admin?'/sources/key-guide':null,props.refresh),{tab}=useContext(Route),[selected,setSelected]=useState(tab)   // `research/reports/<id>`: the report of one run
 const report=data?.reports.find(x=>x.id===selected)||data?.reports[0],seen=report?.evidence||{},market=seen.market_analysis,watch=seen.watchlist_snapshot||[],strategies=seen.strategy_analysis?.strategies||[],tries=seen.route_attempts||[]
 // The text as it was sent. Its first lines say which report it is; after them comes what a model wrote, then what the rules found.
 const parsed=sections(report?.content),about=x=>parsed.filter(s=>s.title&&x.test(s.title)),facts=/^(報告 |模式：|AI 未完成)/,head=parsed[0]?.title===''?parsed[0].lines:[],said=[{title:'',lines:head.filter(x=>x!==report.title&&!facts.test(x)).join('\n').trim().split('\n')},...about(/AI|研判|結論/)].filter(x=>x.lines.some(Boolean)),rest=parsed.filter(x=>x.title&&!/AI|研判|結論|自選|資料來源|資料品質|產業籌碼|策略候選/.test(x.title))
 const wanted=report?.status==='rules_only'&&tries.length>0,why=tries.findLast(x=>x.why)?.why   // a model was asked, and the report went out without it
 const generate=()=>props.act(async()=>{const done=await waitJob(await post('/reports'));setSelected(done.report_id)},'已產生最新的規則預覽，沒有寄到 Telegram').catch(()=>{})
 return <>
  <Heading>{admin&&<ManualRefresh {...props}/>}</Heading><ErrorBox message={data?error:''}/>
  {!data?error?<Failed message={error}/>:<><Panel><Loading lines={2}/></Panel><Panel><Loading lines={6}/></Panel></>:<>
  {(report||admin)&&<Panel className="bar-card">{report&&<Choice report={report} reports={data.reports} pick={setSelected}/>}
   <div className="row-actions">{admin&&<Button busy={props.busy} secondary onClick={generate}><FileText size={15}/>產生規則預覽</Button>}{report&&<Can needs="research:write">{props.system?.telegram_enabled?<Button className="yuzu" disabled={props.busy} onClick={()=>props.act(async()=>waitJob(await post('/reports/'+report.id+'/send')),'Telegram 已處理').catch(()=>{})}><Send size={14}/>發送此報告</Button>:<Button secondary onClick={()=>props.go('settings/telegram')}>設定 Telegram 才能發送</Button>}</Can>}</div></Panel>}
  {!report?<Panel><Empty title="還沒有報告" text={admin?'產生規則預覽就能看整體市場，不用先加自選股或設定模型。':'設定自己的 Telegram 機器人之後，每次排程都會用你的自選股和策略產生一份報告，也會保存在這裡。'} action={!admin&&<Button secondary onClick={()=>props.go('settings/telegram')}>設定我的 Telegram</Button>}/></Panel>:<>
   {wanted&&<div className="notice warn strip"><span>這份報告沒有 AI 摘要，內容是規則整理的結果。{why&&`原因：${why}`}</span>{admin&&<Button secondary onClick={()=>props.go('ai/logs')}>查看執行紀錄 <ArrowRight size={14}/></Button>}</div>}
   <div className="stats-row"><Stat label="全市場普通股" value={market?fmt(market.coverage.priced)+' 檔':'—'}/><Stat label="行情日期" value={market?[...new Set(Object.values(market.sessions))].join('、'):'—'}/><Stat label="同日法人涵蓋" value={market?fmt(market.coverage.institutional)+' 檔':'—'}/><Stat label="我的自選股" value={watch.length+' 檔'}/></div>
   {!!said.length&&<Panel title="研究摘要"><div className="report-body"><Prose items={said}/></div></Panel>}
   <div className="two-columns">
    <Panel title="大盤與產業動向" description="點產業看成交、三大法人和相關消息。">{market?.industries?.length?<><FirstOf all={market.industries} unit="個產業">{rows=><ul className="items">{rows.map(x=><Industry key={x.industry} x={x}/>)}</ul>}</FirstOf><p className="panel-note">漲跌是產業內股票的平均。法人金額是買賣超股數 × 當天收盤價的估算。</p></>:<div className="table-empty">這份報告沒有產業資料</div>}</Panel>
    <Panel title="我的自選股與策略候選">{watch.length?<ul className="items">{watch.map(x=><Item key={x.instrument.id} title={x.instrument.code+' '+x.instrument.name} sub={`${x.industry} · ${x.date||'沒有資料'} · ${x.bars_available} 根日線`} value={fmt(x.close,2)} side={<Move value={x.change}/>}/>)}</ul>:<div className="table-empty">產生報告時還沒有自選股</div>}
     {!!strategies.length&&<div className="picks">{strategies.map(x=><Strategy key={x.strategy_id} x={x}/>)}<div className="row-actions"><Button ghost onClick={()=>props.go('research/screener')}>看選股結果 <ArrowRight size={14}/></Button><Button ghost onClick={()=>props.go('research/scorecard')}>看策略成績單 <ArrowRight size={14}/></Button></div></div>}</Panel></div>
   {!!rest.length&&<Panel title="大盤、美股與消息"><div className="report-body in-two"><Prose items={rest}/></div></Panel>}
   {!!about(/自選/).length&&<details className="disclosure"><summary>自選股的文字分析</summary><div className="report-body"><Prose items={about(/自選/)}/></div></details>}
   {market?.market_institutional_amounts?.length>0&&<Panel title="大盤法人買賣金額" description="照官方原表列出，合計和子項不要重複相加。"><DataTable rows={market.market_institutional_amounts.map((x,i)=>({...x,id:i}))} card={x=>({title:x.investor,sub:(x.market==='TWSE'?'上市':'上櫃')+' · '+x.date,value:<Net value={x.net_twd}/>})} columns={[{label:'市場',render:x=>x.market==='TWSE'?'上市':'上櫃'},{label:'資料日期',key:'date'},{label:'投資人',key:'investor'},{label:'淨買賣金額',at:'num',render:x=><Net value={x.net_twd}/>}]}/></Panel>}
   {seen.charts&&<Figure key={report.id} report={report}/>}</>}
  <Panel title="Telegram 交付紀錄">{data.deliveries.length?<FirstOf all={data.deliveries} few={5}>{rows=><ul className="items">{rows.map(x=><Item key={x.id} title={data.reports.find(r=>r.id===x.report_id)?.title||'較早的報告'} sub={[dateTime(x.created_at),`已確認 ${x.message_ids.length} 則`,x.error].filter(Boolean).join(' · ')} side={<Badge status={x.status}/>}/>)}</ul>}</FirstOf>:<div className="table-empty">還沒有寄過</div>}</Panel>
  {report&&<details className="disclosure"><summary>資料來源與完整性 · {seen.source_snapshot?.length||0} 項</summary><div className="report-body"><p className="small muted">{head.filter(x=>facts.test(x)).join('　')}</p><Prose items={about(/資料來源|資料品質/)}/>{market?.chip_sessions&&<p className="small muted">籌碼日期：{Object.entries(market.chip_sessions).map(([k,v])=>(k==='TWSE'?'上市 ':'上櫃 ')+v).join('、')}</p>}{tries.length>0&&<p className="small muted">模型：{tries.map(x=>(x.location==='local'?'地端':'雲端')+(x.status==='ok'?'成功':'沒有完成')).join(' → ')}</p>}</div>
   <DataTable rows={seen.source_snapshot||[]} card={x=>({title:<ExternalLink href={x.url}>{x.name}</ExternalLink>,sub:'最近成功 '+dateTime(x.last_success_at),side:<Badge status={x.status}/>})} columns={[{label:'來源',key:'name'},{label:'狀態',render:x=><Badge status={x.status}/>},{label:'最近成功',render:x=>dateTime(x.last_success_at)},{label:'原始入口',render:x=><ExternalLink href={x.url}>查看來源</ExternalLink>}]}/>{market?.events?.length>0&&<><h3 className="padded">用到的消息</h3><News items={market.events}/></>}</details>}
  <KeyGuide guide={guide} go={props.go}/></>}
 </>
}
function Choice({report,reports,pick}){return <div className="report-pick"><select aria-label="研究報告" value={report.id} onChange={e=>pick(e.target.value)}>{reports.map(x=><option key={x.id} value={x.id}>{dateTime(x.cutoff).slice(0,-3)} · {x.title}</option>)}</select><Badge status={report.status}/></div>}
