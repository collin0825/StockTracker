// 設定：what holds for all flows: whether anything starts by itself, what happens after the machine was off, and how much may be asked.
import React from 'react'
import {put} from './api'
import {Badge,Button,Check,ErrorBox,Failed,Field,Loading,Panel,useLoad} from './components'

const LIMIT={day:'當天',off:'不補跑'}
export function AiSettings({refresh,act,busy,go,system}){
 const {data:engine,error}=useLoad('/settings/scheduler',refresh),{data:providers}=useLoad('/llm/providers',refresh),{data:known}=useLoad('/research-roles',refresh),{data:usage}=useLoad('/usage',refresh)
 if(error&&!engine)return <Failed message={error}/>
 if(!engine)return <Panel><Loading/></Panel>
 const change=(x,said)=>act(()=>put('/settings/scheduler',{enabled:engine.enabled,catch_up:engine.catch_up,...x}),said).catch(()=>{}),models=(providers||[]).filter(x=>x.enabled&&x.model)
 return <><ErrorBox message={error}/><div className="two-columns"><Panel title="自動執行與補跑"><div className="padded form-stack">
   <Check checked={!engine.enabled} disabled={busy} onChange={e=>change({enabled:!e.target.checked},e.target.checked?'已暫停，流程不會自動開始':'已恢復，流程會照時間開始')}><b>暫停全部自動執行</b><small className="block muted">時間到了也不會開始；仍然可以在流程頁按「立即執行」。</small></Check>
   <Field label="補跑期限" hint="主機關機或睡眠時錯過的流程，恢復後在期限內只補最近一次，報告標題會寫「補跑」和原定時間。超過就不補，只留紀錄。盤前報告到收盤後才補的，只留在網站，不寄 Telegram。"><select value={engine.catch_up} disabled={busy} onChange={e=>change({catch_up:Number(e.target.value)||e.target.value},'補跑期限已更新')}>{engine.choices.map(x=><option key={x} value={x}>{LIMIT[x]||x+' 小時內'}</option>)}</select></Field></div></Panel>
  <Panel title="次數與預算"><div className="padded own"><section><h3>模型在 24 小時內最多問幾次</h3>{!providers?<Loading/>:models.length?<ul className="items">{models.map(x=><li key={x.id}><div className="item"><span className="item-what"><strong>{x.name}</strong><small>{x.model} · {x.kind==='ollama'?'地端':'雲端'}{x.is_free?'、免費':'、付費'}</small></span><span className="item-value"><b>{x.daily_calls} 次</b></span></div></li>)}</ul>:<p className="small muted">還沒有啟用的模型。</p>}<p className="small muted">所有功能一起算，角色另外有自己的上限。超過的步驟不會執行，報告改用規則版。地端模型一次只做一件事，步驟照順序排隊。</p></section>
   <section><h3>試跑</h3><p className="small">{known?`24 小時內最多 ${known.trials.calls} 次模型呼叫，還可以用 ${known.trials.left} 次。`:'讀取中…'}<span className="block muted">試跑只用家裡的免費模型，不占正式的額度；流程要開始時會先讓給流程。</span></p></section>
   <section><h3>付費的雲端模型</h3><p className="small">{system?.allow_paid_llm?'允許使用':'不允許使用'} <Badge>每日上限 US${Number(usage?.budget?.daily_limit||0)}</Badge> <Badge>每月上限 US${Number(usage?.budget?.monthly_limit||0)}</Badge></p></section>
   <Button type="button" secondary onClick={()=>go('settings/admin/models')}>到「模型與成本」調整</Button></div></Panel></div></>
}
