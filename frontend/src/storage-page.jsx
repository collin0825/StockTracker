// 資料庫與保存：how large the database is, its backups, and how long everything is kept.
import React,{useState} from 'react'
import {RefreshCw} from 'lucide-react'
import {fmt} from './api'
import {when} from './ai-parts'
import {BackupPanel} from './backup-panel'
import {Button,DataTable,ErrorBox,Field,FirstOf,Heading,Stat,useLoad} from './components'
import {RetentionForm} from './retention-form'

const size=n=>n==null?'—':n>=2**30?(n/2**30).toFixed(2)+' GiB':n>=2**20?(n/2**20).toFixed(2)+' MiB':(n/1024).toFixed(1)+' KiB'

/** What the daily prices of so many shares would take. */
function Estimate({perBar,notes}){
 const [form,setForm]=useState({shares:2000,years:10,copies:2}),bytes=perBar||1024,rows=form.shares*250*form.years
 const field=(k,label,max,hint,step)=><Field label={label} hint={hint}><input type="number" min="1" max={max} step={step} value={form[k]} onChange={e=>setForm({...form,[k]:Math.max(1,+e.target.value)})}/></Field>
 return <div className="card-body"><div className="form-grid three">{field('shares','股票檔數',100000)}{field('years','年數',50)}{field('copies','版本與來源係數',10,'2 表示預留同一天的修訂和其他來源','.1')}</div>
  <div className="tile"><span>日線大約需要</span><b>{size(rows*bytes*form.copies)}</b><small className="muted">{fmt(form.shares)} 檔 × 250 個交易日 × {form.years} 年 × 每筆 {bytes} B（含索引與餘裕）× {form.copies}，約 {fmt(Math.round(rows*form.copies))} 筆</small></div>
  <ul className="plain-list muted"><li>這只是日線，不是整個資料庫。整個系統建議先準備 100 GB，保留約 30% 可用空間；資料少時 50 GB 也夠，再看成長調整。</li><li>備份另外準備 100–200 GB。</li><li>五檔報價只留每檔最新一筆；以後如果要保存每秒的行情，需要另外估算。</li>{notes?.map(x=><li key={x}>{x}</li>)}</ul></div>
}

export function Storage(props){
 const {data,error}=useLoad('/storage',props.refresh),{data:backup}=useLoad('/settings/backup',props.refresh)
 return <><Heading><Button secondary onClick={()=>props.act(async()=>{},'容量資料已更新').catch(()=>{})}><RefreshCw size={15}/>重新量測</Button></Heading><ErrorBox message={error}/>
  <div className="stats-row"><Stat label="資料庫大小" value={size(data?.database_bytes)} detail="含索引，不含備份"/><Stat label="日線筆數" value={data?fmt(data.bar_rows):'—'} detail={data?.measured_bytes_per_bar?`平均每筆 ${Math.round(data.measured_bytes_per_bar)} B`:''}/><Stat label="最近備份" value={backup?backup.last?when(backup.last.at):'還沒有':'—'}/><Stat label="新聞保存" value={data?.policies?.find(x=>x.type==='新聞與公告摘要')?.retention||'—'}/></div>
  <BackupPanel {...props}/><RetentionForm {...props}/>
  <details className="disclosure"><summary>每種資料保存多久</summary><DataTable rows={data?.policies} card={x=>({title:x.type,sub:x.detail,side:x.retention})} columns={[{label:'資料',render:x=><strong>{x.type}</strong>},{label:'保存多久',key:'retention'},{label:'說明',key:'detail'}]}/><p className="panel-note">自選股下載三年、其他股票十八個月的歷史，這是下載範圍，不是保存期限。週、月、年 K 由日線即時計算。重複同步不會多存；來源修改內容時才另存一個版本。</p></details>
  <details className="disclosure"><summary>估算日線需要的空間</summary><Estimate perBar={data?.planning_bytes_per_bar} notes={data?.notes}/></details>
  <details className="disclosure"><summary>每個資料表的大小</summary><FirstOf all={data?.tables||[]} few={12} unit="個">{rows=><DataTable rows={rows} card={x=>({title:x.name,sub:`約 ${fmt(x.estimated_rows)} 筆 · 索引 ${size(x.index_bytes)}`,value:size(x.total_bytes)})} columns={[{label:'資料表',key:'name'},{at:'num',label:'約略筆數',render:x=>fmt(x.estimated_rows)},{at:'num',label:'資料',render:x=>size(x.table_bytes)},{at:'num',label:'索引',render:x=>size(x.index_bytes)},{at:'num',label:'合計',render:x=>size(x.total_bytes)}]}/>}</FirstOf></details></>
}
