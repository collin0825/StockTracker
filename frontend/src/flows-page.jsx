// Who bought and who sold: the three kinds of institutions, by industry and by stock (backend app/modules/flows).
// Every number of the bubble chart is also in the list below it; solid and hollow say the same as the two colours.
import React,{useEffect,useRef,useState} from 'react'
import {Download} from 'lucide-react'
import {fmt,post} from './api'
import {Heading,TabBar,Button,DataTable,Empty,ErrorBox,Failed,FirstOf,Loading,Move,Panel,Tile,useLoad,useWidth} from './components'
import {useTab} from './site'

const WHO=[['total','三大法人'],['foreign','外資'],['trust','投信']],WEEK='日一二三四五六'
const plain=d=>new Date(d+'T00:00:00')
export const day=d=>{const x=plain(d);return `${x.getMonth()+1}/${x.getDate()}`}
const dayLong=d=>`${day(d)}（${WEEK[plain(d).getDay()]}）`
const sign=v=>v>0?'+':v<0?'−':''
// Dollars, short: 12.3 億, 640 萬.
export function short(v){if(v==null)return '—';const n=Math.abs(v);return !n?'0':sign(v)+(n>=1e10?fmt(n/1e8)+' 億':n>=9.95e6?fmt(n/1e8,n<1e8?2:1)+' 億':n>=1e4?fmt(n/1e4)+' 萬':'不到 1 萬')}
// Shares as lots of a thousand, the way the exchanges and brokers show them.
const lots=v=>{if(v==null)return '—';const n=Math.abs(v)/1000;return !v?'0':sign(v)+fmt(n,n<10&&n%1?1:0)}
const times=v=>{const n=Math.round(v*10)/10;return sign(n)+fmt(Math.abs(n),1)+' 倍'}
function Amount({value,children}){return <span className={'nowrap '+(value>0?'rise':value<0?'fall':'muted')}>{children??short(value)}</span>}
/** With an arrow, for the number that counts in a row. */
const Big=({value,children})=><Move value={value}>{children??short(value).replace(/^[+−]/,'')}</Move>
const run=n=>Math.abs(n)>1?`連${n>0?'買':'賣'} ${Math.abs(n)} 日`:n>0?'最近一天買超':n<0?'最近一天賣超':'最近一天沒有買賣超'
// What the quadrant means in plain words.
const MEANS={buying_more:'近 5 日買得比平常多。',buying_less:'還是買超，但比平常少。',selling_less:'還是賣超，但賣壓比平常小。',selling_more:'近 5 日賣得比平常多。',buying_on:'買得和平常差不多。',selling_on:'賣得和平常差不多。',flat:'近 5 日沒有買賣超。'}
const Status=({group,quadrants})=><span className={'badge '+(group.quadrant.startsWith('buying')?'rise':group.quadrant.startsWith('selling')?'fall':'')}>{quadrants[group.quadrant]}</span>

// ---------- one bubble per industry ----------

const root=v=>Math.sign(v)*Math.sqrt(Math.abs(v))
const TICKS=[1000,500,200,100,50,20,10,5,2,1,.5,.1]   // in 億
function layout(groups,width){
 const small=width<560,H=small?370:480,m={l:small?34:44,r:10,t:34,b:46},most=small?22:34,ink=groups.filter(g=>g.sum5||g.sum20)
 const far=Math.max(1e7,...ink.map(g=>Math.abs(g.sum5))),high=Math.max(.5,...ink.map(g=>Math.abs(g.strength))),big=Math.max(1,...ink.map(g=>Math.abs(g.sum20)))
 const mid=[(m.l+width-m.r)/2,(m.t+H-m.b)/2],w=(width-m.l-m.r)/2-most-3,h=(H-m.t-m.b)/2-most-22   // above and below there is room for the names of the corners
 // Root scale to both sides: one industry moves a hundred times more than another, and both should be seen.
 const x=v=>mid[0]+root(v)/Math.sqrt(far)*w,y=v=>mid[1]-v/high*h
 const dots=ink.map(g=>({g,x:x(g.sum5),y:y(g.strength),r:4+(most-4)*Math.sqrt(Math.abs(g.sum20)/big)})).sort((a,b)=>b.r-a.r)
 const xs=[];for(const t of TICKS)if(t*1e8<=far*1.05&&(xs.length?x(xs.at(-1)*1e8)-x(t*1e8):99)>=46&&x(t*1e8)-x(0)>=34)xs.push(t)
 const step=high>2?1:.5,ys=[];for(let v=step;v<=high*1.02;v+=step)ys.push(v)
 return {small,H,m,mid,x,y,dots,xs:[...xs.map(t=>-t),0,...xs.reverse()],ys:[...ys.map(v=>-v),0,...ys]}
}
// Names of the ones that moved most, where they touch no other bubble and cannot be taken for its name; the rest is named on touch and in the list.
function names(dots,box,count,chosen){
 const taken=[[box[0],box[1],box[0]+58,box[1]+20],[box[2]-58,box[1],box[2],box[1]+20],[box[0],box[3]-22,box[0]+58,box[3]],[box[2]-58,box[3]-22,box[2],box[3]]],out=[],wanted=[...dots].sort((a,b)=>(b.g.id===chosen)-(a.g.id===chosen)||Math.abs(b.g.sum5)-Math.abs(a.g.sum5)).slice(0,count)
 const hits=(a,b)=>a[0]<b[2]&&b[0]<a[2]&&a[1]<b[3]&&b[1]<a[3]
 for(const d of wanted){
  const w=[...d.g.name].length*12+4,mid=Math.max(box[0],Math.min(box[2]-w,d.x-w/2)),spots=[[d.x+d.r+4,d.y-8],[d.x-d.r-4-w,d.y-8],[mid,d.y-d.r-19],[mid,d.y+d.r+3]]
  if(d.r*2>w+6)spots.unshift([d.x-w/2,d.y-8])
  let placed=false
  for(const [i,[a,b]] of spots.entries()){
   const r=[a,b,a+w,b+16],inside=i===0&&d.r*2>w+6
   if(r[0]<box[0]||r[1]<box[1]||r[2]>box[2]||r[3]>box[3]||taken.some(t=>hits(t,r))||!inside&&dots.some(o=>o!==d&&Math.hypot(Math.max(r[0],Math.min(o.x,r[2]))-o.x,Math.max(r[1],Math.min(o.y,r[3]))-o.y)<o.r))continue
   taken.push(r);out.push({id:d.g.id,name:d.g.name,x:a+2,y:b+12,on:inside&&d.g.sum20>0});placed=true;break
  }
  // The chosen one always has its name, over whatever is there.
  if(!placed&&d.g.id===chosen){const a=mid,b=Math.max(box[1],d.y-d.r-19);taken.push([a,b,a+w,b+16]);out.push({id:d.g.id,name:d.g.name,x:a+2,y:b+12})}
 }
 return out
}
function Bubbles({groups,quadrants,selected,onSelect,who}){
 const [ref,width]=useWidth(),[over,setOver]=useState(null),svg=useRef(null)
 const l=width>=240?layout(groups,width):null,box=l&&[l.m.l,l.m.t,width-l.m.r,l.H-l.m.b]
 // The closest bubble counts, so a small one can be touched as well.
 function at(e){const r=svg.current.getBoundingClientRect(),px=e.clientX-r.left,py=e.clientY-r.top;let best=null,far=28;for(const d of l.dots){const n=Math.hypot(d.x-px,d.y-py)-d.r;if(n<far||n<=0&&best&&d.r<best.r){far=Math.max(n,0);best=d}}return best}
 const corner=(key,x,y,end)=><text key={key} x={x} y={y} textAnchor={end?'end':'start'} className="flow-corner">{quadrants[key]}</text>
 const shown=l?.dots.find(d=>d.g.id===over),mark=l?.dots.find(d=>d.g.id===selected)
 return <div className="flow-chart" ref={ref}>{l&&<>
  <svg ref={svg} width={width} height={l.H} role="img" aria-label={`${who}各產業買賣超泡泡圖，數字和下面的清單相同。`} onPointerMove={e=>e.pointerType==='mouse'&&setOver(at(e)?.g.id||null)} onPointerLeave={()=>setOver(null)} onClick={e=>{const d=at(e);onSelect(d&&d.g.id!==selected?d.g.id:'')}}>
   {l.xs.map(t=><g key={t}><line x1={l.x(t*1e8)} x2={l.x(t*1e8)} y1={box[1]} y2={box[3]} className={t?'grid':'axis'}/><text x={l.x(t*1e8)} y={box[3]+16} textAnchor="middle">{t?sign(t)+Math.abs(t):'0'}</text></g>)}
   {l.ys.map(v=><g key={v}><line x1={box[0]} x2={box[2]} y1={l.y(v)} y2={l.y(v)} className={v?'grid':'axis'}/><text x={box[0]-6} y={l.y(v)+4} textAnchor="end">{sign(v)+Math.abs(v)}</text></g>)}
   {corner('selling_less',box[0]+6,box[1]+16)}{corner('buying_more',box[2]-6,box[1]+16,true)}{corner('selling_more',box[0]+6,box[3]-8)}{corner('buying_less',box[2]-6,box[3]-8,true)}
   <text x={box[0]} y={14}>力道（倍）　↑ 越上面，近 5 日比平常強</text><text x={(box[0]+box[2])/2} y={l.H-8} textAnchor="middle">← 賣超　近 5 日金額（億元）　買超 →</text>
   {l.dots.map(({g,x,y,r})=><circle key={g.id} cx={x} cy={y} r={r} className={(g.sum20>0?'bought':'sold')+(g.id===selected?' chosen':'')}/>)}
   {mark&&<circle cx={mark.x} cy={mark.y} r={mark.r+4} className="halo"/>}
   {names(l.dots,box,l.small?7:12,selected).map(n=><text key={n.id} x={n.x} y={n.y} className={'flow-name'+(n.on?' on':'')}>{n.name}</text>)}
  </svg>
  {shown&&<div className="flow-tip" style={{left:Math.min(Math.max(shown.x,110),width-110),top:shown.y-shown.r-10}} role="presentation"><strong>{shown.g.name}</strong><span><b>{short(shown.g.sum5)}</b> 近 5 日</span><span><b>{short(shown.g.sum20)}</b> 近 20 日</span><span><b>{times(shown.g.strength)}</b> {quadrants[shown.g.quadrant]}</span></div>}
 </>}</div>
}

// ---------- day after day ----------

export function DailyBars({days,values,show=short,label}){
 const [over,setOver]=useState(null),most=Math.max(1,...values.map(Math.abs)),i=over??values.length-1,n=values.length
 const pick=e=>{const r=e.currentTarget.getBoundingClientRect();setOver(Math.max(0,Math.min(n-1,Math.floor((e.clientX-r.left)/r.width*n))))}
 return <div className="daily-bars"><svg viewBox={`0 0 ${n*10} 60`} preserveAspectRatio="none" role="img" aria-label={`${label}：${days.map((d,k)=>`${day(d)} ${show(values[k])}`).join('、')}`} onPointerMove={pick} onPointerDown={pick} onPointerLeave={()=>setOver(null)}>
   <line x1="0" x2={n*10} y1="30" y2="30"/>{values.map((v,k)=>{const h=v?Math.max(1,Math.abs(v)/most*28):0;return <rect key={k} x={k*10+1.2} width="7.6" y={v>0?30-h:30} height={h} className={v>0?'up':'down'} opacity={over==null||over===k?1:.4}/>})}</svg>
  <small>{n?<>{dayLong(days[i])}　<Amount value={values[i]}>{show(values[i])}</Amount></>:''}</small></div>
}

function Group({group,dates,quadrants,open}){
 return <div className="flow-group"><header><h3>{group.name}</h3><Status group={group} quadrants={quadrants}/><small className="muted">{group.stocks} 檔</small></header>
  <div className="tiles"><Tile label="近 5 日"><Big value={group.sum5}/></Tile><Tile label="近 20 日"><Big value={group.sum20}/></Tile><Tile label="近 5 日平均"><Amount value={group.avg5}/></Tile><Tile label="近 20 日平均"><Amount value={group.avg20}/></Tile></div>
  <p className="flow-force"><b>力道 {times(group.strength)}</b>　{MEANS[group.quadrant]}</p>
  <DailyBars days={dates} values={group.daily} label={group.name+'每日買賣超'}/>
  <h4>近 5 日金額最大的個股</h4><ul>{group.top.map(x=><li key={x.id}><button type="button" className="stock-link" onClick={()=>open(x.id)}><strong>{x.code}</strong>{x.name}</button><Big value={x.sum5}/></li>)}</ul></div>
}

// ---------- stocks ----------

function Stocks({data,open}){
 const [list,setList]=useState('together-buy'),[kind,side]=list.split('-'),rows=data[kind][side],together=kind==='together',days=x=>x.days>=data.sessions.need?`${x.days} 日以上`:`${x.days} 日`
 const stock={label:'股票',render:x=><><button type="button" className="stock-link" onClick={()=>open(x.id)}><strong>{x.code}</strong>{x.name}</button><small className="block muted">{x.industry}</small></>}
 const columns=together?[stock,{label:'外資近 5 日',at:'num',render:x=><Amount value={x.foreign5}/>},{label:'投信近 5 日',at:'num',render:x=><Amount value={x.trust5}/>},{label:'合計',at:'num',render:x=><strong><Big value={x.both5}/></strong>}]
  :[stock,{label:'連續天數',at:'num',render:days},{label:'這幾天的張數',at:'num',render:x=><Amount value={x.shares}>{lots(x.shares)}</Amount>},{label:'這幾天的金額',at:'num',render:x=><strong><Big value={x.amount}/></strong>}]
 const card=x=>({onClick:()=>open(x.id),title:x.code+' '+x.name,sub:together?<>{x.industry} · 外資 {short(x.foreign5)} · 投信 {short(x.trust5)}</>:<>{x.industry} · 連續 {days(x)} · {lots(x.shares)} 張</>,value:<Big value={together?x.both5:x.amount}/>})
 return <Panel title="個股法人排行" description={together?'外資和投信近 5 日都站在同一邊，依金額排序。':`${data.who_name}連續 ${data.streak} 個交易日以上都在同一邊，到 ${data.sessions.last?day(data.sessions.last):'最近一天'}為止。`}
   action={<div className="tabs" role="group" aria-label="排行">{[['together-buy','外資投信同買'],['together-sell','外資投信同賣'],['runs-buy',data.who_name+'連買'],['runs-sell',data.who_name+'連賣']].map(([id,label])=><button key={id} type="button" aria-pressed={list===id} onClick={()=>setList(id)}>{label}</button>)}</div>}>
  <FirstOf key={list} all={rows} unit="檔">{some=><DataTable rows={some} columns={columns} card={card} empty={data.sessions.have<data.short?`還差 ${data.short-data.sessions.have} 個交易日的資料。`:'目前沒有符合的個股。'}/>}</FirstOf></Panel>
}

function Missing({sessions,progress,needs,why=''}){
 return <Empty title={`還差 ${needs} 個交易日的資料`} text={`${why}目前連續的有 ${sessions.have} 天${sessions.gap?`，缺的是 ${dayLong(sessions.gap)}`:''}。${progress.waiting?`背景正在補抓，還有 ${progress.waiting} 個工作。`:'系統每晚會自動補抓。'}${progress.failed?`有 ${progress.failed} 個工作沒有成功，隔天會再試。`:''}`}/>
}

export function Flows(props){
 const [who,setWho]=useTab(WHO.map(x=>x[0])),[picked,pick]=useState(''),{data,error,loading}=useLoad('/market/flows?who='+who,props.refresh),s=data?.sessions,detail=useRef(null)
 const group=data?.groups.find(g=>g.id===picked)||data?.groups[0],selected=group?.id||''   // one is always open: the biggest at first
 const open=id=>{props.setSelected(id);props.go('research/stock')}
 function choose(id){if(!id)return;pick(id);requestAnimationFrame(()=>detail.current?.scrollIntoView({block:'nearest',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'}))}
 return <><Heading>{s&&!s.ready&&!data.progress.waiting&&props.me?.role==='admin'&&<Button secondary busy={props.busy} onClick={()=>props.act(()=>post('/sources/twse_institutional_history/sync'),'已開始在背景補抓，完成後會顯示在這裡').catch(()=>{})}><Download size={15}/>現在補抓</Button>}</Heading>
  {!data?error?<Failed message={error}/>:<Panel><Loading lines={8}/></Panel>:<><ErrorBox message={error}/>
   <TabBar pill label="買賣的人" items={WHO.map(([id,name])=>({id,name}))} current={who} onPick={setWho}/>
   <div className={loading?'flow-loading':''}><div className={s.ready?'flow-layout':''}><Panel title={`產業買賣超｜${data.who_name}`} description={s.ready?`${day(s.first)} 到 ${dayLong(s.last)}，${s.need} 個交易日。點泡泡或清單看細節。`:''}>
     {s.ready?<><Bubbles groups={data.groups} quadrants={data.quadrants} selected={selected} onSelect={choose} who={data.who_name}/>
      <ul className="flow-legend"><li><i className="bought"/>近 20 日買超</li><li><i className="sold"/>近 20 日賣超</li><li><i className="sizes"/>越大，近 20 日金額越大</li></ul>
      <details className="flow-how"><summary>力道怎麼算</summary><p>近 5 日平均比近 20 日平均多或少多少，以這 20 日裡平常一天的買賣超當作 1 倍。橫軸越外側刻度越密，大小產業才能放在同一張圖。</p></details></>
      :<Missing sessions={s} progress={data.progress} needs={s.missing} why={`要有 ${s.need} 個連續交易日才能比較，資料不夠就先不畫。`}/>}</Panel>
     {s.ready&&group&&<div ref={detail} className="scroll-target"><Panel><Group group={group} dates={s.dates} quadrants={data.quadrants} open={open}/></Panel></div>}</div>
    {s.ready&&<Panel title="產業籌碼清單"><FirstOf all={data.groups} unit="個產業">{rows=><DataTable rows={rows} cards="flow-industries" chosen={g=>g.id===selected} card={g=>({onClick:()=>choose(g.id),title:<>{g.name}<Status group={g} quadrants={data.quadrants}/></>,sub:`近 20 日 ${short(g.sum20)} · 力道 ${times(g.strength)}`,value:<Big value={g.sum5}/>,side:'近 5 日'})} columns={[
      {label:'產業',render:g=><button type="button" className="stock-link flow-pick" aria-pressed={g.id===selected} onClick={()=>choose(g.id)}>{g.name}</button>},
      {label:'狀態',render:g=><Status group={g} quadrants={data.quadrants}/>},{label:'近 5 日',at:'num',render:g=><strong><Big value={g.sum5}/></strong>},{label:'近 20 日',at:'num',render:g=><Amount value={g.sum20}/>},{label:'近 5 日平均',at:'num',render:g=><Amount value={g.avg5}/>},{label:'近 20 日平均',at:'num',render:g=><Amount value={g.avg20}/>},{label:'力道',at:'num',render:g=>times(g.strength)}]}/>}</FirstOf></Panel>}
    <Stocks data={data} open={open}/></div>
   <p className="page-note">{data.notes.join('')}{data.unpriced>0&&`有 ${data.unpriced} 檔沒有收盤價，沒有計入。`}</p></>}
 </>
}

// ---------- on the page of one stock ----------

export function StockFlows({iid,refresh}){
 const {data:loaded,error}=useLoad(iid?'/instruments/'+iid+'/flows':null,refresh),[all,setAll]=useState(false),[shown,setShown]=useState(null)
 useEffect(()=>{setShown(loaded&&iid?{iid,data:loaded}:null)},[loaded])
 const data=shown?.iid===iid?shown.data:null,rows=data?.rows||[],days=rows.map(x=>x.date).reverse(),sum=data?.summary
 if(data&&!data.supported)return null
 return <Panel title="籌碼｜三大法人買賣超" description={rows.length?`單位：張（1,000 股）。資料到 ${dayLong(rows[0].date)}`:''}><ErrorBox message={error}/>
  {data&&(rows.length?<><div className="flow-people">{[['foreign','外資'],['trust','投信'],['dealer','自營商']].map(([k,name])=><div key={k}><header><h3>{name}</h3><span className={'badge '+(sum[k].streak>0?'rise':sum[k].streak<0?'fall':'')}>{run(sum[k].streak)}</span></header>
    <dl>{[['近 5 日',sum[k].sum5],['近 20 日',sum[k].sum20]].map(([label,v])=><div key={label}><dt>{label}</dt><dd><Move value={v}>{lots(Math.abs(v)).replace(/^\+/,'')}</Move></dd></div>)}</dl>
    <DailyBars days={days} values={rows.map(x=>x[k]).reverse()} show={v=>lots(v)+' 張'} label={name+'每日買賣超'}/></div>)}</div>
   <DataTable rows={all?rows:rows.slice(0,10)} card={x=>({title:<>{dayLong(x.date)}<span className="muted">收 {fmt(x.close,2)}</span></>,sub:x.listed?`外資 ${lots(x.foreign)} · 投信 ${lots(x.trust)} · 自營商 ${lots(x.dealer)}`:'三大法人沒有買賣',value:<Move value={x.total}>{lots(Math.abs(x.total)).replace(/^\+/,'')} 張</Move>})} columns={[{label:'日期',render:x=><>{dayLong(x.date)}{!x.listed&&<small className="block muted">三大法人沒有買賣</small>}</>},{label:'三大法人合計',at:'num',render:x=><strong><Move value={x.total}>{lots(Math.abs(x.total)).replace(/^\+/,'')}</Move></strong>},...[['foreign','外資'],['trust','投信'],['dealer','自營商']].map(([k,label])=>({label,at:'num',render:x=><Amount value={x[k]}>{lots(x[k])}</Amount>})),{label:'收盤',at:'num',render:x=>fmt(x.close,2)}]}/>
   <div className="panel-bottom"><span>證交所、櫃買中心公布的已發生買賣，不是投資建議。{data.sessions.missing>0&&`近 20 日還差 ${data.sessions.missing} 個交易日。`}</span>{rows.length>10&&<button type="button" onClick={()=>setAll(!all)}>{all?'只看 10 日':`看 ${rows.length} 日`}</button>}</div></>
   :<Missing sessions={data.sessions} progress={data.progress} needs={data.sessions.missing}/>)}</Panel>
}
