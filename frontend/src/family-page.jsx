import React,{useContext,useState} from 'react'
import {Check as CheckIcon,Copy,HousePlus,Link2,LogOut,Share2,Trash2,Archive,ArchiveRestore} from 'lucide-react'
import {post,put,patch,del,dateTime} from './api'
import {Badge,Button,DataTable,Empty,ErrorBox,Field,Modal,Notice,Panel,Rights,Space,useLoad} from './components'
import {Heading} from './research-pages'

export const ROLE_NAME={owner:'擁有者',editor:'編輯者',contributor:'記帳者',viewer:'檢視者'}
const ROLE_HELP={owner:'全部，包含邀請與移除成員',editor:'記帳、修改所有交易、帳戶與預算',contributor:'記帳，只能改自己記的',viewer:'只能查看'}
const LINK=/join_[\w-]+/

// An invitation is opened as #join=…: keep it while signing in, and take it out of the address bar and history.
export function takeInvitation(){
 const token=location.hash.match(/^#join=(.+)$/)?.[1]
 if(!token)return false
 sessionStorage.setItem('invitation',decodeURIComponent(token));history.replaceState(null,'','#family');return true
}

// Which ledger the page shows. People without a shared ledger never see it.
export function SpaceBar({space,spaces,me,enter}){
 const open=spaces.filter(x=>!x.archived)
 if(!open.length)return null
 return <div className={'space-bar '+(space.personal?'':'shared')}><label><span>帳本</span><select value={space.id} onChange={e=>enter(e.target.value)}><option value={me.id}>個人</option>{open.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label><small>{space.personal?'只有你看得到':`共用帳本 · 你是${ROLE_NAME[space.role]}（${ROLE_HELP[space.role]}）`}</small></div>
}

export function JoinDialog({token,act,onDone}){
 const [state,setState]=useState({}),[busy,setBusy]=useState(false)
 React.useEffect(()=>{let live=true;post('/spaces/invites/preview',{token}).then(invite=>live&&setState({invite})).catch(e=>live&&setState({error:e.message}));return()=>{live=false}},[token])
 const {invite,error}=state
 async function join(){setBusy(true);try{const home=await act(()=>post('/spaces/invites/accept',{token}),`已加入「${invite.name}」`);onDone(home.id)}catch(e){setState({error:e.message})}finally{setBusy(false)}}
 return <Modal title="加入共用帳本" onClose={()=>onDone()}><div className="form-stack">
  <ErrorBox message={error}/>{!invite&&!error&&<p className="muted">讀取邀請…</p>}
  {invite&&<><p><strong>{invite.invited_by}</strong> 邀請你加入「<strong>{invite.name}</strong>」，角色是<strong>{ROLE_NAME[invite.role]}</strong>（{ROLE_HELP[invite.role]}）。</p><Notice>加入後，成員會看到你在這本帳記的內容和你的顯示名稱。<strong>你的個人帳本不會因此被看到</strong>；要讓家人看某個帳戶，必須由你自己到「記帳設定 → 帳戶」分享。</Notice>{invite.member&&<Notice>你已經是這本帳的成員。</Notice>}</>}
  <div className="modal-actions"><Button secondary onClick={()=>onDone()}>{invite&&!invite.member?'不加入':'關閉'}</Button>{invite&&!invite.member&&<Button busy={busy} onClick={join}><CheckIcon size={15}/>加入</Button>}</div></div></Modal>
}

export function Family(props){
 const can=useContext(Rights),write=can('ledger:write'),[name,setName]=useState(''),[code,setCode]=useState(''),[joining,setJoining]=useState(null)
 return <><Heading title="家庭共享" subtitle="和家人一起記一本帳。個人帳本永遠只有你自己看得到。"/>
  {props.spaces.map(x=><Household key={x.id} space={x} {...props}/>)}
  <div className="two-columns">{write&&<Panel title={props.spaces.length?'再建立一本':'建立共用帳本'} description="有自己的帳戶、分類與預算，和你的個人帳本分開。"><form className="form-stack padded" onSubmit={e=>{e.preventDefault();props.act(()=>post('/spaces',{name}),`已建立「${name}」`).then(()=>setName('')).catch(()=>{})}}><Field label="名稱"><input required maxLength={40} placeholder="例如 我們家" value={name} onChange={e=>setName(e.target.value)}/></Field><Button type="submit" busy={props.busy} disabled={!name.trim()}><HousePlus size={15}/>建立</Button></form></Panel>}
   <Panel title="用邀請連結加入" description="直接點連結即可；打不開時，把整個連結貼在這裡。"><form className="form-stack padded" onSubmit={e=>{e.preventDefault();setJoining(code.match(LINK)?.[0])}}><Field label="邀請連結"><input value={code} onChange={e=>setCode(e.target.value)} placeholder="https://…/#join=join_…"/></Field><Button type="submit" secondary disabled={!LINK.test(code)}><Link2 size={15}/>查看邀請</Button></form></Panel></div>
  {joining&&<JoinDialog token={joining} act={props.act} onDone={id=>{setJoining(null);setCode('');if(id){props.enter(id);props.go('ledger')}}}/>}
 </>
}

function Household({space,act,me,refresh,enter,go}){
 const owner=space.role==='owner',[inviting,setInviting]=useState(false),[editing,setEditing]=useState(false),[log,setLog]=useState(false),there=space.members.filter(m=>!m.left),path='/spaces/'+space.id
 const {data:invites}=useLoad(owner&&!space.archived?path+'/invites':null,refresh)
 const quiet=p=>p.catch(()=>{})
 // Open balances: the server says how much, the person decides.
 const end=(id,said)=>act(()=>del(`${path}/members/${id}`),said).catch(e=>{if(e.code==='unsettled'&&confirm(e.message))quiet(act(()=>del(`${path}/members/${id}?confirm=true`),said))})
 if(space.archived)return <Panel title={space.name} description="已封存：沒有人能使用，資料都還在。" action={<div className="row-actions"><Button secondary onClick={()=>quiet(act(()=>patch(path,{archived:false}),'已重新開啟'))}><ArchiveRestore size={14}/>重新開啟</Button><Button ghost onClick={()=>{const typed=prompt(`永久刪除「${space.name}」的所有帳戶、交易與紀錄，無法復原。請輸入名稱確認：`);if(typed!=null)quiet(act(()=>del(path+'?confirm='+encodeURIComponent(typed)),'已永久刪除'))}}><Trash2 size={14}/>永久刪除</Button></div>}/>
 return <Panel title={space.name} description={`${there.length} 位成員 · 你是${ROLE_NAME[space.role]}`} action={<div className="row-actions"><Button secondary onClick={()=>{enter(space.id);go('ledger')}}>打開這本帳</Button>{owner&&<Button onClick={()=>setInviting(true)}><Share2 size={14}/>邀請</Button>}</div>}>
  <DataTable rows={there.map(m=>({...m,id:m.user_id}))} columns={[{label:'成員',render:m=><span>{m.display_name}{m.id===me.id?'（你）':''}</span>},{label:'角色',render:m=>owner?<select aria-label={m.display_name+' 的角色'} value={m.role} onChange={e=>quiet(act(()=>patch(`${path}/members/${m.id}`,{role:e.target.value}),'角色已更新'))}>{Object.entries(ROLE_NAME).map(([k,n])=><option key={k} value={k}>{n}</option>)}</select>:ROLE_NAME[m.role]},{label:'可以做什麼',render:m=><small className="muted">{ROLE_HELP[m.role]}</small>},{label:'加入',render:m=>dateTime(m.joined_at).split(' ')[0]},
   {label:'',render:m=>m.id===me.id?<Button ghost onClick={()=>confirm(`離開「${space.name}」？你會立刻看不到這本帳；你記過的交易會留給其他成員，你分享過去的個人帳戶會自動收回。`)&&end(m.id,'已離開')}><LogOut size={14}/>離開</Button>:owner&&<Button ghost onClick={()=>confirm(`移除 ${m.display_name}？對方會立刻看不到這本帳，記過的交易會保留。`)&&end(m.id,'已移除')}>移除</Button>}]}/>
  {!!invites?.length&&<div className="padded"><strong className="small">還沒使用的邀請</strong>{invites.map(x=><div key={x.id} className="invite-row"><Badge>{ROLE_NAME[x.role]}</Badge><small className="muted">{dateTime(x.expires_at).slice(0,-3)} 前有效</small><Button ghost onClick={()=>quiet(act(()=>del(`${path}/invites/${x.id}`),'邀請已撤銷'))}>撤銷</Button></div>)}</div>}
  <details className="padded" onToggle={e=>setLog(e.currentTarget.open)}><summary>最近的活動</summary>{log&&<Activity path={path} refresh={refresh}/>}</details>
  {owner&&<div className="padded row-actions"><Button ghost onClick={()=>setEditing(true)}>改名稱</Button><Button ghost onClick={()=>confirm(`封存「${space.name}」？所有成員都不能再使用，資料會保留，擁有者可以重新開啟。`)&&quiet(act(()=>patch(path,{archived:true}),'已封存'))}><Archive size={14}/>封存</Button></div>}
  {inviting&&<Invite space={space} act={act} onClose={()=>setInviting(false)}/>}
  {editing&&<Rename space={space} act={act} onClose={()=>setEditing(false)}/>}
 </Panel>
}

function Activity({path,refresh}){
 const {data,error}=useLoad(path+'/events?limit=50',refresh)
 return <><ErrorBox message={error}/><DataTable rows={data||[]} empty={data?'還沒有活動。':'讀取中…'} columns={[{label:'時間',render:x=>dateTime(x.at).slice(0,-3)},{label:'誰',key:'actor'},{label:'做了什麼',key:'summary'}]}/></>
}

function Rename({space,act,onClose}){
 const [name,setName]=useState(space.name)
 return <Modal title="改名稱" onClose={onClose}><form className="form-stack" onSubmit={e=>{e.preventDefault();act(()=>patch('/spaces/'+space.id,{name}),'名稱已更新').then(onClose).catch(()=>{})}}><Field label="名稱"><input required maxLength={40} value={name} onChange={e=>setName(e.target.value)}/></Field><div className="modal-actions"><Button type="submit">保存</Button></div></form></Modal>
}

// A link to hand to somebody, and a warning when it would only open on this computer.
const LocalOnly=()=>/^(localhost|127\.|\[::1\])/.test(location.hostname)&&<Notice>你現在用 <code>{location.host}</code> 開啟，其他裝置打不開這個網址。請改用家人也連得到的網址開啟本頁再產生。</Notice>
export function ShareLink({title,link}){
 const [copied,setCopied]=useState(false)
 return <><code className="secret">{link}</code><LocalOnly/><div className="modal-actions">{navigator.share&&<Button secondary onClick={()=>navigator.share({title,url:link}).catch(()=>{})}><Share2 size={15}/>分享</Button>}<Button onClick={()=>navigator.clipboard?.writeText(link).then(()=>setCopied(true))}>{copied?<CheckIcon size={15}/>:<Copy size={15}/>}{copied?'已複製':'複製連結'}</Button></div></>
}

function Invite({space,act,onClose}){
 const [role,setRole]=useState('contributor'),[made,setMade]=useState(null),{data:site}=useLoad('/auth/status')
 return <Modal title={`邀請加入「${space.name}」`} onClose={onClose}><div className="form-stack">
  {!made?<><Field label="角色"><select value={role} onChange={e=>setRole(e.target.value)}>{Object.entries(ROLE_NAME).map(([k,n])=><option key={k} value={k}>{n}：{ROLE_HELP[k]}</option>)}</select></Field>{role==='owner'&&<Notice>擁有者可以移除任何人，包含你。通常選「編輯者」或「記帳者」就夠了。</Notice>}
   <Notice>連結 72 小時內有效、只能用一次。{!site||site.signup==='closed'?'對方要先有這個系統的帳號，由系統管理員在「使用者管理」建立。':'對方還沒有帳號時，可以用這個連結直接建立一個。'}</Notice><LocalOnly/>
   <div className="modal-actions"><Button onClick={()=>act(()=>post(`/spaces/${space.id}/invites`,{role}),'已產生邀請連結').then(setMade).catch(()=>{})}><Link2 size={15}/>產生連結</Button></div></>
  :<><p>把這個連結傳給對方（{ROLE_NAME[made.role]}）。<strong>關閉後就看不到了</strong>，需要時再產生新的。</p><ShareLink title={'加入 '+space.name} link={location.origin+'/#join='+made.token}/></>}</div></Modal>
}

// Who may look into one account. In the personal ledger: which households. In a household: which members see less, and one's own part.
export function AccountAccess({account,spaces,me,act,onClose}){
 const space=useContext(Space),can=useContext(Rights),path=`/ledger/accounts/${account.id}`
 const [given,setGiven]=useState(()=>Object.fromEntries((account.grants||[]).map(g=>[g.id,g.level]))),[percent,setPercent]=useState(account.my_percent??0),[error,setError]=useState('')
 const [kind,rows,usual,choices]=space.personal
  ?['space',spaces.filter(x=>!x.archived).map(x=>({id:x.id,name:x.name})),'none',[['none','不分享'],['balance','只看餘額'],['read','可以看交易']]]
  :['user',space.members.filter(m=>!m.left&&m.role!=='owner').map(m=>({id:m.user_id,name:m.display_name,role:m.role})),'full',[['full','依角色'],['read','可以看交易，不能改'],['balance','只看餘額'],['none','看不到這個帳戶']]]
 async function choose(id,level){setError('');try{await act(()=>put(path+'/grants',{kind,id,level}),'已更新');setGiven(x=>({...x,[id]:level}))}catch(e){setError(e.message)}}
 return <Modal title={account.name} onClose={onClose}><div className="form-stack"><ErrorBox message={error}/>
  {can('own')&&<>{space.personal?<Notice>分享後，那本帳的<strong>所有成員</strong>都看得到。帳戶和交易仍在你的個人帳本，任何人都不能修改，也不算進共用帳本的支出。</Notice>:<Notice>預設依成員的角色。在這裡限制後，對方看不到的交易不會出現在清單、圖表、搜尋、預算與活動紀錄，只會看到「另有未公開的支出」合計。擁有者一定看得到全部。</Notice>}
   {rows.length?rows.map(x=><Field key={x.id} label={x.name+(x.role?`（${ROLE_NAME[x.role]}）`:'')}><select value={given[x.id]||usual} onChange={e=>choose(x.id,e.target.value)}>{choices.map(([k,n])=><option key={k} value={k}>{n}</option>)}</select></Field>):<Empty title={space.personal?'還沒有共用帳本':'沒有可以限制的成員'}/>}</>}
  {!space.personal&&<form className="form-stack" onSubmit={e=>{e.preventDefault();setError('');act(()=>put(path+'/my-share',{percent:Number(percent)||0}),'持分已保存').then(onClose).catch(x=>setError(x.message))}}><Field label="我的持分（%）" hint="這個帳戶有多少算進你自己的淨值。預設 0，所有人合計不超過 100%。只影響你的個人總覽。"><input type="number" min="0" max="100" step="0.01" value={percent} onChange={e=>setPercent(e.target.value)}/></Field><div className="modal-actions"><Button type="submit">保存持分</Button></div></form>}
 </div></Modal>
}
