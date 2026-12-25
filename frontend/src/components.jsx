import React,{createContext,useContext,useEffect,useRef,useState} from 'react'
import {createChart,CandlestickSeries,HistogramSeries,LineSeries} from 'lightweight-charts'
import {X,LoaderCircle,ArrowUpRight,Inbox} from 'lucide-react'
import {api,fmt,pct,safeUrl} from './api'
import {chartLook,tint,useTheme} from './theme'

// A null path loads nothing: used for data the signed-in role may not read.
export function useLoad(path,refresh=0){
  const [data,setData]=useState(null),[error,setError]=useState(''),[loading,setLoading]=useState(true)
  useEffect(()=>{if(!path){setData(null);setError('');setLoading(false);return}let active=true;setLoading(true);api(path).then(x=>{if(active){setData(x);setError('')}}).catch(x=>active&&setError(x.message)).finally(()=>active&&setLoading(false));return()=>{active=false}},[path,refresh])
  return {data,error,loading,setData}
}
// What the signed-in person may do. The API decides; hiding what would be refused is only a courtesy.
export const Rights=createContext(()=>true)
// The ledger being looked at: {id, personal, name, role, members}.
export const Space=createContext({personal:true,members:[]})
export function Can({needs,children,otherwise=null}){return useContext(Rights)(needs)?children:otherwise}
export function Button({needs,...props}){const can=useContext(Rights);return !needs||can(needs)?<PlainButton {...props}/>:null}
function PlainButton({children,secondary=false,ghost=false,busy=false,className='',...props}){return <button {...props} disabled={props.disabled||busy} className={`button ${secondary?'secondary':''} ${ghost?'ghost':''} ${className}`}>{busy&&<LoaderCircle size={15} className="spin"/>}{children}</button>}
export function Field({label,children,hint}){return <label className="field"><span>{label}</span>{children}{hint&&<small>{hint}</small>}</label>}
export function Check({children,...props}){return <label className="check"><input type="checkbox" {...props}/><span>{children}</span></label>}
export function Badge({status,children}){return <span className={'badge '+(['ok','succeeded','sent','filled'].includes(status)?'good':['failed','error','rejected','failed_or_unknown','truncated','invalid_output','invalid_evidence','invalid_claims','timeout','http_error','connection_error'].includes(status)?'bad':'')}>{children||({failed_or_unknown:'失敗／未確認',truncated:'輸出達上限',invalid_output:'格式驗證失敗',invalid_claims:'數值敘述未通過',invalid_evidence:'證據驗證失敗',timeout:'模型逾時',http_error:'服務錯誤',connection_error:'連線失敗',never:'尚未執行',ok:'正常',error:'異常',changed:'設定已更新',pending:'待執行',running:'執行中',succeeded:'完成',failed:'失敗',expired:'已過期',cancelled:'已取消',rules_only:'規則報告',ai_reviewed:'含 AI 摘要',sent:'已交付',unknown:'待核對',sending:'交付中',filled:'已成交',rejected:'已拒絕'}[status]||status)}</span>}
export function Empty({title='尚無資料',text,action}){return <div className="empty"><Inbox size={26}/><strong>{title}</strong>{text&&<p>{text}</p>}{action}</div>}
export function ErrorBox({message}){return message?<div role="alert" className="notice error">{message}</div>:null}
export function Notice({children}){return <div className="notice">{children}</div>}
export function Panel({title,description,action,children,className=''}){return <section className={'panel '+className}>{(title||action)&&<header className="panel-head"><div><h2>{title}</h2>{description&&<p>{description}</p>}</div>{action}</header>}{children}</section>}
// Red is up and green is down; the arrow says the same without colour.
export function Move({value,children,none='—'}){return value==null?<span className="muted">{none}</span>:<span className={'nowrap '+(value>0?'rise':value<0?'fall':'')}>{value>0?'▲ ':value<0?'▼ ':''}{children??pct(Math.abs(value))}</span>}
export function Stat({label,value,detail,hero=false}){return <div className={'stat'+(hero?' hero':'')}><span>{label}</span><strong>{value}</strong>{detail&&<small>{detail}</small>}</div>}
export function ExternalLink({href,children}){return <a href={safeUrl(href)} target="_blank" rel="noopener noreferrer">{children}<ArrowUpRight size={12}/></a>}
export function Modal({title,onClose,children}){
 const ref=useRef(null)
 useEffect(()=>{ref.current.showModal();return()=>ref.current?.close()},[])
 return <dialog ref={ref} onCancel={onClose} className="modal"><header><h2>{title}</h2><button className="icon-button" aria-label="關閉" onClick={onClose}><X size={20}/></button></header>{children}</dialog>
}
// On a phone every row becomes a small card instead of a table that scrolls sideways; cards names a layout of its own.
export function DataTable({columns,rows,empty='尚無紀錄',cards=''}){return <div className="table-wrap"><table className={'cards '+cards}><thead><tr>{columns.map((c,i)=><th key={i}>{c.label}</th>)}</tr></thead><tbody>{rows.length?rows.map((row,i)=><tr key={row.id||i}>{columns.map((c,j)=><td key={j} data-label={c.label||undefined}><div>{c.render?c.render(row):row[c.key]}</div></td>)}</tr>):<tr><td colSpan={columns.length}><div className="table-empty">{empty}</div></td></tr>}</tbody></table></div>}
// The averages keep their colour everywhere; the names are in styles.css.
export const AVERAGES={ma20:'var(--line-1)',ma60:'var(--line-2)',ma120:'var(--line-3)',ma240:'var(--line-4)'}
export function Chart({bars=[],indicators,curve,height=350,averages,hideVolume=false}){
 const ref=useRef(null),theme=useTheme()
 useEffect(()=>{
   if(!ref.current||!(curve?.length||bars.length))return
   const chart=createChart(ref.current,{height,...chartLook()})
   if(curve){
     const line=chart.addSeries(LineSeries,{color:tint('--chart-line'),lineWidth:2,title:'策略資產'})
     line.setData(curve.map(x=>({time:x.date,value:Number(x.equity)})))
     const benchmark=chart.addSeries(LineSeries,{color:tint('--chart-second'),lineWidth:1,lineStyle:2,title:'價格基準'})
     benchmark.setData(curve.map(x=>({time:x.date,value:Number(x.benchmark)})))
   }else{
     const candles=chart.addSeries(CandlestickSeries,{upColor:tint('--rise'),downColor:tint('--fall'),borderVisible:false,wickUpColor:tint('--rise'),wickDownColor:tint('--fall')})
     candles.setData(bars.map(x=>({time:x.date,open:Number(x.open),high:Number(x.high),low:Number(x.low),close:Number(x.close)})))
     candles.priceScale().applyOptions({scaleMargins:{top:.1,bottom:.25}})
     if(!hideVolume){const volume=chart.addSeries(HistogramSeries,{priceFormat:{type:'volume'},priceScaleId:'volume'})
     const up=tint('--volume-rise'),down=tint('--volume-fall');volume.setData(bars.map(x=>({time:x.date,value:Number(x.volume),color:Number(x.close)>=Number(x.open)?up:down})))
     volume.priceScale().applyOptions({scaleMargins:{top:.8,bottom:0}})}
     for(const [key,name] of Object.entries(AVERAGES)){
       if(!indicators?.[key]||!(averages||['ma20','ma60']).includes(key))continue
       const series=chart.addSeries(LineSeries,{color:tint(name.slice(4,-1)),lineWidth:2,priceLineVisible:false,lastValueVisible:false})
       series.setData(bars.flatMap((b,i)=>indicators[key][i]==null?[]:[{time:b.date,value:indicators[key][i]}]))
     }
   }
   chart.timeScale().fitContent()
   const observer=new ResizeObserver(entries=>chart.applyOptions({width:entries[0].contentRect.width}))
   observer.observe(ref.current)
   return()=>{observer.disconnect();chart.remove()}
 },[bars,indicators,curve,height,averages,hideVolume,theme])
 if(!(bars.length||curve?.length))return <Empty title="還沒有可繪製的資料" text="同步官方日線，或載入清楚標示的示範資料。"/>
 return <div className="chart" ref={ref} role="img" aria-label={curve?'策略與價格基準資金曲線':'日 K 線、成交量與均線，紅漲綠跌'}/>
}
