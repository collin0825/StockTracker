// Money as it is written everywhere: amounts and their currencies, accounts, budgets, and what is missing from a sum.
import React from 'react'
import {CreditCard,Landmark,Wallet} from 'lucide-react'
import {dateTime,fmt} from './api'
import {Badge,Can,DataTable,Empty,ErrorBox,Modal,Notice,useLoad} from './components'

export const money=v=>v==null?'—':'NT$'+fmt(v)
export const inCurrency=(v,code)=>v==null?'—':!code||code==='TWD'?money(v):code+' '+fmt(v,2)
export const SIGN={income:'+',expense:'−',transfer:'⇄ '}
export const kindLabel={bank:'銀行',cash:'現金',credit_card:'信用卡',securities:'證券戶'}
export const AccountIcon=({kind,size=17})=>kind==='credit_card'?<CreditCard size={size}/>:kind==='cash'?<Wallet size={size}/>:<Landmark size={size}/>
// Foreign amounts show the original value first; under it what the bank charged, or an estimate until the statement is there.
export function Amount({value,currency,twd,sign='',billed,arrived}){const foreign=currency&&currency!=='TWD',more=arrived?'收到 '+arrived:!foreign?'':twd==null?'等待匯率':(billed?'帳單 ':'≈ ')+money(twd);return <>{sign}{inCurrency(value,currency)}{more&&<small className="block muted nowrap">{more}</small>}</>}
export function Unconverted({accounts,count}){return accounts?.length||count?<Notice>{accounts?.length?'缺少匯率，未完整計入淨值的帳戶：'+accounts.join('、')+'。':''}{count?`本月有 ${count} 筆外幣交易等待匯率，尚未計入支出。`:''}系統每半小時會重試取得匯率。</Notice>:null}
// Money spent from accounts this person may not look into: said once, so that the budget is not a riddle.
export function HiddenPart({hidden}){return hidden?.count?<Notice>另有 {hidden.count} 筆、共 {money(hidden.amount)} 的支出來自沒有對你公開的帳戶，未列入這裡的金額與預算。</Notice>:null}
const LEVEL={balance:'只看餘額',read:'可以看交易'}
// Why an account is here when it is not simply one of this ledger's.
export function AccountNote({x}){const text=x.shared_by?`${x.shared_by_name} 分享 · ${LEVEL[x.access]}`:x.access==='share'?`${x.space_name} · 我的 ${fmt(x.percent,x.percent%1?2:0)}%`:LEVEL[x.access]?'你'+(x.access==='read'?'只能查看':'只看得到餘額'):'';return text?<small className="block muted">{text}</small>:null}

export function SharedAccount({account,onClose}){
 const {data,error}=useLoad(`/ledger/transactions?account_id=${account.id}&limit=200`)
 return <Modal title={account.name} onClose={onClose}><div className="form-stack"><Notice>{account.shared_by_name} 的個人帳戶，最近 200 筆；只能看，也不算進共用帳本的支出。</Notice><ErrorBox message={error}/><DataTable cards="tx-cards" rows={data||[]} empty="沒有交易。" columns={[{at:'when',label:'時間',render:x=>dateTime(x.occurred_at).slice(0,-3)},{at:'what',label:'商家',render:x=><div><strong>{x.merchant_raw}</strong><small className="in-card muted">{dateTime(x.occurred_at).slice(0,-3)}</small></div>},{at:'category',label:'分類',render:x=>x.category_name||'未分類'},{at:'amount',label:'金額',render:x=><b><Amount value={x.amount} currency={x.currency} twd={x.amount_twd} billed={x.billed} sign={SIGN[x.direction]}/></b>}]}/></div></Modal>
}

/** All budgets together. One that lies inside another is counted once. */
export function budgetTotal(rows){const tops=new Set((rows||[]).map(r=>r.category)),own=(rows||[]).filter(r=>!r.category.includes('／')||!tops.has(r.category.split('／')[0])),sum=k=>own.reduce((s,r)=>s+r[k],0),budget=sum('budget');return budget?{budget,spent:sum('spent'),left:budget-sum('spent'),ratio:sum('spent')/budget}:null}
const share=r=>r==null?'—':Math.round(r*100)+'%'
export const Bar=({ratio,color})=><div className="bar"><i style={{width:Math.min(ratio||0,1)*100+'%',background:color}}/></div>
/** Budgets with what is left of them; colorOf gives a category the colour it has in the chart. short: one line for each. */
export function BudgetBars({rows,colorOf=()=>'var(--chart-line)',countOf=()=>null,action,short=false}){
 if(!rows?.length)return <Can needs="manage" otherwise={<Empty title="還沒有設定預算"/>}><Empty title="還沒有設定預算" text="替分類填入月預算，這裡就會顯示用了多少。" action={action}/></Can>
 return <><BudgetSum rows={rows}/><div className="budget-list">{rows.map(r=>{const color=colorOf(r),over=(r.ratio||0)>1,near=!over&&(r.ratio||0)>=.8,count=countOf(r);return <div key={r.category_id} className="budget-row"><div className="budget-label"><span className="budget-name"><i style={{background:color}}/><strong>{r.category}</strong>{count!=null&&<small className="muted budget-count">{count} 筆</small>}{short&&<small className="muted">{share(r.ratio)}</small>}{over?<Badge status="error">超過預算</Badge>:near?<Badge status="pending">快用完</Badge>:null}</span><span><b>{money(r.spent)}</b> <span className="muted">/ {money(r.budget)}</span></span></div>
  <Bar ratio={r.ratio} color={over?'var(--danger-ink)':color}/>{!short&&<small className="muted">{share(r.ratio)}{r.pace?` · 步調 ${r.pace.toFixed(2)}×`:''}{over?` · 超過 ${money(-r.remaining)}`:` · 還有 ${money(r.remaining)}`}</small>}</div>})}</div></>
}
function BudgetSum({rows}){const t=budgetTotal(rows);return t&&<div className="budget-sum"><div className="budget-label"><strong>總預算</strong><span><b>{money(t.spent)}</b> <span className="muted">/ {money(t.budget)}（{share(t.ratio)}）</span></span></div><Bar ratio={t.ratio} color="var(--yuzu)"/></div>}
