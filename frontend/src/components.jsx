import React,{createContext,useContext,useEffect,useLayoutEffect,useRef,useState} from 'react'
import {createPortal} from 'react-dom'
import {createChart,CandlestickSeries,HistogramSeries,LineSeries} from 'lightweight-charts'
import {X,LoaderCircle,ArrowUpRight,Inbox,List,RefreshCw,TriangleAlert} from 'lucide-react'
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
/** Where the buttons of a page go: beside the title of the section, which the frame draws. */
export const Actions=createContext(null)
export function Heading({note,children}){const place=useContext(Actions);return <>{place&&children&&createPortal(children,place)}{note&&<p className="page-note">{note}</p>}</>}
export function Field({label,children,hint}){return <label className="field"><span>{label}</span>{children}{hint&&<small>{hint}</small>}</label>}
export function Check({children,...props}){return <label className="check"><input type="checkbox" {...props}/><span>{children}</span></label>}
/** What the program calls a state, in words. */
export const WORDS={failed_or_unknown:'失敗／未確認',truncated:'輸出達上限',invalid_output:'格式驗證失敗',invalid_claims:'數值敘述未通過',invalid_evidence:'證據驗證失敗',timeout:'模型逾時',http_error:'服務錯誤',connection_error:'連線失敗',never:'尚未執行',ok:'正常',error:'異常',changed:'設定已更新',pending:'待執行',running:'執行中',succeeded:'完成',failed:'失敗',expired:'已過期',cancelled:'已取消',rules_only:'規則報告',ai_reviewed:'含 AI 摘要',sent:'已交付',unknown:'待核對',sending:'交付中',filled:'已成交',rejected:'已拒絕'}
export function Badge({status,children}){return <span className={'badge '+(['ok','succeeded','sent','filled'].includes(status)?'ok':['pending','unknown'].includes(status)?'warn':['failed','error','rejected','failed_or_unknown','truncated','invalid_output','invalid_evidence','invalid_claims','timeout','http_error','connection_error'].includes(status)?'danger':'')}>{children||WORDS[status]||status}</span>}
/** A row of choices. What is open is always in sight; when they do not all fit, 「全部」 lists them.
    items: {id, name, href?, count?}; with an address each is a link, otherwise onPick(id) is called. */
export function TabBar({label,items,current,onPick,all=items,here=current,pill=false}){
 const bar=useRef(null),[over,setOver]=useState(false),[open,setOpen]=useState(false),names=items.map(x=>x.name).join()
 useLayoutEffect(()=>{const e=bar.current,look=()=>setOver(e.scrollWidth>e.clientWidth+1);look();const o=new ResizeObserver(look);o.observe(e);return()=>o.disconnect()},[names])
 useLayoutEffect(()=>{const e=bar.current,on=e.querySelector('[data-on]');if(on)e.scrollLeft=on.offsetLeft-(e.clientWidth-on.offsetWidth)/2},[current,over,names])
 const item=(x,on,className,after)=>{const its={key:x.id,className,'data-on':on||undefined,children:<>{x.name}{!!x.count&&<span className="nav-count">{x.count}</span>}</>};return x.href?<a {...its} key={x.id} href={x.href} aria-current={on?'page':undefined} onClick={after}/>:<button {...its} key={x.id} type="button" aria-pressed={on} onClick={()=>{after?.();onPick(x.id)}}/>}
 const Bar=items[0]?.href?'nav':'div'
 return <Bar className={'tab-bar'+(pill?' pill':'')} aria-label={label} role={items[0]?.href?undefined:'group'}><div className="tab-row" ref={bar}>{items.map(x=>item(x,x.id===current,'tab'))}</div>
  {over&&<button type="button" className="tab-all" aria-haspopup="dialog" onClick={()=>setOpen(true)}><List size={15}/>全部</button>}
  {open&&<Modal title={label} className="sheet" light onClose={()=>setOpen(false)}><div className="more"><div className="more-list">{all.map(x=>item(x,x.id===here,'nav-item',()=>setOpen(false)))}</div></div></Modal>}</Bar>
}
/** While something is on its way: grey lines in the place where it will be. */
export function Loading({lines=3}){return <div className="loading" role="status"><span className="sr-only">讀取中…</span>{Array.from({length:lines},(_,i)=><i key={i} style={{width:[92,74,84,60][i%4]+'%'}}/>)}</div>}
export const Again=createContext(()=>{})
/** What a page needs could not be read. */
export function Failed({message}){const again=useContext(Again);return message?<div className="failed" role="alert"><TriangleAlert size={20}/><div><strong>讀取失敗</strong><p>{message}</p></div><button type="button" className="button secondary" onClick={again}><RefreshCw size={15}/>重試</button></div>:null}
export function Empty({title='尚無資料',text,action}){return <div className="empty"><Inbox size={26}/><strong>{title}</strong>{text&&<p>{text}</p>}{action}</div>}
export function ErrorBox({message}){return message?<div role="alert" className="notice error">{message}</div>:null}
export function Notice({children,warn}){return <div className={'notice'+(warn?' warn':'')}>{children}</div>}
export function Panel({title,description,action,children,className=''}){return <section className={'panel '+className}>{(title||action)&&<header className="panel-head"><div><h2>{title}</h2>{description&&<p>{description}</p>}</div>{action}</header>}{children}</section>}
// Red is up and green is down; the arrow says the same without colour.
export function Move({value,children,none='—',pill}){return value==null?<span className="muted">{none}</span>:<span className={'nowrap '+(pill?'move-pill ':'')+(value>0?'rise':value<0?'fall':'')}>{value>0?'▲ ':value<0?'▼ ':''}{children??pct(Math.abs(value))}</span>}
export function Stat({label,value,detail}){return <div className="stat"><span>{label}</span><strong>{value}</strong>{detail&&<small>{detail}</small>}</div>}
/** A number with its name, inside a card. */
export function Tile({label,children}){return <div className="tile"><span>{label}</span><b>{children}</b></div>}
/** One entry of a list: what it is on the left, the number that counts on the right. action: a button beside it. */
export function Item({title,sub,value,side,chosen,onClick,action}){
 const inner=<><span className="item-what"><strong>{title}</strong>{sub&&<small>{sub}</small>}</span>{(value!=null||side)&&<span className="item-value">{value!=null&&<b>{value}</b>}{side&&<small>{side}</small>}</span>}</>
 return <li className={[chosen&&'chosen',action&&'acts'].filter(Boolean).join(' ')||undefined}>{onClick?<button type="button" className="item" aria-pressed={chosen} onClick={onClick}>{inner}</button>:<div className="item">{inner}</div>}{action}</li>
}
/** The first few of a long list, and the rest when asked for: children gets the ones to show. */
export function FirstOf({all,few=10,unit='筆',children}){const [open,setOpen]=useState(false);return <>{children(open?all:all.slice(0,few))}{all.length>few&&<div className="panel-bottom"><span>{open?`全部 ${all.length} ${unit}`:`前 ${few} ${unit}，共 ${all.length} ${unit}`}</span><button type="button" onClick={()=>setOpen(!open)}>{open?`只看前 ${few}`:'看全部'}</button></div>}</>}
export function ExternalLink({href,children}){return <a className="ext" href={safeUrl(href)} target="_blank" rel="noopener noreferrer">{children}<ArrowUpRight size={12}/></a>}
/** A window; on a phone it comes from below. light: a menu, closed by a tap beside it. */
export function Modal({title,onClose,children,className='',light=false}){
 const ref=useRef(null)
 useLayoutEffect(()=>{const e=ref.current;e.showModal();return()=>e.close()},[])   // closing it gives the focus back
 return <dialog ref={ref} onCancel={e=>{e.preventDefault();e.stopPropagation();onClose()}} onClick={light?e=>e.target===ref.current&&onClose():undefined} className={'modal '+className}><header><h2>{title}</h2><button className="icon-button" aria-label="關閉" onClick={onClose}><X size={20}/></button></header>{children}</dialog>
}
/** The width of a place in pixels, so that text in a drawing keeps its size on every screen: [ref, width]. */
export function useWidth(){
 const ref=useRef(null),[width,setWidth]=useState(0)
 useEffect(()=>{const watch=new ResizeObserver(x=>setWidth(Math.floor(x[0].contentRect.width)));watch.observe(ref.current);return()=>watch.disconnect()},[])
 return [ref,width]
}
const phone=matchMedia('(max-width:720px)')
/** Whether rows are drawn as cards: on a phone always, elsewhere when the table is wider than its place. */
function useCards(box,rows){
 const [cards,set]=useState(phone.matches),needed=useRef(0)
 useLayoutEffect(()=>{
  const e=box.current,look=()=>{if(phone.matches)set(true);else if(cards)set(e.clientWidth<needed.current);else if(e.scrollWidth>e.clientWidth+1){needed.current=e.scrollWidth;set(true)}}
  look();const o=new ResizeObserver(look);o.observe(e);return()=>o.disconnect()
 },[cards,rows])
 return cards
}
// Every row becomes a small card instead of a table that scrolls sideways; cards names a layout of its own.
// card(row): the same row as an entry of a list (the properties of Item), for tables with many columns. chosen(row): the row that is open.
// more(row): a name for the row; every entry of that list then opens, and shows what the columns hold and can do. Rows need an id.
// at: the name of a column, for that layout and for the side the numbers stand on. rows not there yet: the table says that it is loading, not that it is empty.
export function DataTable(props){return props.rows?<Table {...props}/>:<Loading/>}
function Table({columns,rows,empty='尚無紀錄',cards='',card,more,chosen=()=>false}){
 const box=useRef(null),narrow=useCards(box,rows),[open,setOpen]=useState(null),row=more&&open!=null&&rows.find(x=>x.id===open)
 if(narrow&&card)return <div className="table-wrap" ref={box}>{rows.length?<ul className={'items '+cards}>{rows.map((row,i)=><Item key={row.id||i} chosen={chosen(row)||undefined} onClick={more&&(()=>setOpen(row.id))} {...card(row)}/>)}</ul>:<div className="table-empty">{empty}</div>}
  {row&&<Modal title={more(row)} onClose={()=>setOpen(null)}><div className="row-all" onClick={e=>e.target.closest('button')&&setOpen(null)}>{columns.map((c,i)=>{const held=c.render?c.render(row):row[c.key];return held?<div key={i} className={c.at==='do'?'row-do':undefined}>{c.at!=='do'&&<span>{c.label}</span>}<div>{held}</div></div>:null})}</div></Modal>}</div>
 return <div className="table-wrap" ref={box}><table className={(narrow?'cards ':'')+cards}><thead><tr>{columns.map((c,i)=><th key={i} className={c.at}>{c.label}</th>)}</tr></thead><tbody>{rows.length?rows.map((row,i)=><tr key={row.id||i} className={chosen(row)?'chosen':undefined}>{columns.map((c,j)=><td key={j} className={c.at} data-label={c.label||undefined}><div>{c.render?c.render(row):row[c.key]}</div></td>)}</tr>):<tr><td colSpan={columns.length}><div className="table-empty">{empty}</div></td></tr>}</tbody></table></div>
}
let put=null
/** Asks before something is done: `if(!await ask('…',{yes:'刪除',danger:true}))return`. type: what has to be typed first; only: nothing to choose, just to read. */
export const ask=(text,options)=>new Promise(done=>put({text,...options,done}))
/** Draws those questions; one for the whole program. */
export function Asking(){
 const [question,set]=useState(null),[typed,type]=useState('')
 useEffect(()=>{put=x=>{type('');set(x)}},[])
 if(!question)return null
 const {text,yes='確定',danger,only,type:word,done}=question,end=answer=>{set(null);done(answer)}
 return <Modal title={question.title||'請確認'} className="ask" onClose={()=>end(false)}><form className="form-stack" onSubmit={e=>{e.preventDefault();end(true)}}><p>{text}</p>{word&&<Field label={`輸入「${word}」以確認`}><input value={typed} onChange={e=>type(e.target.value)} autoComplete="off"/></Field>}
  <div className="modal-actions">{!only&&<Button type="button" secondary onClick={()=>end(false)}>取消</Button>}<Button type="submit" className={danger?'danger':''} disabled={!!word&&typed!==word}>{yes}</Button></div></form></Modal>
}
// The averages keep their colour everywhere; the names are in styles.css.
export const AVERAGES={ma20:'var(--ma-20)',ma60:'var(--ma-60)',ma120:'var(--ma-120)',ma240:'var(--ma-240)'}
export function Chart({bars=[],indicators,curve,height=350,averages,hideVolume=false}){
 const ref=useRef(null),theme=useTheme()
 useEffect(()=>{
   if(!ref.current||!(curve?.length||bars.length))return
   const chart=createChart(ref.current,{height,...chartLook()})
   if(curve){
     const whole={type:'custom',minMove:1,formatter:v=>fmt(v)},line=chart.addSeries(LineSeries,{color:tint('--chart-line'),lineWidth:2,title:'策略',priceFormat:whole})
     line.setData(curve.map(x=>({time:x.date,value:Number(x.equity)})))
     const benchmark=chart.addSeries(LineSeries,{color:tint('--chart-second'),lineWidth:1,lineStyle:2,title:'持有不動',priceFormat:whole})
     benchmark.setData(curve.map(x=>({time:x.date,value:Number(x.benchmark)})))
   }else{
     const candles=chart.addSeries(CandlestickSeries,{priceLineColor:tint('--chart-second'),upColor:tint('--rise'),downColor:tint('--fall'),borderVisible:false,wickUpColor:tint('--rise'),wickDownColor:tint('--fall')})
     candles.setData(bars.map(x=>({time:x.date,open:Number(x.open),high:Number(x.high),low:Number(x.low),close:Number(x.close)})))
     candles.priceScale().applyOptions({scaleMargins:{top:.1,bottom:.25}})
     if(!hideVolume){const volume=chart.addSeries(HistogramSeries,{priceFormat:{type:'volume'},priceScaleId:'volume'})
     const up=tint('--vol-rise'),down=tint('--vol-fall');volume.setData(bars.map(x=>({time:x.date,value:Number(x.volume),color:Number(x.close)>=Number(x.open)?up:down})))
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
 if(!(bars.length||curve?.length))return <Empty title="還沒有可以畫的資料"/>
 return <div className="chart" ref={ref} role="img" aria-label={curve?'策略和同期持有不動的資金曲線':'日 K 線、成交量與均線，紅漲綠跌'}/>
}
