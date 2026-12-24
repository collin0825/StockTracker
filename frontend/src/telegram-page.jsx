import React,{useEffect,useState} from 'react'
import {Send} from 'lucide-react'
import {post,put,dateTime} from './api'
import {Button,Field,Check,Badge,ErrorBox,Notice,Panel,Stat,useLoad} from './components'
import {Heading} from './research-pages'

const EMPTY={enabled:false,include_charts:true,chat_id:'',bot_token:'',clear_token:false,reports:true,budget_alerts:true,system_alerts:true,system_alert_level:'warning'}
const LEVEL={critical:['嚴重','failed'],warning:['警告',''],info:['提醒','']}

// Everyone's own bot. Nobody, administrators included, can see or use another person's.
export function Telegram(props){
 const admin=props.me?.role==='admin'
 const {data,error}=useLoad('/me/telegram',props.refresh)
 const [form,setForm]=useState(EMPTY),[result,setResult]=useState(null),[chats,setChats]=useState(null),[failure,setFailure]=useState('')
 useEffect(()=>{if(data)setForm(Object.fromEntries(Object.keys(EMPTY).map(k=>[k,data[k]??EMPTY[k]])))},[data])
 const set=(key,value)=>setForm(x=>({...x,[key]:value}))
 const run=(fn,message)=>{setFailure('');return props.act(fn,message).catch(e=>setFailure(e.message))}
 const save=e=>{e.preventDefault();run(()=>put('/me/telegram',{...form,bot_token:form.bot_token.trim(),chat_id:form.chat_id.trim()}),'你的 Telegram 設定已加密保存')}
 const checked=result||data?.last_check,step=data?.enabled?4:data?.configured?3:data?.token_configured?2:1
 return <><Heading eyebrow="MY NOTIFICATIONS" title="我的 Telegram" subtitle="用你自己的 bot 把通知送到自己的手機。每個人各自設定，別人（包括系統管理員）看不到也用不到你的 bot。"/><ErrorBox message={error}/>
  <div className="stats-row"><Stat label="發送狀態" value={data?.enabled?'已啟用':'已關閉'}/><Stat label="Bot Token" value={data?.token_configured?'已設定':'尚未設定'} detail="保存後不會再顯示"/><Stat label="接收對象" value={data?.chat_id||'尚未設定'}/><Stat label="會收到" value={!data?.enabled?'—':[data.reports&&'報告',data.budget_alerts&&'預算',admin&&data.system_alerts&&'系統告警'].filter(Boolean).join('、')||'未勾選'}/></div>
  <div className="two-columns"><Panel title="連線與通知項目"><form className="form-stack" onSubmit={save}><ErrorBox message={failure}/>
    <Field label="Bot Token" hint="從 Telegram 的 BotFather 建立 bot 後取得；留空保留既有 Token。"><input type="password" value={form.bot_token} onChange={e=>set('bot_token',e.target.value)} autoComplete="new-password" placeholder={data?.token_configured?'已設定，輸入新的 Token 可替換':'貼上 BotFather 提供的 Token'}/></Field>
    <Field label="Chat ID" hint="可用右邊的「載入最近對話」選擇，不必自己查。"><input value={form.chat_id} onChange={e=>set('chat_id',e.target.value)} placeholder="例如 123456789"/></Field>
    <Check checked={form.enabled} onChange={e=>set('enabled',e.target.checked)}><strong>啟用發送</strong></Check>
    <Check checked={form.reports} onChange={e=>set('reports',e.target.checked)}>盤前／盤後報告（內容是我的自選股與策略）</Check>
    <Check checked={form.include_charts} disabled={!form.reports} onChange={e=>set('include_charts',e.target.checked)}>報告附上大盤與產業圖表</Check>
    <Check checked={form.budget_alerts} onChange={e=>set('budget_alerts',e.target.checked)}>我的預算提醒（接近或超過預算時）</Check>
    {admin&&<><Check checked={form.system_alerts} onChange={e=>set('system_alerts',e.target.checked)}>系統告警（服務中斷、工作失敗、部署結果）</Check>
     {form.system_alerts&&<Field label="告警等級"><select value={form.system_alert_level} onChange={e=>set('system_alert_level',e.target.value)}><option value="warning">嚴重與警告（建議）</option><option value="info">全部，包含單一資料來源失敗等提醒</option></select></Field>}</>}
    {data?.token_configured&&<Check checked={form.clear_token} onChange={e=>setForm(x=>({...x,clear_token:e.target.checked,enabled:e.target.checked?false:x.enabled}))}>刪除已保存的 Bot Token</Check>}
    {data&&!data.encryption_ready&&<Notice>請系統管理員先執行 scripts/configure.py 並重新啟動後端服務。</Notice>}
    <Button type="submit" busy={props.busy}>儲存</Button></form></Panel>
   <Panel title={step>3?'測試':'設定步驟'}><ol className="setup-steps"><li>在 Telegram 搜尋 <a href="https://t.me/BotFather" target="_blank" rel="noopener noreferrer">BotFather</a>，傳送 <code>/newbot</code> 建立自己的 bot。</li><li>把它給的 Token 貼到左邊並儲存。</li><li>打開你的 bot，按 Start，再按「載入最近對話」選擇自己，儲存。</li><li>勾選「啟用發送」並儲存，再發送測試訊息。</li></ol>
    <div className="form-stack"><div className="toolbar"><Button secondary busy={props.busy} disabled={!data?.token_configured} onClick={()=>run(async()=>setChats(await post('/me/telegram/chats')),'已讀取最近對話，請選擇接收對象')}>載入最近對話</Button><Button secondary busy={props.busy} disabled={!data?.token_configured} onClick={()=>run(async()=>setResult(await post('/me/telegram/check')),'已核對設定，未發送訊息')}>檢查連線</Button><Button busy={props.busy} disabled={!data?.enabled||!data?.configured} onClick={()=>run(()=>post('/me/telegram/test'),'測試訊息已送出')}><Send size={14}/>發送測試訊息</Button></div>
     {chats&&<><small>{chats.message}</small>{chats.chats.map(chat=><Button key={chat.id} secondary onClick={()=>set('chat_id',chat.id)}>選擇 {chat.name} · {chat.id}</Button>)}</>}
     {checked&&<Notice>Bot：@{checked.bot_username}{checked.chat_id&&<><br/>接收對象：{checked.chat_id} · {checked.chat_type}</>}<br/>核對時間：{dateTime(checked.checked_at)}</Notice>}</div></Panel></div>
  {admin&&<SystemAlerts {...props} canTest={data?.enabled&&data?.configured&&data?.system_alerts} run={run}/>}
 </>
}

function SystemAlerts({refresh,busy,canTest,run}){
 const {data,error}=useLoad('/system/alerts',refresh)
 const state=!data?'—':!data.configured?'未接上監控':!data.running?'告警程式沒有在執行':!data.monitoring_ok?'監控主機沒有回應':'監看中'
 return <Panel title="系統告警" description="Prometheus 判斷異常後，由排程服務直接送到勾選「系統告警」的系統管理員手機；整個系統停止時，改由主機上的監看程式發送。" action={<Button secondary busy={busy} disabled={!canTest} onClick={()=>run(()=>post('/system/alerts/test'),'測試告警已送出')}>發送測試告警</Button>}>
  <ErrorBox message={error}/><div className="padded inline-stats"><span>狀態 <b>{state}</b></span><span>接收人數 <b>{data?.recipients??'—'}</b></span><span>上次檢查 <b>{data?.checked_at?dateTime(data.checked_at):'—'}</b></span><span>上次發送 <b>{data?.last_sent_at?dateTime(data.last_sent_at):'—'}</b></span></div>
  {data?.last_error&&<div className="padded"><ErrorBox message={'上次發送失敗：'+data.last_error}/></div>}
  {data?.active?.length?data.active.map((a,i)=><div className="alert-row" key={i}><Badge status={LEVEL[a.severity][1]}>{LEVEL[a.severity][0]}</Badge><span>{a.summary}</span><small className="muted">自 {dateTime(a.since)}{a.delivered?' · 已通知':''}</small></div>):<p className="padded small muted">目前沒有告警。</p>}
 </Panel>
}
