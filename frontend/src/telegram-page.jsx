import React,{useEffect,useState} from 'react'
import {Send} from 'lucide-react'
import {api,post,put,dateTime} from './api'
import {Heading,Badge,Button,Field,Check,ErrorBox,Notice,Panel,useLoad} from './components'
import {ConnectFlow,ago,usePolling} from './telegram-connect'

const EMPTY={enabled:false,include_charts:true,chat_id:'',bot_token:'',clear_token:false,reports:true,budget_alerts:true,reminders:true,system_alerts:true,system_alert_level:'warning',chat:true,show_balances:false,ledger:''}

// Everyone's own bot. Nobody, administrators included, can see or use another person's.
export function Telegram(props){
 const admin=props.me?.role==='admin'
 const [active,setActive]=useState(false),tick=usePolling(active)
 const {data,error}=useLoad('/me/telegram',props.refresh*1000+tick)
 const [form,setForm]=useState(EMPTY),[result,setResult]=useState(null),[chats,setChats]=useState(null),[failure,setFailure]=useState(''),[link,setLink]=useState('')
 useEffect(()=>setActive(ago(data?.connect?.stage)),[data?.connect?.stage])
 // Polling must not undo what is being typed: follow the server only when it saved something new.
 const shared=(props.spaces||[]).filter(x=>!x.archived&&x.can.includes('add'))
 const saved=data&&JSON.stringify(Object.keys(EMPTY).map(k=>data[k]))
 useEffect(()=>{if(data)setForm(Object.fromEntries(Object.keys(EMPTY).map(k=>[k,data[k]??EMPTY[k]])))},[saved])
 const set=(key,value)=>setForm(x=>({...x,[key]:value}))
 const run=(fn,message)=>{setFailure('');return props.act(fn,message).catch(e=>setFailure(e.message))}
 const save=e=>{e.preventDefault();run(()=>put('/me/telegram',{...form,bot_token:form.bot_token.trim(),chat_id:form.chat_id.trim()}),'已儲存')}
 const connected=data?.configured&&!active,isPrivate=/^\d+$/.test(data?.chat_id||''),checked=result||data?.last_check
 return <><Heading note="每個人有自己的機器人，別人（包括系統管理員）看不到也用不到你的。"/><ErrorBox message={error}/><ErrorBox message={failure}/>
  <div className="two-columns"><Panel title="連接"><div className="form-stack">
    {connected&&<div className={'notice '+(data.enabled?'good':'warn')}><strong>{data.enabled?'已連接':'已設定，但通知是關閉的'}</strong>{data.bot_username&&<>：@{data.bot_username}</>}{data.chat_name&&<>（{data.chat_name}）</>}</div>}
    {data&&!data.easy_setup&&!data.configured&&<Notice>{admin?<>還沒有設定開通用 bot。請先到 <a href="#settings/admin/bots">Telegram 機器人</a> 完成一次，之後每個人按一個按鈕就能連接。</>:'系統管理員還沒有開通 Telegram，請通知管理員。'}</Notice>}
    {connected&&<Button secondary busy={props.busy} disabled={!data.enabled} onClick={()=>run(()=>post('/me/telegram/test'),'測試訊息已送出')}><Send size={14}/>發送測試訊息</Button>}
    {data&&(data.easy_setup||active)&&<ConnectFlow state={data.connect} link={link} busy={props.busy} again={!!connected} label={connected?'換一個機器人':'連接 Telegram'} begin={()=>run(()=>post('/me/telegram/connect').then(x=>setLink(x.link)),'請在 Telegram 完成確認')} cancel={()=>run(()=>api('/me/telegram/connect',{method:'DELETE'}),'已取消')}/>}
   </div></Panel>
   <Panel title="要收到什麼"><form className="form-stack" onSubmit={save}>
    <Check checked={form.enabled} disabled={!data?.configured} onChange={e=>set('enabled',e.target.checked)}><strong>接收通知</strong></Check>
    <Check checked={form.reports} onChange={e=>set('reports',e.target.checked)}>盤前／盤後報告（內容是我的自選股與策略）</Check>
    <Check checked={form.include_charts} disabled={!form.reports} onChange={e=>set('include_charts',e.target.checked)}>報告附上大盤與產業圖表</Check>
    <Check checked={form.budget_alerts} onChange={e=>set('budget_alerts',e.target.checked)}>我的預算提醒（接近或超過預算時）</Check>
    <Check checked={form.reminders} onChange={e=>set('reminders',e.target.checked)}>繳款與自訂提醒（在 <a href="#reminders">提醒</a> 設定）</Check>
    {admin&&(data?.alerts_by_alert_bot?<p className="small muted">系統告警由獨立的告警 bot 發送，在 <a href="#settings/admin/bots">Telegram 機器人</a> 設定。</p>:<><Check checked={form.system_alerts} onChange={e=>set('system_alerts',e.target.checked)}>系統告警（連接 <a href="#settings/admin/bots">告警 bot</a> 之前，先由這個機器人發送）</Check>
     {form.system_alerts&&<Field label="告警等級"><select value={form.system_alert_level} onChange={e=>set('system_alert_level',e.target.value)}><option value="warning">嚴重與警告（建議）</option><option value="info">全部，包含單一資料來源失敗等提醒</option></select></Field>}</>)}
    <Button type="submit" className={connected?'yuzu':''} secondary={!connected} busy={props.busy} disabled={!data?.configured}>儲存</Button></form></Panel></div>
  {connected&&<Panel title="直接在 Telegram 記帳" action={data.chat&&isPrivate&&<Badge status={data.receiving?'ok':data.receiving_error?'failed':'pending'}>{data.receiving?'可以使用':data.receiving_error||'準備中，請稍候'}</Badge>}><div className="two-columns"><form className="form-stack" onSubmit={save}>
    <Check checked={form.chat} disabled={!isPrivate} onChange={e=>set('chat',e.target.checked)}><strong>可以傳訊息記帳和查詢</strong></Check>
    {!isPrivate&&<Notice>目前的接收對象不是私人對話，只能發送通知，不能記帳。</Notice>}
    <Check checked={form.show_balances} disabled={!form.chat||!isPrivate} onChange={e=>set('show_balances',e.target.checked)}>允許在 Telegram 顯示總資產和帳戶餘額</Check>
    {!!shared.length&&<Field label="傳訊息時記到" hint="記到個人時，每一筆下面都有按鈕可以分享到共用帳本。"><select value={form.ledger} onChange={e=>set('ledger',e.target.value)}><option value="">我的個人帳本</option>{shared.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}{form.ledger&&!shared.some(x=>x.id===form.ledger)&&<option value={form.ledger}>已不能使用（改記到個人帳本）</option>}</select></Field>}
    <p className="small muted">訊息會經過 Telegram 的伺服器，所以餘額預設不顯示。只有你本人的私人對話有作用。</p>
    <Button type="submit" secondary busy={props.busy}>儲存</Button></form>
   <ul className="chat-examples"><li><code>午餐 120</code>記一筆，之後可以改分類或復原</li><li><code>昨天 計程車 250 現金</code>指定日期和帳戶</li><li><code>+50000 薪水</code>記收入</li><li><code>提醒我每月 5 號繳房租 15000</code>到期前通知你</li><li>傳帳單照片，讀出金額和截止日後設成提醒（照片不保存）</li><li><code>/today</code>今天花了多少</li><li><code>/budget</code>預算還剩多少</li><li><code>/stock 2330</code>查收盤價</li><li><code>/help</code>全部用法</li></ul></div></Panel>}
  <details className="disclosure"><summary>進階：使用自己在 BotFather 建立的 bot</summary><div className="two-columns"><form className="form-stack" onSubmit={save}>
    <Field label="Bot Token" hint="留空保留既有設定，儲存後不會再顯示。"><input type="password" value={form.bot_token} onChange={e=>set('bot_token',e.target.value)} autoComplete="new-password" placeholder={data?.token_configured?'已設定，輸入新的可替換':'貼上 BotFather 提供的 Token'}/></Field>
    <Field label="Chat ID" hint="可用「載入最近對話」選擇，不必自己查。"><input value={form.chat_id} onChange={e=>set('chat_id',e.target.value)} placeholder="例如 123456789"/></Field>
    <Check checked={form.enabled} onChange={e=>set('enabled',e.target.checked)}>接收通知</Check>
    {data?.token_configured&&<Check checked={form.clear_token} onChange={e=>setForm(x=>({...x,clear_token:e.target.checked,enabled:e.target.checked?false:x.enabled}))}>刪除已保存的 Bot Token</Check>}
    {data&&!data.encryption_ready&&<Notice>請系統管理員先執行 scripts/configure.sh 並重新啟動後端服務。</Notice>}
    <Button type="submit" secondary busy={props.busy}>儲存</Button></form>
   <div className="form-stack"><ol className="setup-steps"><li>貼上 Token 並儲存。</li><li>打開你的 bot，按「開始」，再按「載入最近對話」選擇自己，儲存。</li><li>勾選「接收通知」並儲存。</li></ol>
    <div className="row-actions"><Button secondary busy={props.busy} disabled={!data?.token_configured} onClick={()=>run(async()=>setChats(await post('/me/telegram/chats')),'已讀取最近對話，請選擇接收對象')}>載入最近對話</Button><Button secondary busy={props.busy} disabled={!data?.token_configured} onClick={()=>run(async()=>setResult(await post('/me/telegram/check')),'已核對設定，未發送訊息')}>檢查連線</Button></div>
    {chats&&<><small>{chats.message}</small>{chats.chats.map(chat=><Button key={chat.id} secondary onClick={()=>set('chat_id',chat.id)}>選擇 {chat.name} · {chat.id}</Button>)}</>}
    {checked&&<Notice>Bot：@{checked.bot_username}{checked.chat_id&&<><br/>接收對象：{checked.chat_id} · {checked.chat_type}</>}<br/>核對時間：{dateTime(checked.checked_at)}</Notice>}</div></div></details>
 </>
}
