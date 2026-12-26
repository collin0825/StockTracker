import React,{useEffect,useState} from 'react'
import {put,post,waitJob,fmt} from './api'
import {when} from './ai-parts'
import {Panel,Field,Check,Button,ErrorBox,Loading,useLoad} from './components'

const KEPT=[['news_days','新聞與公告摘要（天）',7,1095],['digest_days','事件整理與網站索引（天）',1,180],['report_days','報告與通知副本（天）',7,3650],['screening_days','選股快照與策略草稿（天）',7,1095],['signal_days','訊號與成績單（天）',30,3650]]
/** How long news and reports are kept. */
export function RetentionForm(props){
 const {data,error}=useLoad('/settings/retention',props.refresh),[form,setForm]=useState(null)
 useEffect(()=>{if(data)setForm(data.policy)},[data])
 if(!form)return error?<ErrorBox message={error}/>:<Panel title="新聞與報告保存多久"><Loading/></Panel>
 const {news,digests,reports}=data.expired,last=data.last_run
 return <Panel title="新聞與報告保存多久" description="到期的每天清理一次。日線、財報、法人資料和記帳不受影響。"><form className="card-body" onSubmit={e=>{e.preventDefault();props.act(()=>put('/settings/retention',form),'保存期限已更新').catch(()=>{})}}><ErrorBox message={error}/>
  <div className="form-grid three">{KEPT.map(([key,label,min,max])=><Field key={key} label={label}><input type="number" min={min} max={max} required value={form[key]} onChange={e=>setForm({...form,[key]:Number(e.target.value)})}/></Field>)}<Field label="每天幾點清理（台北）"><input type="time" required value={form.cleanup_time||'03:20'} onChange={e=>setForm({...form,cleanup_time:e.target.value})}/></Field></div>
  <Check checked={form.enabled} onChange={e=>setForm({...form,enabled:e.target.checked})}>自動清理到期資料</Check>
  <p className="small muted">目前到期：新聞 {fmt(news)} 筆、事件整理 {fmt(digests)} 筆、報告 {fmt(reports)} 份。{last?`最近清理 ${when(last.at)}${last.removed?`，刪除新聞 ${last.removed.news} 筆`:''}。`:'還沒清理過。'}</p>
  <div className="row-actions"><Button type="submit" secondary busy={props.busy}>儲存保存期限</Button><Button type="button" ghost disabled={!data.policy.enabled||props.busy} onClick={()=>props.act(async()=>waitJob(await post('/retention/cleanup')),'已依保存期限清理').catch(()=>{})}>立即清理到期資料</Button></div>
  <details className="plain"><summary>怎麼計算</summary><ul className="plain-list muted">{data.notes.map(note=><li key={note}>{note}</li>)}</ul></details></form></Panel>
}
