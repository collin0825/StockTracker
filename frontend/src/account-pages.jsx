import React,{useEffect,useState} from 'react'
import {InstallApp} from './install-app'
import {Sun,Moon,SunMoon,KeyRound,LogOut,UserPlus,Trash2,Copy} from 'lucide-react'
import {api,post,patch,del,dateTime} from './api'
import {when} from './ai-parts'
import {ask,Button,Field,FirstOf,Heading,Loading,TabBar,Check,Badge,ErrorBox,Notice,Panel,Modal,DataTable,useLoad} from './components'
import {waitingForAnyone} from './offline'
import {chooseTheme,useChosenTheme} from './theme'
import {ROLE,useTab} from './site'
import {LeavePanel,RegisterForm,SignupSettings,TailscaleSignIn,WaysIn,strongEnough,usePermit} from './signup-pages'

const MODULE=[['research','台股研究','行情、自選股、策略、報告'],['ledger','記帳','交易、分類、預算、對帳'],['wealth','淨值與持股','總資產、實盤持股']]
// users.disabled_scopes in words, for the user list.
const switchedOff=u=>[...MODULE.flatMap(([k,n])=>u.disabled_scopes.includes(k+':read')?['沒有'+n]:u.disabled_scopes.includes(k+':write')&&u.role!=='viewer'?[n+'唯讀']:[]),...(u.disabled_scopes.includes('ai:use')&&u.role!=='viewer'?['沒有 AI']:[])]
const EVENT={login:'登入',logout:'登出',password_change:'變更密碼',password_reset:'管理員重設密碼',user_created:'建立帳號',user_updated:'更新帳號',user_deleted:'刪除帳號',token_created:'建立存取權杖',register:'自己註冊',signup_link:'開啟註冊連結',invite:'查看邀請',confirm:'確認身分',identity_linked:'綁定 Tailscale',identity_removed:'解除 Tailscale 綁定',signup_settings:'變更註冊與登入方式',signup_link_created:'產生註冊連結',signup_link_revoked:'撤銷註冊連結',
 flow_created:'新增研究流程',flow_changed:'修改研究流程',flow_deleted:'刪除研究流程',flow_draft:'儲存流程草稿',flow_activated:'啟用流程版本',role_created:'新增 AI 角色',role_changed:'修改 AI 角色',role_archived:'封存 AI 角色',role_restored:'取回 AI 角色',role_deleted:'刪除 AI 角色',prompt_draft:'儲存 Prompt 草稿',prompt_activated:'啟用 Prompt 版本',prompt_default:'恢復預設 Prompt'}
// How somebody signed in, or what allowed them to make an account.
const HOW={link:'註冊連結',invite:'家庭邀請',open:'開放註冊',tailscale:'Tailscale 自動註冊'},WAY={password:'密碼',tailscale:'Tailscale'}
const wayOf=x=>[HOW[x.how],WAY[x.method]].filter(Boolean).join('，')
const SCOPE={'research:read':'台股研究：讀取','research:write':'台股研究：修改','ledger:read':'記帳：讀取','ledger:write':'記帳：新增與修改','wealth:read':'淨值與持股：讀取','wealth:write':'淨值與持股：修改','ai:use':'使用 AI（消耗額度）',admin:'管理共用系統設定'}
// Short form for the token list: one line per area.
const scopeSummary=list=>[...[['research','台股研究'],['ledger','記帳'],['wealth','淨值']].flatMap(([k,n])=>list.includes(k+':write')?[n+' 讀寫']:list.includes(k+':read')?[n+' 唯讀']:[]),...(list.includes('ai:use')?['使用 AI']:[]),...(list.includes('admin')?['系統設定']:[])]
const REASON={bad_password:'密碼錯誤',bad_password_locked:'密碼錯誤，已鎖定',locked:'帳號鎖定中',unknown_user:'帳號不存在',inactive:'帳號已停用',ip_throttled:'來源 IP 嘗試過多',bad_current:'目前密碼錯誤',no_password:'帳號沒有密碼',not_linked:'Tailscale 帳號沒有綁定',no_identity:'沒有 Tailscale 身分',admin_identity:'管理員只能用密碼',closed:'沒有開放註冊',invalid:'連結無效',full:'帳號數已滿',name_taken:'帳號名稱不能使用',no_admin:'還沒有管理員'}
const device=ua=>{if(!ua)return '未知裝置';const os=/iPhone|iPad/.test(ua)?'iOS':/Android/.test(ua)?'Android':/Mac OS/.test(ua)?'macOS':/Windows/.test(ua)?'Windows':/Linux/.test(ua)?'Linux':'其他';const b=/Edg\//.test(ua)?'Edge':/Chrome\//.test(ua)?'Chrome':/Safari\//.test(ua)?'Safari':/Firefox\//.test(ua)?'Firefox':/curl|python|httpx/i.test(ua)?'程式':'瀏覽器';return b+' · '+os}
function randomPassword(){const a=new Uint8Array(12);crypto.getRandomValues(a);return Array.from(a,x=>'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'[x%55]).join('')+'-'+(10+a[0]%90)}

export function LoginPage({status,onDone}){
 const [form,setForm]=useState({username:'',password:'',remember:false}),[error,setError]=useState(''),[busy,setBusy]=useState(false),[unsent,setUnsent]=useState(0),permit=usePermit(status?.signup),[choice,setChoice]=useState(null)
 const may=permit.valid||status?.signup==='open',making=may&&(choice??(permit.valid&&!!permit.link)),known=status?.tailscale   // a sign-up link opens the form; somebody invited may have an account already
 useEffect(()=>{waitingForAnyone().then(setUnsent).catch(()=>{})},[])
 async function submit(e){e.preventDefault();setError('');setBusy(true);try{await post('/auth/login',form);onDone()}catch(x){setError(x.message)}finally{setBusy(false)}}
 return <main className="login"><div className="login-card"><div className="login-brand"><span className="brand-mark" aria-hidden="true">W</span><h1>Wealth OS</h1></div>
  {status?.setup_required?<><p>尚未建立任何帳號。請先執行 <code>sh scripts/configure.sh</code> 產生 <code>INITIAL_ADMIN_PASSWORD</code>，重啟 API 後以 <code>admin</code> 登入；或在容器內執行：</p><pre className="login-code">podman compose exec api python -m app.core.users create-admin 你的帳號</pre></>:
  <>{making?<p>建立你的帳號。自選股、記帳與淨值從空白開始，只有你自己看得到。</p>:<p>請登入。每位使用者的自選股、策略、記帳與淨值彼此分開。</p>}
   {permit.invite&&!permit.refused&&<Notice>你收到共用帳本的邀請。{making?'建立帳號後就可以加入。':may?'已經有帳號請登入，還沒有的話可以建立一個。':permit.waiting?'':'登入後就可以加入。'}</Notice>}{permit.refused&&<Notice>{permit.refused}{permit.invite?' 已經有帳號的話，登入後仍然可以加入。':''}</Notice>}
   {known&&!unsent&&<TailscaleSignIn person={known} permit={permit} onDone={onDone}/>}
   {making?<><RegisterForm permit={permit} onDone={onDone}/><Button ghost onClick={()=>setChoice(false)}>已經有帳號，改為登入</Button></>:<>{unsent>0&&<Notice>這台裝置有 {unsent} 筆交易還沒送出，用當時記帳的帳號登入後會自動送出。</Notice>}<form onSubmit={submit}><ErrorBox message={error}/>
   <Field label="帳號"><input value={form.username} onChange={e=>setForm({...form,username:e.target.value})} autoComplete="username" autoCapitalize="none" required autoFocus={!known}/></Field>
   <Field label="密碼"><input type="password" value={form.password} onChange={e=>setForm({...form,password:e.target.value})} autoComplete="current-password" required/></Field>
   <Check checked={form.remember} onChange={e=>setForm({...form,remember:e.target.checked})}>在這台裝置保持登入 30 天</Check>
   <Button type="submit" busy={busy} className="yuzu">登入</Button></form><p className="muted small">連續輸入錯誤 5 次會鎖定 15 分鐘；忘記密碼請聯絡系統管理員重設。</p>{may&&<Button secondary onClick={()=>setChoice(true)}><UserPlus size={15}/>建立新帳號</Button>}</>}</>}
 </div></main>
}

function PasswordForm({user,forced,onDone}){
 const [form,setForm]=useState({current_password:'',new_password:'',confirm:''}),[error,setError]=useState(''),[busy,setBusy]=useState(false),[done,setDone]=useState('')
 const mismatch=form.confirm&&form.confirm!==form.new_password
 async function submit(e){e.preventDefault();setError('');if(form.new_password!==form.confirm){setError('兩次輸入的新密碼不一致');return}setBusy(true)
  try{const r=await post('/auth/me/password',{current_password:form.current_password,new_password:form.new_password});setForm({current_password:'',new_password:'',confirm:''});setDone(r.other_sessions_revoked?`已變更，並登出其他 ${r.other_sessions_revoked} 個裝置。`:'密碼已變更。');onDone?.()}catch(x){setError(x.message)}finally{setBusy(false)}}
 return <form className="form-stack" onSubmit={submit}><ErrorBox message={error}/>{done&&<Notice>{done}</Notice>}
  {forced&&<Notice>這是第一次登入或系統管理員剛重設密碼，請先設定只有你知道的新密碼。</Notice>}
  <input type="text" autoComplete="username" value={user?.username||''} readOnly hidden/>
  {user?.has_password===false?<Notice>你的帳號還沒有密碼。設定時會用綁定的 Tailscale 確認是你，請從 Tailscale 的網址開啟這一頁。</Notice>:<Field label="目前密碼"><input type="password" value={form.current_password} onChange={e=>setForm({...form,current_password:e.target.value})} autoComplete="current-password" required/></Field>}
  <Field label="新密碼" hint="至少 10 個字元，不可包含帳號名稱；建議使用密碼管理器產生。"><input type="password" value={form.new_password} onChange={e=>setForm({...form,new_password:e.target.value})} autoComplete="new-password" required/></Field>
  <Field label="再輸入一次新密碼" hint={mismatch?'兩次輸入不一致':''}><input type="password" value={form.confirm} onChange={e=>setForm({...form,confirm:e.target.value})} autoComplete="new-password" required/></Field>
  <Button type="submit" busy={busy} disabled={!strongEnough(form.new_password,user?.username)||mismatch}>{user?.has_password===false?'設定密碼':'變更密碼'}</Button>
 </form>
}

export function ForcedPassword({user,onDone,onLogout}){
 return <main className="login"><div className="login-card"><div className="login-brand"><span className="brand-mark" aria-hidden="true"><KeyRound size={18}/></span><h1>設定新密碼</h1></div><p>{user?.display_name||user?.username}，繼續使用前請先變更密碼。變更後其他裝置會被登出。</p><PasswordForm user={user} forced onDone={onDone}/><Button ghost onClick={onLogout}><LogOut size={14}/>改用其他帳號</Button></div></main>
}

const PARTS=[['profile','個人資料與密碼'],['sessions','登入裝置'],['tokens','存取權杖'],['events','登入紀錄']],ADMIN_PARTS=[['users','帳號'],['signup','註冊與登入方式'],['quota','AI 額度預設值'],['events','全部登入紀錄']]
function Tabs({tab,setTab,items,label}){return <TabBar pill label={label} items={items.map(([id,name])=>({id,name}))} current={tab} onPick={setTab}/>}

export function Account(props){
 const [tab,setTab]=useTab(PARTS.map(x=>x[0])),[refresh,setRefresh]=useState(0)
 const {data:me}=useLoad('/auth/me',props.refresh+refresh)
 return <><Tabs label="帳號與登入" tab={tab} setTab={setTab} items={PARTS}/>
  {tab==='profile'&&<div className="two-columns"><Panel title="個人資料與外觀"><Profile me={me} act={props.act} onSaved={()=>setRefresh(x=>x+1)}/><Appearance/></Panel><Panel title={me?.has_password===false?'設定密碼':'變更密碼'} description="變更後，其他裝置都會被登出。"><PasswordForm user={me} onDone={()=>setRefresh(x=>x+1)}/></Panel></div>}
  {tab==='profile'&&<><div className="two-columns"><WaysIn key={String(me?.has_password)} me={me} onChanged={()=>setRefresh(x=>x+1)}/><InstallApp/></div>{me&&<LeavePanel me={me}/>}</>}
  {tab==='sessions'&&<Sessions act={props.act} refresh={props.refresh}/>}
  {tab==='tokens'&&<Tokens act={props.act} refresh={props.refresh} spaces={(props.spaces||[]).filter(x=>!x.archived)}/>}
  {tab==='events'&&<Events path="/auth/me/events" refresh={props.refresh}/>}
 </>
}

function Appearance(){
 const chosen=useChosenTheme()
 return <div className="appearance"><div className="field"><span>外觀</span><small>只影響這台裝置</small></div><div className="choice" role="group" aria-label="深淺色">{[['system','跟隨系統',SunMoon],['light','淺色',Sun],['dark','深色',Moon]].map(([k,l,Icon])=><button type="button" key={k} aria-pressed={chosen===k} onClick={()=>chooseTheme(k)}><Icon size={15}/>{l}</button>)}</div></div>
}

function Profile({me,act,onSaved}){
 const [typed,setName]=useState(null),name=typed??me?.display_name??''
 return <form className="form-stack" onSubmit={e=>{e.preventDefault();act(()=>patch('/auth/me',{display_name:name.trim()}),'顯示名稱已更新').then(()=>{setName(null);onSaved()}).catch(()=>{})}}>
  <div className="form-grid"><Field label="帳號（不能變更）"><input value={me?.username||''} disabled/></Field><Field label="角色"><input value={ROLE[me?.role]||''} disabled/></Field></div>
  <Field label="顯示名稱"><div className="input-row name"><input value={name} onChange={e=>setName(e.target.value)} maxLength={80}/><Button type="submit" secondary disabled={!name.trim()||name.trim()===me?.display_name}>儲存</Button></div></Field>
  {me&&<p className="small muted">上次登入 {when(me.last_login_at)} · {me.has_password===false?'還沒設定密碼':`密碼更新 ${when(me.password_changed_at)}`} · 目前用{me.via==='session'?'瀏覽器登入':me.via==='token'?'存取權杖':'系統權杖'}</p>}</form>
}

function Sessions({act,refresh}){
 const [n,setN]=useState(0)
 const {data,error}=useLoad('/auth/me/sessions',refresh+n)
 const reload=()=>setN(x=>x+1)
 const revoke=x=>x.current?<Badge status="ok">使用中</Badge>:<Button ghost onClick={()=>act(()=>del('/auth/me/sessions/'+x.id),'已撤銷').then(reload).catch(()=>{})}>撤銷</Button>
 return <Panel title="登入裝置" description="忘了登出的裝置，可以從這裡撤銷。" action={<Button secondary onClick={()=>act(()=>post('/auth/me/sessions/revoke-others'),'已登出其他裝置').then(reload).catch(()=>{})}><LogOut size={14}/>登出其他所有裝置</Button>}>
  <ErrorBox message={error}/><DataTable rows={data} card={x=>({title:device(x.user_agent),sub:`${x.ip||'—'} · 最近使用 ${when(x.last_seen_at)} · ${when(x.created_at)} 登入 · ${when(x.expires_at)} 到期（${x.remember?'保持登入':'一般登入'}）`,action:revoke(x)})} columns={[{label:'裝置',render:x=><div><strong>{device(x.user_agent)}</strong><small className="block muted">{x.ip||'—'}</small></div>},{label:'登入時間',render:x=>dateTime(x.created_at)},{label:'最近使用',render:x=>dateTime(x.last_seen_at)},{label:'到期',render:x=><span>{dateTime(x.expires_at)}<small className="block muted">{x.remember?'保持登入':'一般登入'}</small></span>},{at:'do',label:'',render:revoke}]}/></Panel>
}

function Tokens({act,refresh,spaces}){
 const [n,setN]=useState(0),[form,setForm]=useState({name:'',expires_days:90,scopes:null,spaces:[]}),[created,setCreated]=useState(null)
 const {data:available}=useLoad('/auth/me/tokens/scopes')
 // Read-only until the user ticks more.
 const chosen=form.scopes||(available||[]).filter(x=>x.read_only).map(x=>x.id)
 const toggle=(id,on)=>setForm({...form,scopes:on?[...chosen,id]:chosen.filter(x=>x!==id)})
 const {data,error}=useLoad('/auth/me/tokens',refresh+n)
 async function create(e){e.preventDefault();const r=await act(()=>post('/auth/me/tokens',{name:form.name,scopes:chosen,space_ids:form.spaces,expires_days:form.expires_days?Number(form.expires_days):null}),'已建立存取權杖');setCreated(r);setForm({name:'',expires_days:90,scopes:null,spaces:[]});setN(x=>x+1)}
 return <><Notice>存取權杖讓你自己的腳本或工具以<strong>你的帳號</strong>存取資料，但只能做勾選的事：<code>Authorization: Bearer wpat_…</code>。權杖不能用來管理帳號、金鑰或其他權杖，而且只在建立時顯示一次；不用時請撤銷。</Notice>
  <div className="two-columns"><Panel title="建立存取權杖"><form className="form-stack" onSubmit={create}><Field label="用途名稱"><input value={form.name} onChange={e=>setForm({...form,name:e.target.value})} placeholder="例如 每日備份腳本" required maxLength={100}/></Field><Field label="有效天數" hint="留空代表不過期（不建議）"><input type="number" min="1" max="730" value={form.expires_days} onChange={e=>setForm({...form,expires_days:e.target.value})}/></Field><Field label="權限" hint="預設唯讀。勾選「修改」會自動包含同一項的讀取。"/><div className="scope-list">{(available||[]).map(x=><Check key={x.id} checked={chosen.includes(x.id)} onChange={e=>toggle(x.id,e.target.checked)}><span title={x.description}>{SCOPE[x.id]||x.id}</span></Check>)}</div>{!!spaces.length&&<><Field label="可以使用的共用帳本" hint="個人帳本一定包含在內；沒勾的共用帳本，這個權杖完全看不到。"/><div className="scope-list">{spaces.map(x=><Check key={x.id} checked={form.spaces.includes(x.id)} onChange={e=>setForm({...form,spaces:e.target.checked?[...form.spaces,x.id]:form.spaces.filter(y=>y!==x.id)})}>{x.name}</Check>)}</div></>}{chosen.includes('admin')&&<Notice>這個權杖可以變更全站設定。除非腳本真的需要，否則不要勾選。</Notice>}<Button type="submit" className="yuzu" disabled={!chosen.length}><KeyRound size={14}/>建立</Button></form>
   {created&&<div className="card-body"><Notice><strong>請立即複製，關閉後無法再查看：</strong><br/><code className="secret">{created.token}</code></Notice><Button secondary onClick={()=>navigator.clipboard?.writeText(created.token)}><Copy size={14}/>複製</Button></div>}</Panel>
   <Panel title="已建立的權杖"><ErrorBox message={error}/><DataTable rows={data} empty="還沒有權杖。" more={x=>x.name} card={x=>({title:<>{x.name}{x.revoked&&<Badge>已撤銷</Badge>}</>,sub:`最近使用 ${x.last_used_at?when(x.last_used_at):'從未'} · ${x.expires_at?when(x.expires_at)+' 到期':'不過期'}`})} columns={[{label:'名稱',render:x=><span>{x.name}<small className="block muted">{x.prefix}…</small>{scopeSummary(x.scopes||[]).map(s=><small key={s} className="block nowrap">{s}</small>)}{!!x.space_ids?.length&&<small className="block muted">共用帳本：{x.space_ids.map(id=>spaces.find(s=>s.id===id)?.name||'已離開').join('、')}</small>}</span>},{label:'最近使用',render:x=>x.last_used_at?dateTime(x.last_used_at):'未使用'},{label:'到期',render:x=>x.expires_at?dateTime(x.expires_at):'不過期'},{at:'do',label:'',render:x=>x.revoked?<Badge>已撤銷</Badge>:<Button ghost onClick={()=>act(()=>del('/auth/me/tokens/'+x.id),'已撤銷權杖').then(()=>setN(y=>y+1)).catch(()=>{})}>撤銷</Button>}]}/></Panel></div></>
}

function Events({path,refresh,showUser}){
 const [failed,setFailed]=useState(false)
 const {data,error}=useLoad(path+(showUser&&failed?'?failed_only=true':''),refresh)
 const result=x=><Badge status={x.success?'ok':'failed'}>{x.success?'成功':REASON[x.reason]||x.reason||'失敗'}</Badge>,what=x=>EVENT[x.event]||x.event
 return <Panel title="登入紀錄" description="登入、密碼與帳號異動，以及流程、角色和 prompt 的修改。" action={showUser&&<Check checked={failed} onChange={e=>setFailed(e.target.checked)}>只看失敗</Check>}>
  <ErrorBox message={error}/>{!data?<Loading/>:<FirstOf all={data} few={15} unit="筆">{rows=><DataTable rows={rows} card={x=>({title:<>{what(x)}{result(x)}</>,sub:[when(x.created_at),showUser&&x.username,wayOf(x),x.ip,device(x.user_agent)].filter(Boolean).join(' · ')})} columns={[{label:'時間',render:x=>dateTime(x.created_at)},...(showUser?[{label:'帳號',key:'username'}]:[]),{label:'事件',render:x=><span>{what(x)}{wayOf(x)&&<small className="block muted">{wayOf(x)}</small>}</span>},{label:'結果',render:result},{label:'來源',render:x=><span>{x.ip||'—'}<small className="block muted">{device(x.user_agent)}</small></span>}]}/>}</FirstOf>}</Panel>
}

function State({x,all}){return <span className="badges">{x.locked?<Badge status="failed">鎖定中</Badge>:x.active?<Badge status="ok">啟用</Badge>:<Badge>停用</Badge>}{x.must_change_password&&<Badge status="pending">待改密碼</Badge>}{all&&x.tailscale&&<Badge>Tailscale</Badge>}{!x.has_password&&<Badge>沒有密碼</Badge>}</span>}
export function Users(props){
 const [n,setN]=useState(0),[tab,setTab]=useTab(ADMIN_PARTS.map(x=>x[0])),[create,setCreate]=useState(false),[reset,setReset]=useState(null),[remove,setRemove]=useState(null),[limit,setLimit]=useState(null),[rights,setRights]=useState(null)
 const {data,error}=useLoad('/auth/users',props.refresh+n)
 const reload=()=>setN(x=>x+1)
 const change=(u,body,msg)=>props.act(()=>patch('/auth/users/'+u.id,body),msg).then(reload).catch(()=>{})
 const admins=(data||[]).filter(x=>x.role==='admin'&&x.active).length,count=k=>data.filter(x=>x[k]).length,mine=x=>x.id===props.me?.id
 const stop=async x=>{if(!x.active||await ask(`停用「${x.display_name||x.username}」？所有裝置會立刻登出，資料會保留，之後可以再啟用。`,{yes:'停用',danger:true}))change(x,{active:!x.active},x.active?'已停用並登出':'已啟用')}
 return <><Heading><Button className="yuzu" onClick={()=>setCreate(true)}><UserPlus size={15}/>新增使用者</Button></Heading>
  <Tabs label="使用者管理" tab={tab} setTab={setTab} items={ADMIN_PARTS}/>
  {tab==='users'&&<Panel title={<>帳號{data&&<><Badge>{data.length} 個</Badge><Badge>{admins} 位系統管理員</Badge>{count('locked')>0&&<Badge status="failed">{count('locked')} 個鎖定中</Badge>}{count('must_change_password')>0&&<Badge status="pending">{count('must_change_password')} 個待改密碼</Badge>}</>}</>} description="每個人的自選股、記帳、淨值與 Telegram 完全分開，系統管理員也看不到別人的。"><ErrorBox message={error}/><DataTable rows={data} more={x=>x.display_name||x.username}
   card={x=>({title:<>{x.display_name||x.username}{switchedOff(x).map(s=><Badge key={s}>{s}</Badge>)}</>,sub:`${x.username}${mine(x)?' · 你':''} · ${ROLE[x.role]} · AI ${x.ai_quota.daily_calls.used}／${x.ai_quota.daily_calls.limit??'不限'} 次`,side:<State x={x}/>})} columns={[
   {label:'使用者',render:x=><div><strong>{x.display_name||x.username}</strong><small className="block muted">{x.username}{mine(x)?' · 你':''}</small></div>},
   {label:'角色',render:x=><select className="role-select" aria-label={x.username+' 的角色'} value={x.role} disabled={mine(x)} onChange={e=>change(x,{role:e.target.value},'角色已更新')}>{Object.entries(ROLE).map(([k,n])=><option key={k} value={k}>{n}</option>)}</select>},
   {label:'開放的功能',render:x=><button type="button" className="text-button" title="調整這個帳號能用的功能" onClick={()=>setRights(x)}>{switchedOff(x).join('、')||'全部'}</button>},
   {label:'狀態',render:x=><State x={x} all/>},
   {label:'上次登入',render:x=><span className="nowrap">{x.last_login_at?when(x.last_login_at):'從未登入'}<small className="block muted">{x.active_sessions} 個裝置</small></span>},
   {label:'AI 用量',render:x=><button type="button" className="text-button" title="過去 24 小時的互動呼叫／本月付費金額，按一下調整上限" onClick={()=>setLimit(x)}><span className="nowrap">{x.ai_quota.daily_calls.used}／{x.ai_quota.daily_calls.limit??'不限'} 次<small className="block">US${Number(x.ai_quota.monthly_usd.used).toFixed(2)}／{x.ai_quota.monthly_usd.limit==null?'不限':Number(x.ai_quota.monthly_usd.limit).toFixed(2)}</small></span></button>},
   {at:'do',label:'',render:x=>(x.locked||!mine(x))&&<div className="row-actions">{x.locked&&<Button ghost onClick={()=>change(x,{unlock:true},'已解除鎖定')}>解鎖</Button>}
    {!mine(x)&&<><Button ghost onClick={()=>setReset(x)}>重設密碼</Button><Button ghost onClick={()=>stop(x)}>{x.active?'停用':'啟用'}</Button><Button ghost onClick={()=>setRemove(x)}>刪除</Button></>}</div>}]}/></Panel>}
  {tab==='signup'&&<SignupSettings act={props.act} ModuleFields={ModuleFields}/>}
  {tab==='quota'&&<QuotaDefaults act={props.act} onSaved={reload}/>}
  {rights&&<ModuleSwitches user={rights} act={props.act} onClose={()=>{setRights(null);reload()}}/>}
  {limit&&<PersonalQuota user={limit} act={props.act} onClose={()=>{setLimit(null);reload()}}/>}
  {tab==='events'&&<Events path="/auth/events" refresh={props.refresh+n} showUser/>}
  {create&&<CreateUser act={props.act} onClose={()=>{setCreate(false);reload()}}/>}
  {reset&&<ResetPassword user={reset} act={props.act} onClose={()=>{setReset(null);reload()}}/>}
  {remove&&<DeleteUser user={remove} act={props.act} onClose={()=>{setRemove(null);reload()}}/>}
 </>
}

function QuotaDefaults({act,onSaved}){
 const {data,setData}=useLoad('/settings/ai-quota')
 if(!data)return null
 const field=(key,label,hint,step='1')=><Field label={label} hint={hint}><input type="number" min="0" step={step} required value={data[key]} onChange={e=>setData({...data,[key]:e.target.value})}/></Field>
 return <Panel title="一般使用者的 AI 額度預設值" description="避免一個人用完全部的次數。管理員預設不限；要替某個人另外設定，到帳號清單按他的 AI 用量。"><form className="form-stack" onSubmit={e=>{e.preventDefault();act(()=>api('/settings/ai-quota',{method:'PUT',body:JSON.stringify({member_daily_calls:Number(data.member_daily_calls),member_classify_calls:Number(data.member_classify_calls),member_monthly_usd:String(data.member_monthly_usd)})}),'已更新 AI 額度預設值').then(onSaved).catch(()=>{})}}>
  <div className="form-grid">{field('member_daily_calls','每人 24 小時互動呼叫','顧問、財報問答與 AI 策略草稿；每題約 2 次')}{field('member_classify_calls','每人 24 小時自動分類','用完後，新商家改進待審核，不會漏帳')}</div>
  {field('member_monthly_usd','每人每月付費模型上限（美元）','只計算付費模型；地端免費模型不受此限','0.01')}<Button type="submit" className="yuzu">保存</Button></form></Panel>
}

function ModuleFields({off,setOff,viewer=false}){
 const level=k=>off.includes(k+':read')?'off':viewer||off.includes(k+':write')?'read':'write'
 const choose=(k,v)=>setOff([...off.filter(x=>!x.startsWith(k+':')),...(v==='write'?[]:v==='read'?(viewer?[]:[k+':write']):[k+':read',k+':write'])])
 return <>{MODULE.map(([k,name,hint])=><Field key={k} label={name} hint={hint}><select value={level(k)} onChange={e=>choose(k,e.target.value)}>{!viewer&&<option value="write">可以查看與修改</option>}<option value="read">只能查看</option><option value="off">不開放</option></select></Field>)}
  {!viewer&&<Check checked={!off.includes('ai:use')} onChange={e=>setOff(e.target.checked?off.filter(x=>x!=='ai:use'):[...off,'ai:use'])}>可以使用 AI（財務顧問、財報問答、AI 策略草稿）</Check>}</>
}

function ModuleSwitches({user,act,onClose}){
 const [off,setOff]=useState(user.disabled_scopes),[error,setError]=useState('')
 return <Modal title={'開放的功能：'+user.username} onClose={onClose}><form className="form-stack" onSubmit={async e=>{e.preventDefault();setError('');try{await act(()=>patch('/auth/users/'+user.id,{disabled_scopes:off}),'已更新開放的功能');onClose()}catch(x){setError(x.message)}}}><ErrorBox message={error}/>
  <ModuleFields off={off} setOff={setOff} viewer={user.role==='viewer'}/>
  <Notice>立即生效，也會限制這個帳號的 Telegram bot、Apple Pay 捷徑與存取權杖。已有的資料會保留，重新開放後就看得到。</Notice>
  <div className="modal-actions"><Button type="submit" className="yuzu">保存</Button></div></form></Modal>
}

function PersonalQuota({user,act,onClose}){
 const [calls,setCalls]=useState(user.ai_daily_calls??''),[usd,setUsd]=useState(user.ai_monthly_usd??''),[error,setError]=useState('')
 const blank=user.role==='admin'?'不限':'沿用預設值'
 return <Modal title={'AI 額度：'+user.username} onClose={onClose}><form className="form-stack" onSubmit={async e=>{e.preventDefault();setError('');try{await act(()=>patch('/auth/users/'+user.id,{ai_daily_calls:calls===''?null:Number(calls),ai_monthly_usd:usd===''?null:String(usd)}),'已更新 AI 額度');onClose()}catch(x){setError(x.message)}}}><ErrorBox message={error}/>
  <div className="form-grid"><Field label="24 小時互動呼叫" hint={'留空＝'+blank+'；0＝停用'}><input type="number" min="0" value={calls} placeholder={blank} onChange={e=>setCalls(e.target.value)}/></Field><Field label="每月付費上限（美元）" hint={'留空＝'+blank}><input type="number" min="0" step="0.01" value={usd} placeholder={blank} onChange={e=>setUsd(e.target.value)}/></Field></div>
  <div className="modal-actions"><Button type="submit" className="yuzu">保存</Button></div></form></Modal>
}

function TempPassword({value,onChange,username}){
 return <Field label="臨時密碼" hint="對方第一次登入時必須改成自己的密碼。請用安全管道告知。"><div className="input-row"><input value={value} onChange={e=>onChange(e.target.value)} autoComplete="off" required/><Button type="button" secondary onClick={()=>onChange(randomPassword())}>產生</Button><Button type="button" ghost aria-label="複製密碼" onClick={()=>navigator.clipboard?.writeText(value)}><Copy size={14}/></Button></div>{value&&!strongEnough(value,username)&&<small>至少 10 個字元且不可包含帳號名稱</small>}</Field>
}

function CreateUser({act,onClose}){
 const [form,setForm]=useState({username:'',display_name:'',role:'member',password:randomPassword()}),[error,setError]=useState('')
 return <Modal title="新增使用者" onClose={onClose}><form className="form-stack" onSubmit={async e=>{e.preventDefault();setError('');try{await act(()=>post('/auth/users',form),'已建立帳號');onClose()}catch(x){setError(x.message)}}}><ErrorBox message={error}/>
  <div className="form-grid"><Field label="帳號" hint="3–40 個英數字，可含 . _ -"><input value={form.username} onChange={e=>setForm({...form,username:e.target.value.toLowerCase()})} autoCapitalize="none" required/></Field><Field label="顯示名稱"><input value={form.display_name} onChange={e=>setForm({...form,display_name:e.target.value})}/></Field></div>
  <Field label="角色" hint="只有系統管理員能操作 AI 流程、模型、資料來源、外部 MCP 與帳號；看不到別人的記帳、選股、報告與提問。「只能查看」的帳號不能記帳、改自選股或使用 AI。每個人都可以設定自己的 Telegram bot。"><select value={form.role} onChange={e=>setForm({...form,role:e.target.value})}>{Object.entries(ROLE).map(([k,n])=><option key={k} value={k}>{n}</option>)}</select></Field>
  <TempPassword value={form.password} onChange={v=>setForm({...form,password:v})} username={form.username}/>
  <Notice>新帳號會自動建立預設記帳分類與四套策略範本；自選股、記帳與淨值從空白開始。</Notice>
  <div className="modal-actions"><Button type="submit" className="yuzu" disabled={!strongEnough(form.password,form.username)}>建立</Button></div></form></Modal>
}

function ResetPassword({user,act,onClose}){
 const [password,setPassword]=useState(randomPassword()),[error,setError]=useState('')
 return <Modal title={'重設密碼：'+user.username} onClose={onClose}><form className="form-stack" onSubmit={async e=>{e.preventDefault();setError('');try{await act(()=>post(`/auth/users/${user.id}/password`,{password}),'已重設密碼並登出該帳號所有裝置');onClose()}catch(x){setError(x.message)}}}><ErrorBox message={error}/>
  <TempPassword value={password} onChange={setPassword} username={user.username}/><Notice>重設後該帳號所有裝置會被登出，下次登入須變更密碼。存取權杖不受影響，必要時請對方自行撤銷。</Notice>
  <div className="modal-actions"><Button type="submit" className="yuzu" disabled={!strongEnough(password,user.username)}>重設</Button></div></form></Modal>
}

function DeleteUser({user,act,onClose}){
 const [confirm,setConfirm]=useState(''),[error,setError]=useState('')
 return <Modal title={'刪除帳號：'+user.username} onClose={onClose}><form className="form-stack" onSubmit={async e=>{e.preventDefault();setError('');try{await act(()=>del(`/auth/users/${user.id}?confirm=${encodeURIComponent(confirm)}`),'已刪除帳號與其資料');onClose()}catch(x){setError(x.message)}}}><ErrorBox message={error}/>
  <Notice>這會<strong>永久刪除</strong>此帳號的自選股、策略與選股紀錄、回測、模擬帳戶、條件監控、研究筆記、記帳交易、帳戶、分類、商家記憶、Webhook 金鑰、持股與淨值快照。無法復原；只想暫停使用請改用「停用」。</Notice>
  <Field label={`輸入帳號名稱「${user.username}」以確認`}><input value={confirm} onChange={e=>setConfirm(e.target.value)} autoComplete="off"/></Field>
  <div className="modal-actions"><Button type="submit" className="danger" disabled={confirm!==user.username}><Trash2 size={14}/>永久刪除</Button></div></form></Modal>
}
