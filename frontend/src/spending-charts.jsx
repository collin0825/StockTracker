import React,{useState} from 'react'
import {fmt} from './api'

const money=v=>'NT$'+fmt(v)
const WEEK=['日','一','二','三','四','五','六']
// One hue in four steps, the most spent farthest from the background; colours in styles.css.
const STEPS=['heat-1','heat-2','heat-3','heat-4']

// ---------- one cell per day ----------

// Steps hold equally many days, so one rent payment does not make every other day look empty.
function thresholds(amounts){
 const sorted=[...new Set(amounts.filter(x=>x>0))].sort((a,b)=>a-b)
 return sorted.length<=STEPS.length?sorted:STEPS.map((_,i)=>sorted[Math.ceil((i+1)*sorted.length/STEPS.length)-1])
}
export function SpendingCalendar({month,days,selected,onSelect,onShow}){
 const [y,m]=month.split('-').map(Number),first=new Date(Date.UTC(y,m-1,1)).getUTCDay(),count=new Date(Date.UTC(y,m,0)).getUTCDate()
 const byDay=Object.fromEntries((days||[]).map(x=>[x.day,x])),steps=thresholds((days||[]).map(x=>x.amount))
 const [over,setOver]=useState(''),shown=byDay[over||selected],key=over||selected
 const label=d=>{const date=new Date(d+'T00:00:00Z');return `${date.getUTCMonth()+1}/${date.getUTCDate()}（${WEEK[date.getUTCDay()]}）`}
 return <div className="spend-calendar"><div className="calendar-grid" onPointerLeave={()=>setOver('')}>
   {WEEK.map(w=><span key={w} className="calendar-week" aria-hidden="true">{w}</span>)}
   {Array.from({length:first},(_,i)=><span key={'b'+i}/>)}
   {Array.from({length:count},(_,i)=>{const day=`${month}-${String(i+1).padStart(2,'0')}`,x=byDay[day],level=x&&x.amount>0?steps.findIndex(t=>x.amount<=t):-1
    return <button type="button" key={day} className={'calendar-day'+(selected===day?' chosen':'')+(level<0?'':' '+STEPS[level+STEPS.length-steps.length])}
     aria-pressed={selected===day} aria-label={`${label(day)} ${x?`支出 ${money(x.amount)}，${x.count} 筆`:'沒有支出'}`} onPointerEnter={e=>e.pointerType==='mouse'&&setOver(day)} onFocus={()=>setOver(day)} onBlur={()=>setOver('')} onClick={()=>onSelect(selected===day?'':day)}>{i+1}</button>})}
  </div>
  <div className="calendar-foot"><span aria-live="polite">{key?<><strong>{shown?money(shown.amount):'沒有支出'}</strong> {label(key)}{shown?` · ${shown.count} 筆`:''}</>:'點一天看當天的交易'}</span>{selected&&!!byDay[selected]&&<button type="button" className="text-button" onClick={onShow}>看交易</button>}</div>
  {!!steps.length&&<div className="calendar-scale" aria-label="顏色代表的金額">{steps.map((t,i)=><span key={t}><i className={STEPS[i+STEPS.length-steps.length]}/>≤ {fmt(t)}</span>)}</div>}
 </div>
}

// ---------- parts of the month ----------

// Fixed order, checked for color blindness between neighbours; a category keeps its color from month to month.
const HUES=[1,2,3,4,5,6].map(n=>`var(--cat-${n})`),OTHER='var(--cat-other)'

/** Leaf totals → at most six top-level groups and 「其他」, each with the category ids it stands for. */
export function groupSpending(rows,categories){
 const by=Object.fromEntries((categories||[]).map(c=>[c.id,c])),order=(categories||[]).filter(c=>!c.parent_id).map(c=>c.id),groups={}
 for(const r of rows||[]){const c=by[r.category_id],top=c?(by[c.parent_id]||c):null,key=top?.id||'none',g=groups[key]||={key,name:top?.name||'未分類',amount:0,count:0,ids:[]};g.amount+=r.amount;g.count+=r.count;g.ids.push(r.category_id||'none')}
 const sorted=Object.values(groups).filter(g=>g.amount>0).sort((a,b)=>b.amount-a.amount),shown=sorted.length>7?sorted.slice(0,6):sorted.filter((g,i)=>i<6),rest=sorted.slice(shown.length),taken=new Set()
 for(const g of [...shown].sort((a,b)=>order.indexOf(a.key)-order.indexOf(b.key))){let slot=Math.max(order.indexOf(g.key),0)%HUES.length;while(taken.has(slot))slot=(slot+1)%HUES.length;taken.add(slot);g.slot=slot;g.color=HUES[slot]}
 if(rest.length)shown.push({key:'other',name:rest.length===1?rest[0].name:`其他 ${rest.length} 類`,amount:rest.reduce((s,g)=>s+g.amount,0),count:rest.reduce((s,g)=>s+g.count,0),ids:rest.flatMap(g=>g.ids),slot:HUES.length,color:OTHER})
 return shown
}
/** The colour a category has among those groups: its own part's, or that of the rest. */
export function colorIn(groups,categories){const by=Object.fromEntries((categories||[]).map(c=>[c.id,c]));return id=>groups.find(g=>g.key===(by[id]?.parent_id||id))?.color||OTHER}
const point=(r,a)=>[100+r*Math.sin(a),100-r*Math.cos(a)].map(x=>x.toFixed(2)).join(' ')
function arc(from,to){const R=92,r=62,pad=(to-from)>.04?1:0,big=to-from>Math.PI?1:0;return `M${point(R,from+pad/R)}A${R} ${R} 0 ${big} 1 ${point(R,to-pad/R)}L${point(r,to-pad/r)}A${r} ${r} 0 ${big} 0 ${point(r,from+pad/r)}Z`}
export function CategoryDonut({groups,selected,onSelect}){
 const [over,setOver]=useState(''),total=groups.reduce((s,g)=>s+g.amount,0),share=g=>Math.round(g.amount/total*100)+'%',active=groups.find(g=>g.key===(over||selected))
 let at=0;const arcs=[...groups].sort((a,b)=>a.slot-b.slot).map(g=>{const from=at;at+=g.amount/total*2*Math.PI;return [g,from,at]})
 const dim=g=>active&&active.key!==g.key?.35:1,pick=g=>onSelect(selected===g.key?'':g.key)
 return <div className="donut"><svg viewBox="0 0 200 200" role="img" aria-label={'支出分類：'+groups.map(g=>`${g.name} ${share(g)}`).join('、')} onPointerLeave={()=>setOver('')}>
   {arcs.length===1?<circle cx="100" cy="100" r="77" fill="none" style={{stroke:arcs[0][0].color}} strokeWidth="30" onClick={()=>pick(arcs[0][0])}/>:arcs.map(([g,from,to])=><path key={g.key} d={arc(from,to)} style={{fill:g.color}} opacity={dim(g)} onPointerEnter={e=>e.pointerType==='mouse'&&setOver(g.key)} onClick={()=>pick(g)}/>)}
   <text x="100" y="98" textAnchor="middle" className="donut-value">{money(active?active.amount:total)}</text><text x="100" y="118" textAnchor="middle" className="donut-label">{active?`${active.name.slice(0,8)} ${share(active)}`:'本月支出'}</text></svg>
  <ul>{groups.map(g=><li key={g.key}><button type="button" aria-pressed={selected===g.key} className={selected===g.key?'chosen':''} style={{opacity:dim(g)}} onPointerEnter={e=>e.pointerType==='mouse'&&setOver(g.key)} onPointerLeave={()=>setOver('')} onFocus={()=>setOver(g.key)} onBlur={()=>setOver('')} onClick={()=>pick(g)}><i style={{background:g.color}}/><span>{g.name}</span><b>{money(g.amount)}</b><small>{share(g)}</small></button></li>)}</ul></div>
}
