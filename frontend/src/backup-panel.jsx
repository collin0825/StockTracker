import React,{useEffect,useState} from 'react'
import {DatabaseBackup} from 'lucide-react'
import {put,post,waitJob,fmt,dateTime} from './api'
import {Panel,Field,Button,Stat,Notice,ErrorBox,useLoad} from './components'
const size=n=>n==null?'—':n>=2**30?(n/2**30).toFixed(1)+' GB':(n/2**20).toFixed(n<2**20*10?1:0)+' MB'
const short=v=>new Date(v).toLocaleString('zh-TW',{timeZone:'Asia/Taipei',hour12:false,month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'})
const DAYS=['週一','週二','週三','週四','週五','週六','週日'],OFTEN=[['daily','每天'],['weekly','每週'],['off','關閉']]
function age(at){const h=(Date.now()-new Date(at))/36e5;return h<1?'不到 1 小時前':h<48?Math.floor(h)+' 小時前':Math.floor(h/24)+' 天前'}

export function BackupPanel(props){
 const {data,error}=useLoad('/settings/backup',props.refresh),[form,setForm]=useState(null)
 useEffect(()=>{if(data)setForm(data.policy)},[data])
 if(!data||!form)return <ErrorBox message={error}/>
 const {last}=data,failed=data.job?.status==='failed',count=kind=>data.files.filter(x=>x.kind===kind).length
 const {often,weekday}=data.policy,off=often==='off',when=off?'不會自動備份':often==='weekly'?`每${DAYS[weekday]}自動備份`:'每天自動備份'
 const set=x=>setForm({...form,...x})
 return <Panel title="資料庫備份" description={(off?'備份整個資料庫':when+'整個資料庫')+'，加密後存放；每份都會完整讀過一次，確認可以打開才算成功。'} action={<Button busy={props.busy} onClick={()=>props.act(async()=>waitJob(await post('/backup')),'備份完成，並已確認可以讀取').catch(()=>{})}><DatabaseBackup size={15}/>立即備份</Button>}>
  <div className="stats-row"><Stat label="最近一次成功" value={last?age(last.at):'還沒有備份'} detail={last?dateTime(last.at)+(last.manual?' · 手動':' · 自動')+' · '+last.seconds+' 秒':off?'自動備份已關閉':'排在 '+short(data.next)}/><Stat label="備份大小" value={size(last?.bytes)} detail={last?fmt(last.rows)+' 筆資料，已加密':'—'}/><Stat label="目前保留" value={data.files.length+' 份'} detail={'自動 '+count('daily')+' 份 · 手動 '+count('manual')+' 份'}/><Stat label="下一次" value={off?'已關閉':short(data.next)} detail={'備份位置剩餘 '+size(data.free)}/></div>
  <div className="padded form-stack">
   {failed&&<ErrorBox message={'最近一次備份失敗（'+dateTime(data.job.at)+'）：'+data.job.error+'。先前的備份沒有被刪除。'}/>}
   {off&&<Notice><strong>自動備份已關閉。</strong>{last?`最近一次備份是 ${dateTime(last.at)}（${age(last.at)}）。`:'目前還沒有任何備份。'}之後新增或修改的資料，要按「立即備份」才會有備份；久沒備份也不會通知你。</Notice>}
   {data.overdue&&!failed&&<ErrorBox message={`${when}，但已經${last?'超過期限':'過了預定時間'}，還沒有成功的備份。`}/>}
   <Notice>{data.offsite?'備份位置已設定為主機以外的地方。':<><strong>備份還在同一台主機。</strong>硬碟壞掉或主機遺失時，資料庫和備份會一起不見。把 .env 的 BACKUP_DIR 改到另一顆硬碟、NAS 或同步資料夾，才算異地備份。</>}</Notice>
   <Notice><strong>兩把金鑰要另外保管一份</strong>，例如放進密碼管理器：.env 裡的 BACKUP_ENCRYPTION_KEY 用來打開備份檔，CREDENTIAL_ENCRYPTION_KEY 用來解開裡面的 API 金鑰與 Telegram Token。它們不在備份檔裡，也不會顯示在網站上；少了第一把，備份就打不開。{data.key&&<> 目前備份用的金鑰識別碼是 <code>{data.key}</code>。</>}</Notice>
   <form className="form-stack" onSubmit={e=>{e.preventDefault();props.act(()=>put('/settings/backup',form),'備份設定已更新').catch(()=>{})}}><div className="form-grid">
    <Field label="自動備份" hint={form.often==='off'?'只在按「立即備份」時備份':undefined}><select value={form.often} onChange={e=>set({often:e.target.value,...(e.target.value==='weekly'&&form.weekly<2?{weekly:4}:{})})}>{OFTEN.map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></Field>
    {form.often==='weekly'&&<Field label="星期"><select value={form.weekday} onChange={e=>set({weekday:Number(e.target.value)})}>{DAYS.map((name,n)=><option key={n} value={n}>{name}</option>)}</select></Field>}
    {form.often!=='off'&&<Field label="時間（台北）" hint="主機當時沒有開機，會在開機後補做一次。"><input type="time" required value={form.time} onChange={e=>set({time:e.target.value})}/></Field>}
    {form.often==='daily'&&<Field label="保留最近幾天" hint="每天一份"><input type="number" min="2" max="60" required value={form.daily} onChange={e=>set({daily:Number(e.target.value)})}/></Field>}
    {form.often!=='off'&&<Field label={form.often==='weekly'?'保留最近幾週':'再往前保留幾週'} hint="每週一份"><input type="number" min={form.often==='weekly'?2:0} max="52" required value={form.weekly} onChange={e=>set({weekly:Number(e.target.value)})}/></Field>}
   </div><div className="toolbar"><Button type="submit" secondary busy={props.busy}>儲存備份設定</Button></div></form>
   <p className="small muted">手動備份另外保留最近 {data.manual_kept} 份，不會擠掉自動備份；關閉自動備份不會刪除已有的檔案。部署新版本前的備份由部署程式另外保管。還原要在主機上操作，步驟在 docs/backup.md；網站不提供下載。</p>
  </div>
 </Panel>
}
