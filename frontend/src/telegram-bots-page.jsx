import React,{useEffect,useState} from 'react'
import {Send} from 'lucide-react'
import {api,post,put,dateTime} from './api'
import {Button,Field,Badge,ErrorBox,Notice,Panel,useLoad} from './components'
import {ConnectFlow,ago,usePolling} from './telegram-connect'
import {Heading} from './research-pages'

const LEVEL={critical:['嚴重','failed'],warning:['警告',''],info:['提醒','']}
const BASE='/system/telegram'

function TokenForm({busy,save,configured}){
 const [token,setToken]=useState('')
 return <form className="form-stack" onSubmit={e=>{e.preventDefault();save(token.trim()).then(ok=>ok&&setToken(''))}}><Field label="Bot Token" hint="加密保存，之後不會再顯示。"><input type="password" value={token} onChange={e=>setToken(e.target.value)} autoComplete="new-password" placeholder={configured?'已設定，輸入新的可替換':'貼上 BotFather 給的 Token'}/></Field><Button type="submit" busy={busy} disabled={!token.trim()}>儲存並檢查</Button></form>
}
const Health=({bot})=><Badge status={bot.listening?'ok':bot.error?'failed':'pending'}>{bot.listening?'運作中':bot.error||'尚未開始接收，請稍候'}</Badge>

// The two bots the whole system shares. BotFather is needed once, for the setup bot only.
export function TelegramBots(props){
 const [active,setActive]=useState(false),tick=usePolling(active)
 const {data,error}=useLoad(BASE,props.refresh*1000+tick),{data:alerts,error:alertError}=useLoad('/system/alerts',props.refresh)
 const [failure,setFailure]=useState(''),[link,setLink]=useState('')
 const run=(fn,message)=>{setFailure('');return props.act(fn,message).catch(e=>setFailure(e.message))}
 const manager=data?.manager,bot=data?.alerts,me=bot?.me,flow=bot&&(ago(bot.connect.alerts.stage)?'alerts':ago(bot.connect.join.stage)?'join':'')
 const waiting=!!flow||!!(manager?.configured&&!manager.listening)
 useEffect(()=>setActive(waiting),[waiting])
 const connect=purpose=>run(()=>post(BASE+'/connect',{purpose}).then(x=>setLink(x.link)),'請在 Telegram 完成確認'),cancel=()=>run(()=>api(BASE+'/connect',{method:'DELETE'}),'已取消')
 const state=!alerts?'—':!alerts.configured?'未接上監控':!alerts.running?'告警程式沒有在執行':!alerts.monitoring_ok?'監控主機沒有回應':'監看中'
 return <><Heading title="Telegram 機器人" subtitle="全系統共用的兩個 bot：一個幫大家開通，一個專門送系統告警。每個人自己的 bot 在「我的 Telegram」。"/><ErrorBox message={error||alertError}/><ErrorBox message={failure}/>
  <div className="two-columns"><Panel title="1. 開通用 bot" description="只有這一個需要在 BotFather 手動建立，而且只做一次。">
    {manager?.configured?<div className="form-stack"><div className="toolbar"><strong>@{manager.username}</strong><Health bot={manager}/></div><p className="small muted">可以開始使用了。請家人登入後到「我的 Telegram」按「連接 Telegram」。</p>
      <details><summary>更換或移除</summary><div className="form-stack"><TokenForm busy={props.busy} configured save={t=>run(()=>put(BASE+'/manager',{bot_token:t}),'開通用 bot 已更新')}/><Button ghost busy={props.busy} onClick={()=>confirm('移除後，新的使用者就不能一鍵連接；已經連接的人不受影響。確定移除？')&&run(()=>api(BASE+'/manager',{method:'DELETE'}),'已移除')}>移除開通用 bot</Button></div></details></div>
     :<div className="form-stack"><ol className="setup-steps"><li>打開 <a href="https://t.me/BotFather" target="_blank" rel="noopener noreferrer">BotFather</a>，傳送 <code>/newbot</code>。</li><li>名稱隨意，例如「Wealth OS 開通」；帳號要以 <code>bot</code> 結尾。</li><li>把它回覆的 Token 貼到下面。不要貼到聊天室或其他地方。</li></ol><TokenForm busy={props.busy} save={t=>run(()=>put(BASE+'/manager',{bot_token:t}),'開通用 bot 已設定')}/></div>}
   </Panel>
   <Panel title="2. 系統告警 bot" description="服務中斷、工作失敗、部署與排程的結果。和個人的報告、記帳分開。">
    {bot&&<div className="form-stack">
     {bot.configured&&<div className="toolbar"><strong>@{bot.username}</strong><Health bot={bot}/></div>}
     {bot.configured&&me.connected&&<><Field label="我要收到"><select value={me.level} disabled={props.busy} onChange={e=>run(()=>put(BASE+'/alerts/me',{level:e.target.value}),'告警等級已更新')}><option value="warning">嚴重與警告（建議）</option><option value="info">全部，包含單一資料來源失敗等提醒</option></select></Field>
      <Field label="排程結果" hint="盤前、盤後等會產生報告的流程，每次結束時送一則。異常包含有缺、失敗、沒有執行與補跑。"><select value={me.runs} disabled={props.busy} onChange={e=>run(()=>put(BASE+'/alerts/me',{runs:e.target.value}),'排程結果通知已更新')}><option value="all">全部，成功也通知</option><option value="problems">只有異常</option><option value="none">不要</option></select></Field></>}
     {flow?<ConnectFlow link={link} state={bot.connect[flow]} join={flow==='join'} busy={props.busy} begin={()=>connect(flow)} cancel={cancel}/>
      :!bot.configured?<><p className="small muted">{manager?.configured?'按下後在 Telegram 確認兩次就會建立好。完成之前，告警照舊由你自己的 bot 發送。':'請先完成左邊的開通用 bot。'}</p><ConnectFlow link={link} state={bot.connect.alerts} busy={props.busy} disabled={!manager?.configured} label="建立告警 bot" begin={()=>connect('alerts')} cancel={cancel}/></>
      :!me.connected&&<><p className="small muted">你還沒有連接，告警目前由你自己的 bot 發送（如果有勾選）。</p><ConnectFlow link={link} state={bot.connect.join} busy={props.busy} label="連接我的 Telegram" begin={()=>connect('join')} cancel={cancel}/></>}
     {bot.configured&&bot.people.length>1&&<p className="small muted">系統管理員：{bot.people.map(p=>p.name+(p.connected?'（已連接）':'（未連接）')).join('、')}</p>}
     <details><summary>進階</summary><div className="form-stack"><TokenForm busy={props.busy} configured={bot.configured} save={t=>run(()=>put(BASE+'/alerts',{bot_token:t}),'告警 bot 已設定，請再按「連接我的 Telegram」')}/>
      {me.connected&&<Button ghost busy={props.busy} onClick={()=>run(()=>api(BASE+'/alerts/me',{method:'DELETE'}),'已中斷，告警改由你自己的 bot 發送')}>中斷我的連接</Button>}
      {bot.configured&&<Button ghost busy={props.busy} onClick={()=>confirm('移除後，告警改由每位系統管理員自己的 bot 發送。確定移除？')&&run(()=>api(BASE+'/alerts',{method:'DELETE'}),'已移除')}>移除告警 bot</Button>}</div></details></div>}
   </Panel></div>
  <Panel title="目前的系統告警" description="Prometheus 判斷異常後，由排程服務直接送出；整個系統停止時，改由主機上的監看程式發送。" action={<Button secondary busy={props.busy} onClick={()=>run(()=>post('/system/alerts/test'),'測試告警已送出')}><Send size={14}/>發送測試告警給我</Button>}>
   <div className="padded inline-stats"><span>狀態 <b>{state}</b></span><span>接收人數 <b>{alerts?.recipients??'—'}</b></span><span>上次檢查 <b>{alerts?.checked_at?dateTime(alerts.checked_at):'—'}</b></span><span>上次發送 <b>{alerts?.last_sent_at?dateTime(alerts.last_sent_at):'—'}</b></span></div>
   {alerts?.last_error&&<div className="padded"><ErrorBox message={'上次發送失敗：'+alerts.last_error}/></div>}
   {alerts?.active?.length?alerts.active.map((a,i)=><div className="alert-row" key={i}><Badge status={LEVEL[a.severity][1]}>{LEVEL[a.severity][0]}</Badge><span>{a.summary}</span><small className="muted">自 {dateTime(a.since)}{a.delivered?' · 已通知':''}</small></div>):<p className="padded small muted">目前沒有告警。</p>}
  </Panel>
 </>
}
