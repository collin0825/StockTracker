// Making an account, signing in through Tailscale, one's own ways in, leaving, and the administrator's rules for it.
import React,{useEffect,useState} from 'react'
import {Link2,Trash2,UserPlus,ShieldCheck,Unlink} from 'lucide-react'
import {api,post,put,del,dateTime,fmt} from './api'
import {Badge,Button,Check,DataTable,ErrorBox,Field,Modal,Notice,Panel,useLoad} from './components'
import {ShareLink,takeInvitation} from './family-page'
import {forgetPerson,waiting} from './offline'

export function strongEnough(p,u){return p.length>=10&&!(u&&u.length>=3&&p.toLowerCase().includes(u.toLowerCase()))&&new Set(p).size>=4}

// A sign-up link is opened as #signup=…: remembered in this tab, and taken out of the address bar and history.
export function takeSignup(){
 const token=location.hash.match(/^#signup=(.+)$/)?.[1]
 if(!token)return false
 sessionStorage.setItem('signup',decodeURIComponent(token));history.replaceState(null,'',location.pathname);return true
}

/** What this visitor holds: a sign-up link or a household invitation, and whether it is good for a new account. */
export function usePermit(mode){
 const read=()=>({link:sessionStorage.getItem('signup')||'',invite:sessionStorage.getItem('invitation')||''})
 const [held,setHeld]=useState(read),[answer,setAnswer]=useState(null)
 useEffect(()=>{const fn=()=>{if(takeSignup()||takeInvitation())setHeld(read())};window.addEventListener('hashchange',fn);return()=>window.removeEventListener('hashchange',fn)},[])
 const any=held.link||held.invite
 useEffect(()=>{let on=true;setAnswer(null);if(any&&mode!=='closed')post('/auth/signup/check',held).then(x=>on&&setAnswer(x)).catch(e=>on&&setAnswer({error:e.message}));return()=>{on=false}},[held.link,held.invite,mode])
 return {...held,valid:!!answer?.how,refused:any&&(mode==='closed'?'這個網站目前沒有開放註冊，請向系統管理員要帳號。':answer?.error)||'',waiting:!!any&&mode!=='closed'&&!answer}
}

export function RegisterForm({permit,onDone}){
 const [form,setForm]=useState({username:'',display_name:'',password:'',again:'',remember:false}),[error,setError]=useState(''),[busy,setBusy]=useState(false)
 const set=(k,v)=>setForm({...form,[k]:v}),mismatch=form.again&&form.again!==form.password
 async function submit(e){e.preventDefault();setError('');if(mismatch){setError('兩次輸入的密碼不一致');return}setBusy(true)
  try{await post('/auth/register',{username:form.username,display_name:form.display_name,password:form.password,remember:form.remember,link:permit.link,invite:permit.invite});sessionStorage.removeItem('signup');onDone()}catch(x){setError(x.message)}finally{setBusy(false)}}
 return <form onSubmit={submit}><ErrorBox message={error}/>
  <Field label="帳號" hint="3–40 個英數字，可含 . _ -，之後不能修改"><input name="new-username" value={form.username} onChange={e=>set('username',e.target.value.toLowerCase())} autoComplete="username" autoCapitalize="none" maxLength={40} required autoFocus/></Field>
  <Field label="顯示名稱" hint="一起記帳的家人會看到這個名字"><input name="display-name" value={form.display_name} onChange={e=>set('display_name',e.target.value)} autoComplete="nickname" maxLength={80}/></Field>
  <Field label="密碼" hint="至少 10 個字元，不可包含帳號名稱"><input name="new-password" type="password" value={form.password} onChange={e=>set('password',e.target.value)} autoComplete="new-password" maxLength={128} required/></Field>
  <Field label="再輸入一次密碼" hint={mismatch?'兩次輸入不一致':''}><input name="new-password-again" type="password" value={form.again} onChange={e=>set('again',e.target.value)} autoComplete="new-password" maxLength={128} required/></Field>
  <Check checked={form.remember} onChange={e=>set('remember',e.target.checked)}>在這台裝置保持登入 30 天</Check>
  <Button type="submit" className="yuzu" busy={busy} disabled={!strongEnough(form.password,form.username)||!!mismatch}><UserPlus size={15}/>建立帳號</Button></form>
}

/** Offered, never done by itself: whoever signed out stays signed out until the button is pressed. */
export function TailscaleSignIn({person,permit,onDone}){
 const [error,setError]=useState(''),[busy,setBusy]=useState(false),[remember,setRemember]=useState(false)
 const fresh=person.state==='new'||person.state==='needs_link'&&permit.valid
 async function go(){setError('');setBusy(true);try{await post('/auth/tailscale',{remember,link:permit.link,invite:permit.invite});sessionStorage.removeItem('signup');onDone()}catch(x){setError(x.message)}finally{setBusy(false)}}
 return <section className="tailscale-in" aria-label="用 Tailscale 登入"><ErrorBox message={error}/>
  {person.state==='ready'||fresh?<><Button className="yuzu" busy={busy} onClick={go}><ShieldCheck size={16}/>以 {person.name} {fresh?'建立帳號並繼續':'繼續'}</Button>
   <small>{fresh?<>第一次使用，會為 Tailscale 帳號 {person.login} 建立一個新帳號，不需要密碼。<strong>已經有帳號的話，請先用帳號密碼登入</strong>，再到「帳號與登入」綁定，才不會變成兩個。</>:<>Tailscale 帳號 {person.login}</>}</small>
   <Check checked={remember} onChange={e=>setRemember(e.target.checked)}>在這台裝置保持登入 30 天</Check></>
  :<small>{person.state==='blocked'?`Tailscale 帳號 ${person.login} 目前不能登入，請聯絡系統管理員。`:`Tailscale 帳號 ${person.login} 還沒有連到這裡的帳號。先用帳號密碼登入，再到「帳號與登入」綁定，下次就能直接繼續。`}</small>}
  <div className="or"><span>或用帳號密碼</span></div></section>
}

// ---------- own account ----------

export function WaysIn({me,onChanged}){
 const {data,error:failed,setData}=useLoad('/auth/me/identities'),[password,setPassword]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false)
 if(failed||!data||!(data.enabled||data.items.length))return null
 const change=async fn=>{setError('');setBusy(true);try{setData(await fn());setPassword('');onChanged()}catch(x){setError(x.message)}finally{setBusy(false)}},here=data.here
 return <Panel title="用 Tailscale 登入" description="綁定後，從 Tailscale 開啟本站時不用輸入密碼。"><div className="form-stack padded"><ErrorBox message={error}/>
  {data.items.map(x=><div className="invite-row" key={x.id}><Badge status="ok">已綁定</Badge><strong>{x.subject}</strong><small className="muted">{x.last_used_at?'最近使用 '+dateTime(x.last_used_at):'還沒用過'}</small><Button secondary busy={busy} disabled={!data.has_password&&data.items.length===1} onClick={()=>change(()=>del('/auth/me/identities/'+x.id))}><Unlink size={14}/>解除</Button></div>)}
  {!data.has_password&&<Notice>你的帳號還沒有密碼，只能從 Tailscale 登入。設定密碼後才能解除綁定，也才能在沒有 Tailscale 的地方登入。</Notice>}
  {!data.items.length&&data.enabled&&(!here?<p className="muted">要綁定時，請用 Tailscale 的網址（https://…ts.net）開啟這一頁。現在的連線沒有帶 Tailscale 的身分。</p>
   :here.taken?<p className="muted">目前連線的 Tailscale 帳號 {here.login} 已經綁定另一個帳號。</p>
   :<form className="form-stack" onSubmit={e=>{e.preventDefault();change(()=>post('/auth/me/identities',{password}))}}><p>目前連線的 Tailscale 帳號是 <strong>{here.login}</strong>（{here.name}）。</p><input type="text" autoComplete="username" value={me?.username||''} readOnly hidden/><Field label="輸入密碼確認是你"><input type="password" value={password} onChange={e=>setPassword(e.target.value)} autoComplete="current-password" required/></Field><Button type="submit" busy={busy} disabled={!password}><Link2 size={14}/>綁定</Button></form>)}
 </div></Panel>
}

export function LeavePanel({me}){
 const [open,setOpen]=useState(false)
 return <Panel className="leave" title="刪除我的帳號" description="永久刪除你的帳號與所有個人資料，不能復原。" action={<Button className="danger" onClick={()=>setOpen(true)}><Trash2 size={14}/>刪除我的帳號</Button>}>{open&&<LeaveDialog me={me} onClose={()=>setOpen(false)}/>}</Panel>
}

function LeaveDialog({me,onClose}){
 const {data,error:failed}=useLoad('/auth/me/deletion'),[form,setForm]=useState({confirm:'',password:''}),[error,setError]=useState(''),[busy,setBusy]=useState(false),[unsent,setUnsent]=useState(0)
 useEffect(()=>{waiting(me.id).then(x=>setUnsent(x.length)).catch(()=>{})},[me.id])
 async function submit(e){e.preventDefault();setError('');setBusy(true)
  try{await post('/auth/me/delete',form);await forgetPerson(me.id).catch(()=>{});sessionStorage.clear();window.dispatchEvent(new Event('auth-required'))}catch(x){setError(x.message);setBusy(false)}}
 return <Modal title="刪除我的帳號" onClose={onClose}><form className="form-stack" onSubmit={submit}><ErrorBox message={failed||error}/>
  {data?.blocked.length>0&&<><p><strong>還不能刪除，要先處理：</strong></p><ul className="plain-list">{data.blocked.map(x=><li key={x}>{x}</li>)}</ul></>}
  {data&&!data.blocked.length&&<><p>會<strong>永久刪除</strong>：</p><ul className="plain-list"><li>個人帳本：{data.accounts} 個帳戶、{fmt(data.transactions)} 筆交易，以及分類、預算、提醒、持股與淨值紀錄</li><li>自選股、策略、回測、模擬帳戶、監控、筆記與報告</li><li>Telegram bot 設定、存取權杖與 Webhook 金鑰</li>
    {data.households_deleted.map(x=><li key={x}>共用帳本「{x}」（只有你一個成員，會整本刪除）</li>)}{unsent>0&&<li>這台裝置還沒送出的 {unsent} 筆交易</li>}</ul>
   {data.households_left.length>0&&<Notice>你在「{data.households_left.map(x=>x.name).join('」「')}」記的內容會留給其他成員，上面仍有你的名字。{data.households_left.filter(x=>Number(x.balance)).map(x=><React.Fragment key={x.name}> 「{x.name}」還有 NT${fmt(Math.abs(x.balance))} 你{x.balance>0?'沒有收回':'沒有還'}。</React.Fragment>)}</Notice>}
   <Field label={`輸入你的帳號「${me.username}」以確認`}><input value={form.confirm} onChange={e=>setForm({...form,confirm:e.target.value})} autoComplete="off" autoCapitalize="none"/></Field>
   {me.has_password?<Field label="密碼"><input type="password" value={form.password} onChange={e=>setForm({...form,password:e.target.value})} autoComplete="current-password" required/></Field>:<p className="muted">你的帳號沒有密碼，會用綁定的 Tailscale 確認是你；請從 Tailscale 的網址開啟這一頁。</p>}</>}
  <div className="modal-actions"><Button type="button" secondary onClick={onClose}>取消</Button>{data&&!data.blocked.length&&<Button type="submit" className="danger" busy={busy} disabled={form.confirm.trim().toLowerCase()!==me.username||me.has_password&&!form.password}><Trash2 size={14}/>永久刪除</Button>}</div></form></Modal>
}

// ---------- administrator ----------

const MODES=[['closed','不開放（預設）','只有系統管理員能建立帳號。'],['link','有註冊連結才能註冊','連結由你在下面產生。家庭共享的邀請連結也算，每個邀請可以建立一個帳號。'],['open','任何人都能註冊','打得開這個網站的人都能建立帳號。網站放在公開網址時不要選這個。']]
const LINK_STATE={open:['可以使用','ok'],full:['已額滿'],expired:['已過期'],revoked:['已撤銷']}

export function SignupSettings({act,ModuleFields}){
 const {data,error,setData}=useLoad('/auth/signup'),[draft,setDraft]=useState(null),[sure,setSure]=useState(false)
 if(!data)return <ErrorBox message={error}/>
 const form=draft||data,set=(k,v)=>setDraft({...form,[k]:v}),at=data.connection,turnsOn=form.tailscale_login&&!data.tailscale_login
 const save=()=>act(()=>put('/auth/signup',{mode:form.mode,tailscale_login:form.tailscale_login,tailscale_signup:form.tailscale_login&&form.tailscale_signup,disabled_scopes:form.disabled_scopes,max_accounts:Number(form.max_accounts)}),'已更新註冊與登入方式').then(x=>{setData(x);setDraft(null);setSure(false)}).catch(()=>{})
 return <><form onSubmit={e=>{e.preventDefault();save()}}><div className="two-columns">
  <Panel title="誰可以自己註冊" description="新帳號一律是「一般使用者」，只看得到自己的資料。有人註冊時會通知系統管理員。"><div className="form-stack padded"><div role="radiogroup" aria-label="誰可以自己註冊" className="option-list">{MODES.map(([k,name,help])=><label key={k} className={form.mode===k?'chosen':''}><input type="radio" name="mode" value={k} checked={form.mode===k} onChange={()=>set('mode',k)}/><span><strong>{name}</strong><small>{help}</small></span></label>)}</div>
   <Field label="帳號總數上限" hint={`目前 ${data.accounts} 個。到上限後不能再自己註冊，系統管理員仍然可以建立。`}><input type="number" min="1" max="200" required value={form.max_accounts} onChange={e=>set('max_accounts',e.target.value)}/></Field></div></Panel>
  <Panel title="新帳號開放的功能" description="註冊當下套用；之後可以在帳號清單個別調整。"><div className="form-stack padded"><ModuleFields off={form.disabled_scopes} setOff={v=>set('disabled_scopes',v)}/></div></Panel>
 </div>
 <Panel title="用 Tailscale 登入" description="從 Tailscale 開啟本站的人，在登入頁按一下「以某某繼續」就能登入，不用密碼。系統管理員除外，一律用密碼。"><div className="form-stack padded">
  <Check checked={form.tailscale_login} onChange={e=>set('tailscale_login',e.target.checked)}>開啟 Tailscale 登入</Check>
  {turnsOn&&<><Notice>身分來自 Tailscale Serve 加在每個請求上的標頭，所以前提是：網站只綁在這台電腦（127.0.0.1，預設就是），別的裝置只能透過 <code>tailscale serve</code> 連進來。如果改成開放區域網路或放在別的代理後面，同一個網路的人就能冒充別人，不要開啟。</Notice><Check checked={sure} onChange={e=>setSure(e.target.checked)}>我確認這個網站只透過 Tailscale Serve 對外</Check></>}
  {form.tailscale_login&&<Check checked={form.tailscale_signup} onChange={e=>set('tailscale_signup',e.target.checked)}>從 Tailscale 連進來的人，第一次使用時可以自動註冊（不受上面的選項限制）</Check>}
  {!form.tailscale_login&&data.tailscale_login&&data.only_tailscale>0&&<Notice>有 {data.only_tailscale} 個帳號沒有密碼，關閉後就無法登入，要由你在帳號清單重設密碼。</Notice>}
  <p className="muted small">你現在的連線：來源 {at.ip||'不明'}{at.proxy?`（經由這台電腦上的代理）${at.tailnet?'，是 Tailscale 位址':''}`:''}{at.login?`，Tailscale 帳號 ${at.login}`:data.tailscale_login&&at.tailnet?'，沒有收到 Tailscale 帳號（加標籤的裝置沒有身分）':''}。{data.linked>0&&`已有 ${data.linked} 個帳號綁定。`}</p>
  {at.untrusted_proxy&&<Notice>前面還有一個代理（{at.untrusted_proxy}）不在信任清單，所以每個人看起來都是同一個來源：一個人猜錯太多次密碼，大家都會暫時不能登入，Tailscale 登入也不會出現。確認它是你自己的代理後，把這個位址加到 <code>.env</code> 的 <code>TRUSTED_PROXIES</code> 並重新啟動。</Notice>}
 </div></Panel>
 <div className="form-foot"><Button type="submit" className="yuzu" disabled={!draft||turnsOn&&!sure}>保存設定</Button>{draft&&<Button type="button" secondary onClick={()=>{setDraft(null);setSure(false)}}>取消變更</Button>}</div></form>
 <Links data={data} act={act} reload={()=>api('/auth/signup').then(setData).catch(()=>{})}/></>
}

function Links({data,act,reload}){
 const [form,setForm]=useState({note:'',max_uses:5,days:7}),[made,setMade]=useState(null),revoke=x=>x.state==='open'&&<Button ghost onClick={()=>act(()=>del('/auth/signup/links/'+x.id),'已撤銷註冊連結').then(reload).catch(()=>{})}>撤銷</Button>
 return <Panel title="註冊連結" description="一個連結可以給好幾個人用，到人數上限或到期為止。撤銷後立即失效，已經註冊的帳號不受影響。"><div className="form-stack padded">
  {data.mode==='closed'&&<Notice>目前不開放註冊，連結要等你選「有註冊連結才能註冊」並保存後才能使用。</Notice>}
  <form className="form-stack" onSubmit={e=>{e.preventDefault();act(()=>post('/auth/signup/links',{note:form.note,max_uses:Number(form.max_uses),days:Number(form.days)}),'已產生註冊連結').then(x=>{setMade(x);setForm({note:'',max_uses:5,days:7});reload()}).catch(()=>{})}}>
   <div className="form-grid three"><Field label="給誰用（備註）"><input value={form.note} onChange={e=>setForm({...form,note:e.target.value})} placeholder="例如 家人" maxLength={80}/></Field><Field label="人數上限"><input type="number" min="1" max="100" required value={form.max_uses} onChange={e=>setForm({...form,max_uses:e.target.value})}/></Field><Field label="有效天數"><input type="number" min="1" max="90" required value={form.days} onChange={e=>setForm({...form,days:e.target.value})}/></Field></div><Button type="submit" secondary><Link2 size={15}/>產生連結</Button></form></div>
  <DataTable rows={data.links} empty="還沒有註冊連結" card={x=>({title:<>{x.note||'沒有備註'}<Badge status={LINK_STATE[x.state][1]}>{LINK_STATE[x.state][0]}</Badge></>,sub:`${x.uses}／${x.max_uses} 人 · ${dateTime(x.expires_at)} 到期`,action:revoke(x)})} columns={[{label:'備註',render:x=>x.note||'—'},{label:'狀態',render:x=><Badge status={LINK_STATE[x.state][1]}>{LINK_STATE[x.state][0]}</Badge>},{label:'已註冊',render:x=>`${x.uses}／${x.max_uses} 人`},{label:'到期',render:x=>dateTime(x.expires_at)},{at:'do',label:'',render:revoke}]}/>
  {made&&<Modal title="註冊連結" onClose={()=>setMade(null)}><div className="form-stack"><p>最多 {made.max_uses} 個人可以用，{dateTime(made.expires_at)} 到期。<strong>關閉後就看不到了</strong>，需要時再產生新的。</p><ShareLink title="Wealth OS 註冊連結" link={location.origin+'/#signup='+made.token}/></div></Modal>}</Panel>
}
