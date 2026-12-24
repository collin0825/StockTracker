import React,{createContext,useContext,useEffect,useRef,useState} from 'react'
import {createChart,CandlestickSeries,HistogramSeries,LineSeries} from 'lightweight-charts'
import {X,LoaderCircle,ArrowUpRight,Inbox} from 'lucide-react'
import {api,fmt,safeUrl} from './api'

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
export function Stat({label,value,detail}){return <div className="stat"><span>{label}</span><strong>{value}</strong>{detail&&<small>{detail}</small>}</div>}
export function ExternalLink({href,children}){return <a href={safeUrl(href)} target="_blank" rel="noopener noreferrer">{children}<ArrowUpRight size={12}/></a>}
export function Modal({title,onClose,children}){
 const ref=useRef(null)
 useEffect(()=>{ref.current.showModal();return()=>ref.current?.close()},[])
 return <dialog ref={ref} onCancel={onClose} className="modal"><header><h2>{title}</h2><button className="icon-button" aria-label="關閉" onClick={onClose}><X size={20}/></button></header>{children}</dialog>
}
// cards: on a phone every row becomes a small card instead of a table that scrolls sideways.
export function DataTable({columns,rows,empty='尚無紀錄',cards=false}){return <div className="table-wrap"><table className={cards?'cards '+(cards===true?'':cards):undefined}><thead><tr>{columns.map((c,i)=><th key={i}>{c.label}</th>)}</tr></thead><tbody>{rows.length?rows.map((row,i)=><tr key={row.id||i}>{columns.map((c,j)=><td key={j} data-label={c.label||undefined}>{c.render?c.render(row):row[c.key]}</td>)}</tr>):<tr><td colSpan={columns.length}><div className="table-empty">{empty}</div></td></tr>}</tbody></table></div>}
export function Chart({bars=[],indicators,curve,height=350,averages,hideVolume=false}){
 const ref=useRef(null)
 useEffect(()=>{
   if(!ref.current||!(curve?.length||bars.length))return
   const chart=createChart(ref.current,{height,layout:{background:{color:'#10151d'},textColor:'#b1c0d5',fontFamily:'system-ui'},grid:{vertLines:{color:'#1c2737'},horzLines:{color:'#263346'}},rightPriceScale:{borderColor:'#34435b'},timeScale:{borderColor:'#34435b',timeVisible:false},crosshair:{mode:0,vertLine:{color:'#7189aa',labelBackgroundColor:'#2f506c'},horzLine:{color:'#7189aa',labelBackgroundColor:'#2f506c'}}})
   if(curve){
     const line=chart.addSeries(LineSeries,{color:'#55ddff',lineWidth:2,title:'策略資產'})
     line.setData(curve.map(x=>({time:x.date,value:Number(x.equity)})))
     const benchmark=chart.addSeries(LineSeries,{color:'#a4adbd',lineWidth:1,lineStyle:2,title:'價格基準'})
     benchmark.setData(curve.map(x=>({time:x.date,value:Number(x.benchmark)})))
   }else{
     const candles=chart.addSeries(CandlestickSeries,{upColor:'#ff6b81',downColor:'#35e3aa',borderVisible:false,wickUpColor:'#ff6b81',wickDownColor:'#35e3aa'})
     candles.setData(bars.map(x=>({time:x.date,open:Number(x.open),high:Number(x.high),low:Number(x.low),close:Number(x.close)})))
     candles.priceScale().applyOptions({scaleMargins:{top:.1,bottom:.25}})
     if(!hideVolume){const volume=chart.addSeries(HistogramSeries,{priceFormat:{type:'volume'},priceScaleId:'volume'})
     volume.setData(bars.map(x=>({time:x.date,value:Number(x.volume),color:Number(x.close)>=Number(x.open)?'#783744':'#205e50'})))
     volume.priceScale().applyOptions({scaleMargins:{top:.8,bottom:0}})}
     for(const [key,color] of [['ma20','#ffd166'],['ma60','#79b8ff'],['ma120','#c4a3ff'],['ma240','#ff9d5c']]){
       if(!indicators?.[key]||!(averages||['ma20','ma60']).includes(key))continue
       const series=chart.addSeries(LineSeries,{color,lineWidth:1,priceLineVisible:false,lastValueVisible:false})
       series.setData(bars.flatMap((b,i)=>indicators[key][i]==null?[]:[{time:b.date,value:indicators[key][i]}]))
     }
   }
   chart.timeScale().fitContent()
   const observer=new ResizeObserver(entries=>chart.applyOptions({width:entries[0].contentRect.width}))
   observer.observe(ref.current)
   return()=>{observer.disconnect();chart.remove()}
 },[bars,indicators,curve,height,averages,hideVolume])
 if(!(bars.length||curve?.length))return <Empty title="還沒有可繪製的資料" text="同步官方日線，或載入清楚標示的示範資料。"/>
 return <div className="chart" ref={ref} role="img" aria-label={curve?'策略與價格基準資金曲線':'日 K 線、成交量與均線，紅漲綠跌'}/>
}
