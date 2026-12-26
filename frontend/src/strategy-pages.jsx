// 台股研究：strategies as versioned rules, what they find among all stocks, and how that turned out.
import React,{useEffect,useRef,useState} from 'react'
import {ArrowRight,Copy,Download,FlaskConical,Pencil,Play,Plus,RefreshCw,Sparkles,X} from 'lucide-react'
import {News} from './research-pages'
import {api,dateTime,fetchBlob,fmt,pct,post,put,stockName,waitJob} from './api'
import {Badge,Button,Can,Chart,Check,DataTable,Empty,ErrorBox,Field,FirstOf,Heading,Item,Loading,Modal,Move,Notice,Panel,Stat,Tile,useLoad} from './components'
import {RoutingFields} from './routing-fields'

const labels={candidate:'研究候選',watch:'觀察',skip:'未達條件',excluded:'資料或大盤門檻排除',insufficient:'必要因子不足'}
const Status=({row})=><span className={'badge '+(row.status==='candidate'?'ok':['excluded','insufficient'].includes(row.status)?'warn':'')}>{labels[row.status]}</span>
const numFields=[['fast','短均線',2,120],['slow','長均線',3,250],['breakout_days','突破回看日數',5,120],['min_bars','最低歷史筆數',60,600],['min_turnover','最低官方成交額 TWD',0,1e12],['min_score','最低加權分數',0,100],['top_n','追蹤前幾名',1,100],['stop_pct','參考停損 %',.1,50],['target_pct','參考目標 %',.1,200],['hold_days','最長持有交易日',1,120],['capital','研究資金 TWD',1000,1e10],['risk_pct','每次風險預算 %',.1,10],['max_position_pct','單股資金上限 %',.1,100],['lot_size','交易單位（股）',1,1000]]
const OPS={gte:'≥',gt:'>',lte:'≤',lt:'<',between:'介於'},RANGE={all:'上市櫃普通股',watchlist:'我的自選普通股',industry:'指定產業'}
const wanted=f=>f.op==='between'?`${f.threshold}～${f.upper}`:`${OPS[f.op]} ${f.threshold}`

// ---------- 策略管理 ----------

/** What a version looks for, in a few words. */
function Rules({spec,catalog}){
 return <><div className="factors">{spec.factors.map(f=><Badge key={f.factor}>{catalog?.items.find(i=>i.id===f.factor)?.label||f.factor} {wanted(f)}（{f.weight}%）</Badge>)}</div>
  <p className="small muted">{spec.universe==='industry'?spec.industries.join('、')||RANGE.industry:RANGE[spec.universe]} · {spec.mode==='all'?'全部條件成立':'任一條件成立'} · 最低 {spec.min_score} 分 · 追蹤前 {spec.top_n} 名 · 參考停損 {spec.stop_pct}%／目標 {spec.target_pct}% · 最長持有 {spec.hold_days} 日</p></>
}
function Editor({item,catalog,onSave,onClose,busy}){
 const [form,setForm]=useState(structuredClone(item)),[error,setError]=useState(''),place=useRef(null)
 useEffect(()=>{place.current.scrollIntoView({block:'start'});place.current.querySelector('input').focus({preventScroll:true})},[])
 const set=(k,v)=>setForm(x=>({...x,[k]:v})),spec=form.spec,s=(k,v)=>setForm(x=>({...x,spec:{...x.spec,[k]:v}})),f=(i,k,v)=>s('factors',spec.factors.map((x,n)=>n===i?{...x,[k]:v}:x))
 const weight=spec.factors.reduce((n,x)=>n+Number(x.weight||0),0),whole=Math.abs(weight-100)<.01
 function add(){const free=catalog?.items.find(x=>!spec.factors.some(f=>f.factor===x.id));if(free)s('factors',[...spec.factors,{factor:free.id,op:'gte',threshold:0,upper:null,weight:1,required:true}])}
 return <div ref={place} className="scroll-target"><Panel title={item.id?`編輯策略：${item.name}`:'新增策略'} description={item.id?`儲存後會變成 v${item.version+1}；之前的選股和回測保留原來的條件。`:undefined} action={<Button ghost onClick={onClose}><X size={15}/>關閉</Button>}>
  <form className="form-stack" onSubmit={async e=>{e.preventDefault();setError('');try{await onSave({name:form.name,description:form.description||'',enabled:form.enabled,spec,expected_version:item.id?item.version:null},item.id)}catch(e){setError(e.message)}}}>
   <div className="form-grid three"><Field label="策略名稱"><input required maxLength={100} value={form.name} onChange={e=>set('name',e.target.value)}/></Field><Field label="股票範圍"><select value={spec.universe} onChange={e=>s('universe',e.target.value)}>{Object.entries(RANGE).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></Field><Field label="條件組合"><select value={spec.mode} onChange={e=>s('mode',e.target.value)}><option value="all">全部條件都要成立</option><option value="any">任一條件成立就可以</option></select></Field></div>
   {spec.universe==='industry'&&<Field label="產業名稱" hint="用逗號分開，要和官方分類的名稱一樣。"><input value={spec.industries.join(',')} onChange={e=>s('industries',e.target.value.split(',').map(x=>x.trim()).filter(Boolean))}/></Field>}
   <Field label="策略說明"><textarea rows={2} value={form.description||''} onChange={e=>set('description',e.target.value)}/></Field>
   <div className="strategy-rules">{spec.factors.map((rule,i)=><fieldset className="strategy-rule" key={i}><legend className="sr-only">因子 {i+1}</legend>
     <Field label={'因子 '+(i+1)}><select value={rule.factor} onChange={e=>f(i,'factor',e.target.value)}>{catalog?.items.map(x=><option key={x.id} value={x.id}>{x.group} · {x.label}</option>)}</select></Field>
     <Field label="比較"><select value={rule.op} onChange={e=>f(i,'op',e.target.value)}>{Object.entries(OPS).map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></Field>
     <Field label={rule.op==='between'?'下限':'門檻'}><input type="number" step="any" required value={rule.threshold} onChange={e=>f(i,'threshold',+e.target.value)}/></Field>
     {rule.op==='between'&&<Field label="上限"><input type="number" step="any" required value={rule.upper??''} onChange={e=>f(i,'upper',+e.target.value)}/></Field>}
     <Field label="權重 %"><input type="number" min=".01" max="100" step=".01" required value={rule.weight} onChange={e=>f(i,'weight',+e.target.value)}/></Field>
     <div className="rule-foot"><Check checked={rule.required} onChange={e=>f(i,'required',e.target.checked)}>缺這項資料就不入選</Check><Button type="button" ghost disabled={spec.factors.length===1} onClick={()=>s('factors',spec.factors.filter((_,n)=>n!==i))}>移除</Button></div></fieldset>)}</div>
   <div className="rule-sum"><Button type="button" secondary disabled={spec.factors.length>=Math.min(15,catalog?.items.length||15)} onClick={add}><Plus size={15}/>新增因子</Button><span className={'badge '+(whole?'ok':'warn')}>權重合計 {fmt(weight,Number.isInteger(weight)?0:2)} / 100{whole?' ✓':'，要剛好 100'}</span></div>
   <details><summary>歷史、評分與風險參數</summary><div className="form-grid three">{numFields.map(([k,label,min,max])=><Field label={label} key={k}><input type="number" step="any" required min={min} max={max} value={spec[k]} onChange={e=>s(k,+e.target.value)}/></Field>)}</div><Check checked={spec.market_filter} onChange={e=>s('market_filter',e.target.checked)}>大盤要在 20 日均線以上才選股</Check></details>
   <Check checked={form.enabled} onChange={e=>set('enabled',e.target.checked)}>啟用，每天選股時一起跑</Check><small className="muted">分數是條件的加權結果，不是勝率；停損和目標是用原始價格算的參考。</small><ErrorBox message={error}/>
   <div className="modal-actions"><Button type="button" secondary onClick={onClose}>取消</Button><Button className="yuzu" busy={busy} disabled={!whole}>{item.id?'儲存為新版本':'儲存策略'}</Button></div></form></Panel></div>
}

// Administrators may try another model for one draft; everyone else uses the model set for the site.
function Draft({providers,onResult,props}){
 const admin=props.me?.role==='admin',{data:quota}=useLoad('/ai/quota',props.refresh),ready=admin||quota?.model_ready,calls=quota?.daily_calls
 const [prompt,setPrompt]=useState('只看自選股，放量突破，停損8%，停利16%，持有20日'),[useLLM,setLLM]=useState(false),[route,setRoute]=useState({llm_mode:'local_only'}),[error,setError]=useState(''),[note,setNote]=useState('')
 useEffect(()=>{if(providers?.length)setRoute(x=>({...x,local_provider_id:x.local_provider_id||providers.find(p=>p.kind==='ollama')?.id||'',cloud_provider_id:x.cloud_provider_id||providers.find(p=>p.kind==='gemini')?.id||''}))},[providers])
 async function load(job){const r=await waitJob(job);setNote(r.note);onResult(r.strategy)}
 return <Panel title="用一句話寫策略" description={'不用 AI 時只看得懂固定的說法，也不算額度。'+(calls&&calls.limit!=null?`AI 今天還可以用 ${Math.max(0,calls.limit-calls.used)}／${calls.limit} 次。`:'')}><div className="form-stack"><textarea aria-label="策略需求" rows={2} maxLength={2000} value={prompt} onChange={e=>setPrompt(e.target.value)}/>{useLLM&&admin&&<RoutingFields form={{config:route}} set={(_,v)=>setRoute(v)} providers={providers||[]}/>}
  <div className="rule-sum"><Check checked={useLLM} disabled={!ready} onChange={e=>setLLM(e.target.checked)}>{ready?'用 AI 模型寫':'用 AI 模型寫（還沒有設定模型）'}</Check><div className="row-actions">{sessionStorage.getItem('strategy_draft_job')&&<Button ghost disabled={props.busy} onClick={()=>props.act(()=>load({id:sessionStorage.getItem('strategy_draft_job')}),'草稿已載入').catch(e=>setError(e.message))}>看上次的草稿</Button>}
   <Button busy={props.busy} disabled={!prompt.trim()} onClick={()=>{setError('');props.act(async()=>{const job=await post('/strategy-drafts',{prompt,use_llm:useLLM,route:useLLM&&admin?route:null});sessionStorage.setItem('strategy_draft_job',job.id);await load(job)},'草稿已產生，請檢查後儲存').catch(e=>setError(e.message))}}><Sparkles size={15}/>產生草稿</Button></div></div>{note&&<Notice>{note}</Notice>}<ErrorBox message={error}/></div></Panel>
}

function Compare({strategies,props,onClose}){
 const stocks=props.instruments.filter(x=>x.kind==='stock'&&['TWSE','TPEX'].includes(x.market))
 const [ids,setIds]=useState(strategies.slice(0,2).map(x=>x.id)),[iid,setIid]=useState(stocks.some(x=>x.id===props.selected)?props.selected:''),[allow,setAllow]=useState(false),[error,setError]=useState(''),[results,setResults]=useState([]),[active,setActive]=useState(0),[start,setStart]=useState(''),[end,setEnd]=useState('')
 const one=results[active],called=x=>(strategies.find(s=>s.id===x.params.strategy_id)?.name||'策略')+' v'+x.params.strategy_version,later=x=>x.result.validation?.segments.out_of_sample.metrics?.total_return
 async function run(){const rows=[];for(const sid of ids){const r=await waitJob(await post('/strategies/'+sid+'/backtests',{instrument_id:iid,start:start||null,end:end||null,allow_unverified_events:allow}));rows.push(await api('/backtests/'+r.backtest_id));setResults([...rows])}setActive(0)}
 return <Modal title="用同一檔股票比較策略" className="big" onClose={onClose}><div className="form-stack"><div className="form-grid three"><Field label="普通股"><select value={iid} onChange={e=>setIid(e.target.value)}><option value="">選擇股票</option>{stocks.map(x=><option key={x.id} value={x.id}>{x.code} {x.name}</option>)}</select></Field><Field label="開始日期"><input type="date" value={start} onChange={e=>setStart(e.target.value)}/></Field><Field label="結束日期"><input type="date" value={end} onChange={e=>setEnd(e.target.value)}/></Field></div>
  <div className="check-list">{strategies.map(x=><Check key={x.id} checked={ids.includes(x.id)} onChange={e=>setIds(e.target.checked?[...ids,x.id]:ids.filter(id=>id!==x.id))}>{x.name} · v{x.version}</Check>)}</div><Check checked={allow} onChange={e=>setAllow(e.target.checked)}>公司事件還沒驗證也先試算</Check>
  <small className="muted">前 70% 的時間用來觀察，後 30% 是樣本外。財報只用當時已經知道的；停損和停利在收盤確認，隔天開盤成交。</small>
  <Button className="yuzu" busy={props.busy} disabled={!iid||!ids.length} onClick={()=>{setError('');props.act(run,'回測比較已保存').catch(e=>setError(e.message))}}>執行並儲存</Button><ErrorBox message={error}/>
  {one&&<><DataTable rows={results} chosen={x=>x===one} card={x=>({onClick:()=>setActive(results.indexOf(x)),title:called(x),sub:<>樣本外 <Move value={later(x)}/> · 最大回撤 <Move value={x.result.metrics.max_drawdown}/> · 成本 {fmt(x.result.metrics.costs)}</>,value:<Move value={x.result.metrics.total_return}/>})} columns={[{label:'策略',render:x=><button type="button" className="text-button" aria-pressed={x===one} onClick={()=>setActive(results.indexOf(x))}>{called(x)}</button>},{label:'報酬',at:'num',render:x=><Move value={x.result.metrics.total_return}/>},{label:'最大回撤',at:'num',render:x=><Move value={x.result.metrics.max_drawdown}/>},{label:'成本',at:'num',render:x=>fmt(x.result.metrics.costs)},{label:'樣本外報酬',at:'num',render:x=><Move value={later(x)}/>}]}/><Chart curve={one.result.equity} height={230}/><details><summary>限制、驗證與成交明細</summary><pre>{JSON.stringify({warnings:one.result.warnings,validation:one.result.validation,fills:one.result.fills},null,2)}</pre></details></>}</div></Modal>
}

export function Strategies(props){
 const {data:rows,error}=useLoad('/strategies',props.refresh),{data:catalog}=useLoad('/strategies/factors'),{data:providers}=useLoad(props.me?.role==='admin'?'/llm/providers':null,props.refresh)
 const [edit,setEdit]=useState(null),[versions,setVersions]=useState(null),[compare,setCompare]=useState(false),open=x=>setEdit({item:x,key:Date.now()}),blank=x=>({...structuredClone(x),id:undefined,enabled:false})
 async function save(data,id){await props.act(async()=>{await(id?put('/strategies/'+id,data):post('/strategies',data));setEdit(null)},'策略已儲存')}
 return <><Heading>{!!rows?.length&&<><Button needs="research:write" secondary onClick={()=>setCompare(true)}><FlaskConical size={15}/>回測比較</Button><Button needs="research:write" className={edit?'':'yuzu'} onClick={()=>open({...blank(rows[0]),name:'我的新策略',description:''})}><Plus size={15}/>新增策略</Button></>}</Heading><ErrorBox message={error}/>
  {!rows?error?null:<Panel><Loading lines={5}/></Panel>:rows.length?<div className="strategy-grid">{rows.map(x=><Panel key={x.id} title={x.name} description={`v${x.version}${x.description?' · '+x.description:''}`} action={<Badge status={x.enabled?'ok':''}>{x.enabled?'已啟用':'已停用'}</Badge>}><div className="strategy-card"><Rules spec={x.spec} catalog={catalog}/><div className="row-actions"><Button needs="research:write" secondary onClick={()=>open(x)}><Pencil size={14}/>編輯條件</Button><Button needs="research:write" ghost onClick={()=>open({...blank(x),name:x.name+'・副本'})}><Copy size={14}/>複製</Button><Button ghost onClick={()=>api('/strategies/'+x.id+'/versions').then(rows=>setVersions({name:x.name,rows})).catch(e=>props.act(()=>{throw e}).catch(()=>{}))}>版本紀錄</Button><Button ghost onClick={()=>{sessionStorage.setItem('active_strategy',x.id);props.go('research/screener')}}>去選股 <ArrowRight size={14}/></Button></div></div></Panel>)}</div>:<Panel><Empty title="還沒有策略"/></Panel>}
  {edit&&<Editor key={edit.key} item={edit.item} catalog={catalog} onSave={save} busy={props.busy} onClose={()=>setEdit(null)}/>}
  <Can needs="ai:use"><Can needs="research:write"><Draft providers={providers} props={props} onResult={open}/></Can></Can>
  {versions&&<Modal title={versions.name+'的版本'} className="big" onClose={()=>setVersions(null)}><div className="versions">{versions.rows.map((v,i)=><section key={v.id}><h3>v{v.version}{i===0&&<Badge status="ok">目前</Badge>}<small className="muted">{dateTime(v.created_at)}</small></h3><Rules spec={v.snapshot.spec||v.snapshot} catalog={catalog}/><details><summary>完整參數</summary><pre>{JSON.stringify(v.snapshot,null,2)}</pre></details></section>)}</div></Modal>}
  {compare&&<Compare strategies={rows||[]} props={props} onClose={()=>setCompare(false)}/>}</>
}

// ---------- 條件選股 ----------

const reason=r=>r.guard_reasons.join('；')||r.missing.join('；')||r.reasons.join('、')||'未達門檻'
function ResearchCard({row,onClose,props}){
 const risk=row.risk,compared=x=>x.op==='between'?`${x.threshold}～${x.upper}`:`${OPS[x.op]} ${x.threshold}`,state=x=>({pass:'通過',fail:'未通過',missing:'缺資料'})[x.status]||x.status
 return <Modal title={row.instrument.code+' '+row.instrument.name} className="big" onClose={onClose}><div className="card-body">
  <div className="tiles four"><Tile label="加權分數">{fmt(row.score,1)}</Tile><Tile label="資料覆蓋">{row.coverage_pct}%</Tile><Tile label="收盤">{fmt(row.close,2)}</Tile><Tile label="收盤日期">{row.date||'—'}</Tile></div>
  <p><Status row={row}/>　{row.guard_reasons.join('；')||row.missing.join('；')||'資料門檻都通過'}</p>{row.quality_notes?.length>0&&<Notice>{row.quality_notes.join('；')}</Notice>}
  <DataTable rows={row.checks} card={x=>({title:<>{x.label}<Badge>{state(x)}</Badge></>,sub:`條件 ${compared(x)} · 權重 ${x.weight}%，得 ${x.contribution} 分`,value:fmt(x.value,2)})} columns={[{label:'因子',key:'label'},{label:'實際值',at:'num',render:x=>fmt(x.value,3)},{label:'條件',at:'num',render:compared},{label:'權重',at:'num',render:x=>x.weight+'%'},{label:'得分',at:'num',key:'contribution'},{label:'狀態',render:state}]}/>
  {risk&&<><h3>風險參考</h3><div className="tiles four"><Tile label="收盤參考">{fmt(risk.reference_price,2)}</Tile><Tile label="停損參考">{fmt(risk.stop_reference,2)}</Tile><Tile label="目標參考">{fmt(risk.target_reference,2)}</Tile><Tile label="風報比">{risk.reward_risk}</Tile></div><p className="small muted">單股上限 {fmt(risk.max_quantity)} 股，風險預算 NT$ {fmt(risk.risk_budget_twd)}。{risk.invalidation} {risk.basis}</p></>}
  <h3>為什麼現在關注</h3>{row.why_now.length?<News items={row.why_now}/>:<p className="muted small">最近沒有提到這檔股票的消息。</p>}
  <details><summary>完整來源、策略因子與資料品質</summary><pre>{JSON.stringify(row,null,2)}</pre></details>
  <div className="modal-actions"><Button onClick={()=>{props.setSelected(row.instrument.id);props.go('research/stock');onClose()}}>開啟個股 K 線</Button></div></div></Modal>
}
export function StrategyScreener(props){
 const {data:strategies,error}=useLoad('/strategies',props.refresh),[sid,setSid]=useState(sessionStorage.getItem('active_strategy')||''),[run,setRun]=useState(null),[query,setQuery]=useState(''),[status,setStatus]=useState('candidate'),[page,setPage]=useState(0),[card,setCard]=useState(null),[err,setErr]=useState(''),{data:latest}=useLoad(sid?null:'/screening-runs?limit=1')
 // The one last looked at, else the one that ran last.
 const chosen=!sid&&!latest?undefined:strategies?.find(x=>x.id===(sid||latest[0]?.strategy_id))||strategies?.find(x=>x.enabled)||strategies?.[0],id=chosen?.id,{data:history}=useLoad(id?'/screening-runs?strategy_id='+encodeURIComponent(id):null,props.refresh)
 const show=rid=>api('/screening-runs/'+rid).then(setRun).catch(e=>setErr(e.message))
 useEffect(()=>{setRun(null);setPage(0);if(sid)sessionStorage.setItem('active_strategy',sid)},[id])
 useEffect(()=>{if(history?.length&&history[0].strategy_id===id)show(history[0].id)},[history])
 const sum=run?.result.summary,counts=sum?.status_counts||{},all=run?.result.rows||[],rows=all.filter(r=>(!status||r.status===status)&&(r.instrument.code+r.instrument.name+r.industry).includes(query.trim())),pages=Math.max(1,Math.ceil(rows.length/50)),gaps=Object.entries(sum?.market_missing_dates||{}).filter(([,d])=>d.length)
 async function execute(){setErr('');try{await props.act(async()=>{const done=await waitJob(await post('/strategies/'+id+'/runs',{}));setRun(await api('/screening-runs/'+done.run_id));setPage(0)},'選股結果已保存')}catch(e){setErr(e.message)}}
 async function csv(){try{const url=URL.createObjectURL(await fetchBlob('/screening-runs/'+run.id+'/export')),a=document.createElement('a');a.href=url;a.download='screen-'+run.as_of+'.csv';a.click();URL.revokeObjectURL(url)}catch(e){setErr(e.message)}}
 const line=r=>({onClick:()=>setCard(r),title:<>{r.rank}. {r.instrument.code} {r.instrument.name}<Status row={r}/></>,sub:<>{r.industry} · {reason(r)}</>,value:fmt(r.score,1)+' 分',side:`收 ${fmt(r.close,2)} · 覆蓋 ${r.coverage_pct}%`})
 return <><Panel className="bar-card"><Field label="策略"><select value={id||''} onChange={e=>setSid(e.target.value)}>{strategies?.map(x=><option key={x.id} value={x.id}>{x.name} · v{x.version}{x.enabled?'':'（停用）'}</option>)}</select></Field><Field label="選股紀錄"><select value={run?.id||''} disabled={!history?.length} onChange={e=>show(e.target.value)}>{!history?.length&&<option value="">還沒有紀錄</option>}{history?.map(x=><option key={x.id} value={x.id}>{x.as_of} · v{x.version} · {dateTime(x.created_at)}</option>)}</select></Field>
   <div className="row-actions"><Button ghost onClick={()=>props.go('research/strategies')}>管理策略</Button>{run&&<Button secondary onClick={csv}><Download size={15}/>匯出 CSV</Button>}<Button needs="research:write" className="yuzu" disabled={!chosen?.enabled} busy={props.busy} onClick={execute}><Play size={15}/>執行選股</Button></div></Panel><ErrorBox message={error||err}/>
  {run?<><div className="stats-row"><Stat label="研究範圍" value={fmt(sum.universe)+' 檔'}/><Stat label="符合條件" value={fmt(sum.matched)+' 檔'} detail={`新增 ${run.result.diff?.added.length||0}、退出 ${run.result.diff?.removed.length||0}`}/><Stat label="資料或大盤門檻排除" value={fmt(counts.excluded||0)+' 檔'}/><Stat label="必要因子不足" value={fmt(counts.insufficient||0)+' 檔'}/></div>
   {!!gaps.length&&<Notice>這幾天缺少全市場行情：{gaps.map(([m,d])=>(m==='TWSE'?'上市':'上櫃')+' '+d.join('、')).join('；')}。指標只用已經有的日線計算。</Notice>}
   <Panel title={`選股結果 · ${run.as_of}`} description="點股票看分數怎麼來、停損和目標。" action={<div className="panel-tools"><input aria-label="搜尋選股結果" placeholder="股號、名稱或產業" value={query} onChange={e=>{setQuery(e.target.value);setPage(0)}}/><select aria-label="選股狀態" value={status} onChange={e=>{setStatus(e.target.value);setPage(0)}}><option value="">全部狀態（{all.length}）</option>{Object.entries(labels).map(([k,v])=><option key={k} value={k}>{v}（{counts[k]||0}）</option>)}</select></div>}>
    <DataTable rows={rows.slice(page*50,(page+1)*50)} empty="沒有符合的股票" card={line} columns={[{label:'排名',key:'rank'},{label:'標的',render:r=><button type="button" className="stock-link" onClick={()=>setCard(r)}><strong>{r.instrument.code}</strong><span>{r.instrument.name}<small className="block muted">{r.industry}</small></span></button>},{label:'分數／覆蓋',at:'num',render:r=><><strong>{fmt(r.score,1)}</strong> / {r.coverage_pct}%</>},{label:'收盤',at:'num',render:r=>fmt(r.close,2)},{label:'狀態',render:r=><Status row={r}/>},{label:'理由',render:r=><span className="small">{reason(r)}</span>},{label:'資料日',at:'nowrap',key:'date'}]}/>
    {pages>1&&<div className="panel-bottom"><Button ghost disabled={page===0} onClick={()=>setPage(page-1)}>上一頁</Button><span>第 {page+1} 頁，共 {pages} 頁（{rows.length} 檔）</span><Button ghost disabled={page+1>=pages} onClick={()=>setPage(page+1)}>下一頁</Button></div>}</Panel>
   <details className="disclosure"><summary>怎麼算的，以及這次用的條件</summary><div className="padded"><ul className="plain-list">{run.result.methodology.map(x=><li key={x}>{x}</li>)}</ul><pre className="small">{JSON.stringify({strategy:run.snapshot,diff:run.result.diff},null,2)}</pre></div></details></>
   :!strategies||!id&&strategies.length||id&&!history||history?.length?<Panel><Loading lines={5}/></Panel>:<Panel><Empty title="這個策略還沒有選股結果" text={<Can needs="research:write" otherwise="有結果時會顯示在這裡。">{chosen?.enabled===false?'策略目前停用，啟用後才能選股。':'執行選股後，會保存每檔的分數、理由和當時的條件。'}</Can>}/></Panel>}
  {card&&<ResearchCard row={card} onClose={()=>setCard(null)} props={props}/>}</>
}

// ---------- 策略成績單 ----------

const WATCHED={'US:SPY':'標普 500（SPY）','US:QQQ':'那斯達克 100（QQQ）','US:SMH':'半導體 ETF（SMH）','US:TSM':'台積電 ADR（TSM）','US:NVDA':'輝達（NVDA）','TWSE:TAIEX':'加權指數'},FRESH={stale:'資料較舊',missing:'還沒有資料'},SERIES={DGS10:'美國 10 年期公債殖利率（%）',DGS2:'美國 2 年期公債殖利率（%）',DEXTAUS:'1 美元兌新台幣',DCOILWTICO:'西德州原油（美元／桶）'}
export function StrategyScorecard(props){
 const {data:card,error}=useLoad('/strategy-scorecard',props.refresh),{data:signals}=useLoad('/strategy-signals',props.refresh),{data:strategies}=useLoad('/strategies',props.refresh),{data:context}=useLoad('/preopen-context',props.refresh),admin=props.me?.role==='admin'
 const name=x=>(strategies?.find(s=>s.id===x.strategy_id)?.name||x.strategy_id)+' v'+x.version,win=x=>x.sample_status==='sufficient'?pct(x.win_rate):<Badge status="pending">不到 30 筆</Badge>
 const later=x=>x.outcomes.length?x.outcomes.map(o=><span key={o.horizon} className="nowrap">T+{o.horizon} {o.status==='evaluated'?<Move value={o.result.net_return}/>:o.status==='pending'?'待行情':'無法成交'}　</span>):'等待結算'
 const night=context?.night_session,macro=x=>({title:SERIES[x.series]||x.series,sub:[SERIES[x.series]&&x.series,x.date,x.source,FRESH[x.quality]].filter(Boolean).join(' · '),value:fmt(x.value,2)})
 return <><Heading>{admin&&<Button secondary busy={props.busy} onClick={()=>props.act(async()=>waitJob(await post('/strategy-scorecard/refresh')),'訊號表現已檢查').catch(()=>{})}><RefreshCw size={15}/>更新追蹤</Button>}</Heading><ErrorBox message={error}/>
  <Panel title="選出之後的表現" description="選股後第 5、10、20 個交易日的淨報酬；結算滿 30 筆才顯示勝率。"><DataTable rows={card?.groups} empty="還沒有訊號可以追蹤" card={x=>({title:<>{name(x)} · T+{x.horizon}</>,sub:<>結算 {x.evaluated}、追蹤中 {x.pending} · 最差回撤 {pct(x.worst_drawdown)} · 超額報酬 {pct(x.mean_excess_return)}</>,value:<Move value={x.mean_net_return}/>,side:x.sample_status==='sufficient'?'勝率 '+pct(x.win_rate):'勝率：不到 30 筆'})} columns={[{label:'策略',render:x=><strong>{name(x)}</strong>},{label:'持有',render:x=>'T+'+x.horizon},{label:'已結算／追蹤中',at:'num',render:x=>x.evaluated+' / '+x.pending},{label:'平均淨報酬',at:'num',render:x=><Move value={x.mean_net_return}/>},{label:'勝率',at:'num',render:win},{label:'最差回撤',at:'num',render:x=><Move value={x.worst_drawdown}/>},{label:'超額報酬',at:'num',render:x=><Move value={x.mean_excess_return}/>}]}/>{!!card?.groups.length&&<p className="panel-note">{card.note}</p>}</Panel>
  <Panel title="最近的選股訊號">{!signals?<Loading/>:signals.length?<FirstOf all={signals}>{rows=><ul className="items below">{rows.map(x=><Item key={x.id} title={<>{stockName(props.instruments,x.instrument_id)}<span className="muted">{name(x)}</span></>} sub={x.signal_date+' · '+fmt(x.snapshot.row.score,1)+' 分'} side={later(x)}/>)}</ul>}</FirstOf>:<div className="table-empty">還沒有訊號。啟用的策略選到股票後，會從這裡開始追蹤。</div>}</Panel>
  <div className="two-columns"><Panel title="隔夜美股與大盤">{!context?<Loading/>:<><ul className="items">{context.observations.map(x=><Item key={x.instrument_id} title={WATCHED[x.instrument_id]||x.instrument_id} sub={[x.date,FRESH[x.quality]].filter(Boolean).join(' · ')} value={fmt(x.close,2)} side={<Move value={x.change}/>}/>)}</ul><p className="panel-note">夜盤：{night.status==='available'?'已更新':FRESH[night.status]||night.status}。{night.note}</p>{night.data&&<details className="fact"><summary>夜盤來源資料</summary><pre>{JSON.stringify(night,null,2)}</pre></details>}</>}</Panel>
   <Panel title="利率、匯率與原物料" action={admin&&context&&!context.macros.length&&<Button secondary onClick={()=>props.go('settings/admin/sources')}>設定來源</Button>}>{!context?<Loading/>:context.macros.length?<ul className="items">{context.macros.map(x=><Item key={x.series} {...macro(x)}/>)}</ul>:<div className="table-empty">還沒有這些資料{admin&&'，要先設定 FRED_API_KEY'}</div>}</Panel></div>
  <Panel title="全球事件">{!context?<Loading/>:context.events.length?<News items={context.events.slice(0,10)}/>:<div className="table-empty">最近七天沒有消息</div>}</Panel></>
}
