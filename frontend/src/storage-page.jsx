import {RetentionForm} from './retention-form'
import {BackupPanel} from './backup-panel'
import React,{useState} from 'react'
import {RefreshCw} from 'lucide-react'
import {fmt} from './api'
import {Button,Field,Panel,Stat,DataTable,Notice,ErrorBox,useLoad} from './components'
import {Heading} from './research-pages'

function size(bytes){
 if(bytes==null)return '—'
 const n=Number(bytes)
 return n>=2**30?(n/2**30).toFixed(2)+' GiB':n>=2**20?(n/2**20).toFixed(2)+' MiB':(n/1024).toFixed(1)+' KiB'
}

export function Storage(props){
 const {data,error}=useLoad('/storage',props.refresh)
 const [count,setCount]=useState(2000),[years,setYears]=useState(10),[versions,setVersions]=useState(2)
 const rows=count*250*years,estimated=rows*(data?.planning_bytes_per_bar||1024)*versions
 return <>
  <Heading title="資料庫與保存" subtitle="依 PostgreSQL 的實測用量評估容量，資料保存期限與補抓範圍分開管理。"><Button secondary onClick={()=>props.act(async()=>{},'容量資料已更新').catch(()=>{})}><RefreshCw size={15}/>重新量測</Button></Heading>
  <ErrorBox message={error}/>
  <div className="stats-row"><Stat label="主資料庫實際大小" value={size(data?.database_bytes)} detail="資料、索引與 TOAST；不含 WAL／備份"/><Stat label="日線版本總筆數" value={data?fmt(data.bar_rows):'—'} detail="含修訂、其他來源與合成示範資料"/><Stat label="實測每筆日線" value={data?.measured_bytes_per_bar?Math.round(data.measured_bytes_per_bar)+' B':'—'} detail="日線資料表及所有索引 ÷ 筆數"/><Stat label="消息保存期限" value={data?.policies?.find(x=>x.type==='新聞與公告摘要')?.retention||'有限期限'} detail="新聞期限可調整；日線／財報另行保留"/></div>
  <BackupPanel {...props}/>
  <div className="two-columns"><Panel title="日線容量估算" description="這是日線的估算，不是完整資料庫或磁碟需求。"><div className="capacity-form"><div className="form-grid"><Field label="追蹤標的數"><input type="number" min="1" max="100000" value={count} onChange={e=>setCount(Math.max(1,+e.target.value))}/></Field><Field label="歷史年數"><input type="number" min="1" max="50" value={years} onChange={e=>setYears(Math.max(1,+e.target.value))}/></Field><Field label="版本／多來源係數" hint="例如 2，預留同日修訂與其他行情來源。"><input type="number" min="1" max="10" step=".1" value={versions} onChange={e=>setVersions(Math.max(1,+e.target.value))}/></Field><Field label="每筆容量預算"><input readOnly value={(data?.planning_bytes_per_bar||1024)+' B（含索引及餘裕）'}/></Field></div><div className="capacity-result"><strong>{size(estimated)}</strong><small>{fmt(count)} 檔 × 250 交易日 × {years} 年 × {data?.planning_bytes_per_bar||1024} B × {versions}</small><small>基本日線：{fmt(rows)} 根；含版本係數後約 {fmt(Math.round(rows*versions))} 筆。</small></div></div></Panel>
   <Panel title="整體磁碟配置" description="日線通常不是最大的用量來源。"><div className="storage-notes"><p>個人研究、全市場日線、財報、新聞摘要及回測，建議先規劃 <strong>100 GB 資料卷</strong>，保留約 30% 可用空間；資料量小時先配置 50 GB 並監控成長也可。</p><br/><p>備份另規劃 100–200 GB，或使用可擴充儲存。這是起始預算，實際需求取決於新聞量、回測次數與備份版本。</p><br/><p>目前五檔只留每檔最新快照。如果未來保存每秒／每 5 秒行情，需另外估算與設定保留期限，不能沿用日線的容量。</p><br/>{data?.notes?.map(x=><p key={x}>• {x}</p>)}</div></Panel></div>
  <RetentionForm {...props}/><Panel title="目前的保存規則" description="消息與報告有期限；價格與研究帳務另行保存。"><DataTable rows={data?.policies||[]} columns={[{label:'資料類型',key:'type'},{label:'保存方式',key:'retention'},{label:'說明',key:'detail'}]}/></Panel>
  <Notice>自選三年、其餘十八個月是歷史下載範圍，不是日線保存期限。週／月／年 K 由日線即時計算；相同資料同步不重複新增，來源內容修訂才保存新版本。新聞與報告依上方期限清理；日線、財報、法人及回測不因此刪除。</Notice>
  <Panel title="資料表實測用量" description="PostgreSQL 統計列數為近似值；容量已包含索引。"><DataTable rows={data?.tables||[]} columns={[{label:'資料表',key:'name'},{label:'估計列數',render:x=>fmt(x.estimated_rows)},{label:'資料／TOAST',render:x=>size(x.table_bytes)},{label:'索引',render:x=>size(x.index_bytes)},{label:'總計',render:x=>size(x.total_bytes)}]}/></Panel>
 </>
}
