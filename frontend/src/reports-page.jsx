import React,{useEffect,useState} from 'react'
import {FileText,Download,Send,ChevronDown} from 'lucide-react'
import {api,post,waitJob,fmt,pct,dateTime,fetchBlob} from './api'
import {Button,Move,Badge,Empty,ErrorBox,Notice,Panel,Stat,ExternalLink,DataTable,useLoad} from './components'
import {useTheme} from './theme'
import {Heading} from './research-pages'
import {ManualRefresh} from './manual-refresh'

const billion=x=>x==null?'—':fmt(x/1e8,2)+' 億'
const signed=x=>x==null?'—':(x>0?'+':'')+billion(x)
function sections(content){
 const parts=[];let current={title:'報告資訊',lines:[]};parts.push(current)
 for(const line of (content||'').split('\n')){
  const match=line.match(/^【(.+)】$/)
  if(match){current={title:match[1],lines:[]};parts.push(current)}else if(!/^https?:\/\//.test(line))current.lines.push(line)
 }
 return parts
}
function TextSections({items}){return items.filter(x=>x.lines.some(Boolean)).map((s,i)=><section className="report-section" key={i}><h3>{s.title}</h3><div className="report-prose">{s.lines.map((line,n)=><p key={n}>{line||'\u00a0'}</p>)}</div></section>)}
function ReportFigure({report}){
 const theme=useTheme(),[url,setUrl]=useState(''),[error,setError]=useState('')
 useEffect(()=>{let active=true,objectUrl='';setUrl('');setError('');if(!report?.evidence?.charts)return
  fetchBlob('/reports/'+report.id+'/chart.png?theme='+theme+(innerWidth<=720?'&narrow=true':'')).then(blob=>{objectUrl=URL.createObjectURL(blob);if(active)setUrl(objectUrl);else URL.revokeObjectURL(objectUrl)}).catch(e=>active&&setError(e.message))
  return()=>{active=false;if(objectUrl)URL.revokeObjectURL(objectUrl)}
 },[report?.id,theme])
 if(!report.evidence?.charts)return <Notice>這份舊報告尚無圖表快照。產生新版規則預覽，即可顯示整體產業與圖表。</Notice>
 return <details className="disclosure chart-disclosure" open><summary>大盤與產業研究圖表</summary><ErrorBox message={error}/>{url?<><a className="chart-download" href={url} download={report.id+'.png'}><Download size={14}/>下載 PNG</a><img className="report-image" src={url} alt="台股大盤、產業強弱、成交熱度及法人方向圖表"/></>:!error&&<p className="padded muted">圖表產生中…</p>}</details>
}
function KeyGuide({guide,go}){
 if(!guide)return null
 return <details className="disclosure"><summary>免費 API 金鑰待辦 · {guide.entries.filter(x=>!x.configured).length} 項選配未設定</summary><div className="padded"><p>{guide.note}</p><p className="muted small">免金鑰已涵蓋：{guide.no_key_sources.join('、')}</p></div><DataTable rows={guide.entries} columns={[{label:'來源／金鑰參照',render:x=><><strong>{x.name.toUpperCase()}</strong><small className="block muted">{x.reference}</small></>},{label:'補強內容',key:'purpose'},{label:'免費限制',key:'limits'},{label:'狀態',render:x=><Badge>{x.configured?'已設定':x.priority}</Badge>},{label:'申請',render:x=><ExternalLink href={x.url}>官方說明</ExternalLink>}]}/><div className="padded"><Button secondary onClick={()=>go('sources')}>到資料來源管理金鑰</Button></div></details>
}
export function Reports(props){
 const {data,error}=useLoad('/reports',props.refresh),admin=props.me?.role==='admin',{data:guide}=useLoad(admin?'/sources/key-guide':null,props.refresh)
 const [selected,setSelected]=useState(''),[view,setView]=useState('market')
 const report=data?.reports.find(x=>x.id===selected)||data?.reports[0],market=report?.evidence?.market_analysis,watch=report?.evidence?.watchlist_snapshot||[]
 const parsed=sections(report?.content),sourceSections=parsed.filter(x=>/資料來源|資料品質/.test(x.title)),narrative=parsed.filter(x=>!(/自選|資料來源|資料品質|產業籌碼/.test(x.title)))
 async function generate(){await props.act(async()=>{const job=await post('/reports');const result=await waitJob(job);setSelected(result.report_id)},'新版規則報告已產生；未發送 Telegram')}
 return <>
  <Heading title="市場與產業研究" subtitle="整體市場與我的自選股分開觀察，結合籌碼、消息及交易熱度。">{admin&&<><ManualRefresh {...props}/><Button busy={props.busy} secondary onClick={()=>generate().catch(()=>{})}><FileText size={15}/>產生規則預覽</Button></>}</Heading>
  <ErrorBox message={error}/>
  <Panel><div className="report-toolbar"><label className="field"><span>研究報告</span><select value={report?.id||''} onChange={e=>setSelected(e.target.value)}>{data?.reports.map(x=><option key={x.id} value={x.id}>{dateTime(x.cutoff)} · {x.title}</option>)}</select></label>{report&&<><Badge status={report.status}/><Button needs="research:write" secondary disabled={!props.system?.telegram_enabled||props.busy} onClick={()=>props.act(async()=>waitJob(await post('/reports/'+report.id+'/send')),'Telegram 已處理').catch(()=>{})}><Send size={14}/>發送此報告</Button></>}</div></Panel>
  {report?<>
   <div className="stats-row"><Stat label="全市場樣本" value={market?fmt(market.coverage.priced):'舊版報告'} detail={market?'普通股；不含ETF、權證、示範商品':'可產生新版規則預覽'}/><Stat label="行情日期" value={market?Object.values(market.sessions).join(' / '):'見報告'} detail="依上市／上櫃實際完成交易日"/><Stat label="同日法人涵蓋" value={market?fmt(market.coverage.institutional)+' 檔':'—'} detail="日期不符不計算金額估算"/><Stat label="我的自選股" value={watch.length} detail="無自選仍提供整體產業分析"/></div>
   <ReportFigure report={report}/>
   <div className="view-tabs"><button className={view==='market'?'active':''} onClick={()=>setView('market')}>整體市場與產業</button><button className={view==='watch'?'active':''} onClick={()=>setView('watch')}>我的自選股 · {watch.length}</button></div>
   {view==='market'?<>
    {market?.market_institutional_amounts?.length>0&&<Panel title="大盤法人籌碼｜官方買賣金額" description="各分類依官方原表呈現；合計與子項不要重複相加。"><DataTable rows={market.market_institutional_amounts} columns={[{label:'市場',key:'market'},{label:'資料日期',key:'date'},{label:'投資人分類',key:'investor'},{label:'淨買賣金額',render:x=><span className={x.net_twd>0?'up':x.net_twd<0?'down':''}>{signed(x.net_twd)}</span>}]}/></Panel>}
    <Panel title="產業動向" description="產業等權漲跌／成交比重／三大法人。金額單位：新台幣億元。"><DataTable rows={market?.industries||[]} empty="這份報告尚無全市場產業快照，請產生新版規則預覽。" columns={[{label:'產業',render:x=><><strong>{x.industry}</strong><small className="block muted">{x.stocks} 檔 · {x.dates.join(' / ')}</small></>},{label:'等權漲跌／廣度',render:x=><><Move value={x.change}/><small className="block muted">漲 {x.advancers} / 跌 {x.decliners}</small></>},{label:'成交熱度',render:x=><>{billion(x.turnover_twd)}<small className="block muted">占 {pct(x.turnover_share)} · {x.turnover_covered}/{x.stocks} 檔</small></>},{label:'法人淨額估算',render:x=><><span className={x.institutional_net_estimate_twd>0?'up':x.institutional_net_estimate_twd<0?'down':''}>{signed(x.institutional_net_estimate_twd)}</span><small className="block muted">外資 {signed(x.foreign_net_estimate_twd)}<br/>投信 {signed(x.trust_net_estimate_twd)}<br/>自營 {signed(x.dealer_net_estimate_twd)} · {x.chip_covered}/{x.stocks} 檔</small></>},{label:'消息面',render:x=><details className="inline-disclosure"><summary>{x.news_count} 則相關消息</summary>{x.news.map(n=><p key={n.id}><ExternalLink href={n.url}>{n.title}</ExternalLink></p>)}</details>}]}/><div className="padded small muted">成交額代表交易熱度，不等於資金淨流入。法人估算＝官方淨買賣股數 × 同日收盤價；非實際買賣金額。產業漲跌為樣本等權平均，非官方產業指數。</div></Panel>
    <Panel title="研究摘要與全球消息"><div className="report-body"><TextSections items={narrative}/></div></Panel>
   </>:<Panel title="我的自選股研究" description="此清單是產生報告當時的自選快照。">{watch.length?<><DataTable rows={watch} columns={[{label:'標的',render:x=><strong>{x.instrument.code} {x.instrument.name}</strong>},{label:'產業',key:'industry'},{label:'資料日',key:'date'},{label:'收盤',render:x=>fmt(x.close,2)},{label:'漲跌',render:x=><Move value={x.change}/>},{label:'歷史根數',key:'bars_available'}]}/><div className="report-body"><TextSections items={parsed.filter(x=>/自選/.test(x.title))}/></div></>:<Empty title="尚未加入自選股" text="整體市場與產業仍照常分析。加入個股後會補抓三年歷史，並納入下一份報告。" action={<Button secondary onClick={()=>props.go('research')}>選擇研究個股</Button>}/>}</Panel>}
   {report.evidence.strategy_analysis&&<Panel title="版本策略選股摘要" description="報告當時的不可變候選與名單變動；規則分數不是勝率。"><DataTable rows={report.evidence.strategy_analysis.strategies} columns={[{label:'策略／版本',render:x=>x.name+' · v'+x.version},{label:'資料日',key:'as_of'},{label:'符合／新增／退出',render:x=>x.status==='available'?x.summary.matched+' / '+(x.diff.added?.length||0)+' / '+(x.diff.removed?.length||0):'尚無有效快照'},{label:'候選',render:x=>x.rows.map(r=>r.instrument.code+' '+r.instrument.name+' ('+r.score+')').join('、')}]}/><div className="padded"><Button secondary onClick={()=>props.go('screener')}>查看選股與研究卡</Button><Button ghost onClick={()=>props.go('scorecard')}>查看訊號成績單</Button></div></Panel>}
   <details className="disclosure"><summary>資料來源與完整性 · {report.evidence.source_snapshot?.length||'來源'} 項</summary><div className="report-body"><TextSections items={sourceSections}/>{market?.chip_sessions&&<p className="small muted">籌碼日期：{Object.entries(market.chip_sessions).map(([k,v])=>k+' '+v).join(' / ')}</p>}</div><DataTable rows={report.evidence.source_snapshot||[]} columns={[{label:'來源',key:'name'},{label:'狀態',render:x=><Badge status={x.status}/>},{label:'最近成功',render:x=>dateTime(x.last_success_at)},{label:'原始入口',render:x=><ExternalLink href={x.url}>查看來源</ExternalLink>}]}/>{market?.events?.length>0&&<DataTable rows={market.events} columns={[{label:'消息來源',key:'source'},{label:'消息',render:x=><ExternalLink href={x.url}>{x.title}</ExternalLink>},{label:'發布時間',render:x=>dateTime(x.published_at)}]}/>}{report.evidence.route_attempts?.length>0&&<div className="padded small">模型路由：{report.evidence.route_attempts.map(x=>(x.location==='local'?'地端':'雲端')+' '+(x.status==='ok'?'成功':x.reason||'失敗')).join(' → ')}</div>}</details>
  </>:<Panel><Empty title="尚無報告" text={admin?'產生規則預覽即可查看整體市場分析；不需要先加入自選股或開啟 LLM。':'設定並啟用自己的 Telegram bot 後，每次排程都會用你的自選股與策略產生一份報告，也會保存在這裡。'} action={!admin&&<Button secondary onClick={()=>props.go('telegram')}>設定我的 Telegram</Button>}/></Panel>}
  <KeyGuide guide={guide} go={props.go}/>
  <details className="disclosure"><summary>我的 Telegram 交付紀錄</summary><DataTable rows={data?.deliveries||[]} columns={[{label:'建立時間',render:x=>dateTime(x.created_at)},{label:'報告',render:x=>x.report_id.slice(0,8)},{label:'狀態',render:x=><Badge status={x.status}/>},{label:'已確認圖文訊息',render:x=>x.message_ids.length},{label:'說明',key:'error'}]}/></details>
 </>
}
