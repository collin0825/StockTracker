import React,{useState} from 'react'
import {Plus,RefreshCw} from 'lucide-react'
import {api,post,put,del} from './api'
import {when} from './ai-parts'
import {ask,Heading,Button,Field,Check,Badge,Empty,ErrorBox,Notice,Panel,Modal,DataTable,Tile,useLoad} from './components'

const BLANK={name:'',url:'',auth_header:'',secret:'',clear_secret:false,enabled:true,members_allowed:false,daily_calls:100}
// A third-party service, checked 2026-12: Streamable HTTP, no key, MIT-licensed source.
const PRESETS=[{name:'台股 TWSE（第三方）',url:'https://TW-Stock-MCP-Server.fastmcp.app/mcp',note:'第三方維護、免費、不需金鑰；資料來自證交所公開 API，非證交所官方服務。',
 // What the built-in tools cannot answer; ticked for you, active only after you save.
 suggested:['get_stock_valuation_ratios','get_company_dividend','get_company_monthly_revenue','get_company_income_statement','get_technical_indicators','get_industry_peers','get_stock_screener','get_etf_info','get_etf_holdings','get_margin_balance']}]

export function ExternalMcp(props){
 const {data,error}=useLoad('/mcp-servers',props.refresh),[edit,setEdit]=useState(null),[tools,setTools]=useState(null)
 return <><Heading note="接進其他服務的工具，讓 AI 財務顧問在內建資料不夠時查詢。"><Button className="yuzu" onClick={()=>setEdit(BLANK)}><Plus size={15}/>新增伺服器</Button></Heading>
  <ErrorBox message={error}/><Notice>外部服務會看到顧問查詢時填的條件（例如股票代號），看不到你的記帳與淨值。加入後請逐一勾選要開放的工具；對方若改了工具內容，會自動停用等你重新確認。</Notice>
  {data?.map(x=><Server key={x.id} row={x} props={props} onEdit={()=>setEdit({...BLANK,...Object.fromEntries(Object.keys(BLANK).filter(k=>k in x).map(k=>[k,x[k]])),id:x.id,secret_configured:x.secret_configured})} onTools={()=>setTools(x)}/>)}
  {data&&!data.length&&<Panel><Empty title="尚未連接外部 MCP" text="可以先從下面的範例開始，或貼上任何支援 Streamable HTTP 的 MCP 網址。"/></Panel>}
  {data&&PRESETS.filter(p=>!data.some(x=>x.url===p.url)).map(p=><Panel key={p.url} title={p.name} description={p.note} action={<Button secondary aria-label={'加入 '+p.name} onClick={()=>setEdit({...BLANK,name:p.name,url:p.url})}>加入</Button>}/>)}
  {edit&&<ServerForm initial={edit} act={props.act} onClose={()=>setEdit(null)} onCreated={setTools}/>}
  {tools&&<Tools row={tools} act={props.act} busy={props.busy} onClose={()=>setTools(null)}/>}
 </>
}

function Server({row,props,onEdit,onTools}){
 const on=row.tools.filter(t=>t.enabled).length,changed=row.tools.filter(t=>t.changed).length,{act,busy}=props
 return <Panel title={row.name} description={row.url+' · '+(row.secret_configured?'已設定金鑰':'沒有金鑰')} action={<Badge status={row.last_error?'error':row.enabled?'ok':''}>{row.last_error?'連線失敗':row.enabled?'已啟用':'已停用'}</Badge>}>
  <div className="card-body">{row.last_error&&<ErrorBox message={row.last_error}/>}{changed>0&&<Notice>{changed} 個已啟用的工具內容有變動，已自動停用，請重新確認。</Notice>}
   <div className="tiles four"><Tile label="開放的工具">{on}／{row.tools.length}</Tile><Tile label="24 小時呼叫">{row.calls_24h}／{row.daily_calls}</Tile><Tile label="誰可以用">{row.members_allowed?'所有使用者':'只有系統管理員'}</Tile><Tile label="上次連線">{when(row.last_check_at)}</Tile></div>
   <div className="row-actions"><Button secondary onClick={onTools} disabled={!row.tools.length}>選擇工具</Button><Button secondary busy={busy} onClick={()=>act(()=>post('/mcp-servers/'+row.id+'/discover'),'已重新讀取工具清單').catch(()=>{})}><RefreshCw size={14}/>重新連線</Button><Button ghost onClick={onEdit}>設定</Button><Button ghost onClick={async()=>await ask('移除「'+row.name+'」與它的呼叫紀錄？',{yes:'移除',danger:true})&&act(()=>del('/mcp-servers/'+row.id),'已移除').catch(()=>{})}>移除</Button></div></div>
 </Panel>
}

function ServerForm({initial,act,onClose,onCreated}){
 const {id,secret_configured,...start}=initial,[form,setForm]=useState(start),[error,setError]=useState(''),[busy,setBusy]=useState(false)
 const set=(k,v)=>setForm(x=>({...x,[k]:v}))
 async function save(e){e.preventDefault();setError('');setBusy(true);try{const body={...form,daily_calls:Number(form.daily_calls)};const row=await act(()=>id?put('/mcp-servers/'+id,body):post('/mcp-servers',body),id?'設定已保存':'已加入，請選擇要開放的工具');onClose();if(!id&&row.tools.length)onCreated(row)}catch(x){setError(x.message)}finally{setBusy(false)}}
 return <Modal title={id?'MCP 伺服器設定':'新增 MCP 伺服器'} onClose={onClose}><form className="form-stack" onSubmit={save}><ErrorBox message={error}/>
  <Field label="名稱"><input required maxLength={80} value={form.name} onChange={e=>set('name',e.target.value)}/></Field>
  <Field label="網址" hint="Streamable HTTP 端點，通常以 /mcp 結尾；內網主機需先在 .env 設定 MCP_EXTRA_HOSTS。"><input required type="url" value={form.url} onChange={e=>set('url',e.target.value)} placeholder="https://example.com/mcp"/></Field>
  <Field label="金鑰（選填）" hint={secret_configured?'已設定；留空沿用。改了網址就必須重新輸入。':'對方提供的 API key 或 token，加密保存。'}><input type="password" autoComplete="new-password" value={form.secret} onChange={e=>set('secret',e.target.value)}/></Field>
  <Field label="金鑰標頭（選填）" hint="留空使用 Authorization: Bearer；有些服務要求 X-API-Key 之類的標頭。"><input value={form.auth_header} onChange={e=>set('auth_header',e.target.value)} placeholder="Authorization"/></Field>
  <Field label="24 小時呼叫上限"><input type="number" min="1" max="5000" required value={form.daily_calls} onChange={e=>set('daily_calls',e.target.value)}/></Field>
  {secret_configured&&<Check checked={form.clear_secret} onChange={e=>set('clear_secret',e.target.checked)}>刪除已保存的金鑰</Check>}
  <Check checked={form.enabled} onChange={e=>set('enabled',e.target.checked)}>啟用</Check>
  <Check checked={form.members_allowed} onChange={e=>set('members_allowed',e.target.checked)}>一般使用者的顧問也可以使用</Check>
  <div className="modal-actions"><Button type="submit" className="yuzu" busy={busy}>{id?'保存':'連線並加入'}</Button></div></form></Modal>
}

function Tools({row,act,busy,onClose}){
 const enabled=row.tools.filter(t=>t.enabled).map(t=>t.name),names=new Set(row.tools.map(t=>t.name))
 const suggested=enabled.length||row.tools.some(t=>t.changed)?[]:(PRESETS.find(p=>p.url===row.url)?.suggested||[]).filter(n=>names.has(n))
 const [chosen,setChosen]=useState(enabled.length?enabled:suggested),[first]=useState(new Set(chosen)),[filter,setFilter]=useState(''),[trial,setTrial]=useState(null),[error,setError]=useState('')
 const toggle=(name,on)=>setChosen(on?[...chosen,name]:chosen.filter(x=>x!==name))
 const save=()=>act(()=>put('/mcp-servers/'+row.id+'/tools',{enabled:chosen}),'已更新開放的工具')
 const words=filter.toLowerCase().split(/\s+/).filter(Boolean),found=row.tools.filter(t=>words.every(w=>(t.name+' '+t.title+' '+t.description).toLowerCase().includes(w))).sort((a,b)=>first.has(b.name)-first.has(a.name)),shown=found.slice(0,30)
 return <Modal title={row.name+' · 工具'} onClose={onClose}><div className="form-stack"><ErrorBox message={error}/><p className="small muted">只開放真正需要的查詢工具；全站合計最多 15 個，太多會讓模型選錯。{suggested.length>0&&'已先勾選內建工具做不到的幾項，確認後按保存才會生效。'}</p>
  <div className="input-row"><input aria-label="搜尋工具" value={filter} onChange={e=>setFilter(e.target.value)} placeholder={'搜尋 '+row.tools.length+' 個工具，例如 股利'}/><Button className="yuzu" busy={busy} onClick={()=>{setError('');save().then(onClose).catch(e=>setError(e.message))}}>保存 {chosen.length} 個</Button></div>
  {trial&&<Trial row={row} trial={trial} setTrial={setTrial} chosen={chosen} save={save} setError={setError}/>}
  <DataTable rows={shown.map(t=>({...t,id:t.name}))} empty="沒有符合的工具。" columns={[{label:'開放',render:t=><Check aria-label={'開放 '+t.name} checked={chosen.includes(t.name)} onChange={e=>toggle(t.name,e.target.checked)}/>},{label:'工具',render:t=><div><strong className="tool-name">{t.name}</strong> {t.changed&&<Badge status="failed">內容已變動</Badge>} {!t.read_only&&<Badge>未標示唯讀</Badge>}<small className="block muted">{t.description.slice(0,110)}{t.description.length>110?'…':''}</small></div>},{label:'',render:t=><Button ghost onClick={()=>setTrial({tool:t.name,args:JSON.stringify(Object.fromEntries((t.schema.required||[]).map(k=>[k,''])))})}>試用</Button>}]}/>
  {found.length>shown.length&&<p className="small muted">另有 {found.length-shown.length} 個，請用搜尋縮小範圍。</p>}</div></Modal>
}

function Trial({row,trial,setTrial,chosen,save,setError}){
 const [output,setOutput]=useState(''),[busy,setBusy]=useState(false)
 async function run(){setBusy(true);setError('');setOutput('');try{await save();setOutput((await api('/mcp-servers/'+row.id+'/call',{method:'POST',body:JSON.stringify({tool:trial.tool,arguments_json:trial.args})})).text)}catch(e){setError(e.message)}finally{setBusy(false)}}
 return <Panel title={'試用 '+trial.tool}><div className="form-stack"><Field label="參數（JSON）"><input className="tool-name" value={trial.args} onChange={e=>setTrial({...trial,args:e.target.value})}/></Field><Button secondary busy={busy} disabled={!chosen.includes(trial.tool)} onClick={run}>{chosen.includes(trial.tool)?'保存勾選並呼叫一次':'請先勾選這個工具'}</Button>{output&&<pre>{output}</pre>}</div></Panel>
}
