// A photographed receipt fills the entry form. Nothing is recorded by it: the person looks at it, edits items if needed, and saves.
import React,{useEffect,useRef,useState} from 'react'
import {Camera,Images,LoaderCircle,Plus,ReceiptText,Trash2} from 'lucide-react'
import {api,dateTime} from './api'
import {Button} from './components'
import {shown} from './split-panel'

const SIDE=3000,WAIT=1500,PATIENCE=180e3,MAX_ITEMS=60
const UNREADABLE='這個檔案不能當照片讀取。請用 JPEG、PNG 或 WebP，或直接拍照。'

/** Build the searchable note line from receipt items (matches backend receipt.summary). */
export function receiptSummary(items,number='',more=0){
 const names=(items||[]).map(x=>(x.name||'').trim()).filter(Boolean).map((n,i)=>{const q=(items||[]).filter(x=>(x.name||'').trim())[i]?.quantity;return n+(q&&q!=='1'?`×${q}`:'')})
 let text=number?'發票 '+number:'收據'
 if(names.length)text+='：'+names.join('、')
 if(text.length>300)text=text.slice(0,299)+'…'
 return text+(more?`（另有 ${more} 項）`:'')
}

/** Check whether item amounts add up to `total` (never auto-changes total). */
export function receiptSumWarning(items,total,more=0,sales=null){
 const list=(items||[]).filter(x=>(x.name||'').trim()||String(x.amount??'').trim()!=='')
 const num=Number(total)
 if(!list.length||!Number.isFinite(num)||num<=0||more)return ''
 const vals=list.map(x=>{const s=String(x.amount??'').trim();if(!s)return null;const v=Number(s);return Number.isFinite(v)?v:null})
 if(vals.some(v=>v===null))return '有些品項的金額沒有填，沒有核對總額。'
 const added=vals.reduce((a,b)=>a+b,0)
 const targets=[num,...(sales!=null&&Number.isFinite(Number(sales))?[Number(sales)]:[])]
 if(targets.some(t=>Math.abs(added-t)<1))return ''
 const fmt=v=>v.toLocaleString('en-US',{maximumFractionDigits:2})
 return `品項加起來是 ${fmt(added)}，和總額 ${fmt(num)} 不同，請核對；可能有折扣沒有列出。`
}

/** Clean items for API submission (ManualInput / TxPatch). */
export function cleanReceiptItems(items){
 const out=[]
 for(const x of items||[]){
  const name=(x.name||'').replace(/\s+/g,' ').trim().slice(0,100)
  if(!name)continue
  const raw=String(x.amount??'').trim()
  const num=raw===''?null:Number(raw)
  out.push({name,quantity:x.quantity||null,amount:num!=null&&Number.isFinite(num)?num.toFixed(2):null})
 }
 return out.slice(0,MAX_ITEMS)
}

/** Editable receipt item list shared by the receipt confirmation form and transaction detail modal. */
export function ReceiptItemsEditor({items,currency='TWD',total,more=0,sales=null,onChange}){
 const list=items||[]
 const warning=receiptSumWarning(list,total,more,sales)
 const update=(i,patch)=>onChange(list.map((x,k)=>k===i?{...x,...patch}:x))
 const remove=i=>onChange(list.filter((_,k)=>k!==i))
 const add=()=>{if(list.length<MAX_ITEMS)onChange([...list,{name:'',quantity:null,amount:''}])}
 const cleanAmt=v=>v.normalize('NFKC').replace(/[^\d.\-]/g,'').replace(/(?!^)-/g,'').replace(/(\..*)\./g,'$1')
 return <div className="receipt-items">
  <div className="receipt-items-head">
   <span>品項（{list.length + (more||0)}{more?`，已列出 ${list.length}`:''}）</span>
   <Button type="button" ghost disabled={list.length>=MAX_ITEMS} onClick={add}><Plus size={14}/>新增品項</Button>
  </div>
  {warning&&<p className="entry-doubt">{warning}</p>}
  {list.length>0&&<ul className="receipt-item-list">{list.map((x,i)=><li key={i} className="receipt-item-row">
   <span className="receipt-item-idx">{i+1}.</span>
   <input className="receipt-item-name" aria-label={`第 ${i+1} 項名稱`} placeholder="品項名稱" maxLength={100} value={x.name||''} onChange={e=>update(i,{name:e.target.value})}/>
   <input className="receipt-item-amt" aria-label={`第 ${i+1} 項金額`} placeholder={currency==='TWD'?'金額':currency} inputMode="decimal" value={x.amount??''} onChange={e=>update(i,{amount:cleanAmt(e.target.value)})}/>
   <button type="button" className="icon-button" aria-label={`刪除第 ${i+1} 項`} title="刪除" onClick={()=>remove(i)}><Trash2 size={15}/></button>
  </li>)}</ul>}
 </div>
}

/** The picture as a JPEG no larger than needed, and without the place and the device a camera writes into it. */
export async function smaller(file){
 let image,address
 try{
  try{image=await createImageBitmap(file,{imageOrientation:'from-image'})}
  catch{address=URL.createObjectURL(file);image=new Image();image.src=address;await image.decode()}
  const width=image.width||image.naturalWidth,height=image.height||image.naturalHeight,scale=Math.min(1,SIDE/Math.max(width,height))
  const canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(width*scale));canvas.height=Math.max(1,Math.round(height*scale))
  const paper=canvas.getContext('2d');paper.fillStyle='#fff';paper.fillRect(0,0,canvas.width,canvas.height);paper.imageSmoothingQuality='high';paper.drawImage(image,0,0,canvas.width,canvas.height)
  const picture=await new Promise(done=>canvas.toBlob(done,'image/jpeg',.88));canvas.width=canvas.height=0
  if(!picture)throw 0
  return picture
 }catch{throw new Error(UNREADABLE)}finally{image?.close?.();if(address)URL.revokeObjectURL(address)}
}

/** The two buttons and what became of them. `onRead` gets the receipt; null takes it back. */
export function usePhoto({ledger,offline,onRead}){
 const [state,setState]=useState({}),turn=useRef(0),camera=useRef(null),album=useRef(null)
 useEffect(()=>()=>{turn.current++},[])
 const stop=()=>{turn.current++;setState({})}
 async function read(file){
  const mine=++turn.current,going=()=>turn.current===mine,at='?space='+encodeURIComponent(ledger.id);setState({busy:'讀取照片…'})
  try{
   const picture=await smaller(file);let r=await api('/ledger/receipts'+at,{method:'POST',body:picture,headers:{'Content-Type':'image/jpeg'}}),missed=0;const since=Date.now()
   while(going()&&r.state==='reading'){
    setState({busy:'沒有 QR code，由家裡的模型讀取，大約一分鐘。可以先自己填。'})
    if(Date.now()-since>PATIENCE)throw new Error('讀取太久了，請再試一次，或自己填。')
    await new Promise(done=>setTimeout(done,WAIT))
    if(going())try{r={...r,...await api('/ledger/receipts/'+r.id+at)};missed=0}catch(e){if(e.code!=='offline'||++missed>8)throw e}
   }
   if(going()){setState({});onRead(r.receipt)}
  }catch(e){if(going())setState({error:e.message})}
 }
 // Before the camera opens, not after the picture was taken.
 const open=input=>offline||navigator.onLine===false?setState({error:'讀照片需要連上主機。現在可以先自己輸入，會存在這台裝置；或等連線後再拍。'}):input.current.click()
 const chosen=e=>{const file=e.target.files[0];e.target.value='';if(file)read(file)}
 return {
  stop,
  buttons:phone=>state.busy?<div className="entry-photo reading" role="status"><LoaderCircle size={17} className="spin"/><span>{state.busy}</span><Button type="button" ghost onClick={stop}>取消</Button></div>
   :<><div className="entry-photo">{phone&&<button type="button" onClick={()=>open(camera)}><Camera size={17}/>拍照</button>}<button type="button" onClick={()=>open(album)}><Images size={17}/>{phone?'選照片':'從照片讀取發票或收據'}</button></div>{state.error&&<p className="entry-doubt" role="alert">{state.error}</p>}</>,
  // At the end of the form, so that they are never the first field of it.
  inputs:<><input ref={camera} type="file" accept="image/*" capture="environment" hidden aria-label="拍照" onChange={chosen}/><input ref={album} type="file" accept="image/*" hidden aria-label="選照片" onChange={chosen}/></>
 }
}

/** What was read, to be compared with the paper and edited before saving. */
export function ReceiptFacts({receipt:r,total,onItemsChange,onRemove}){
 const [open,setOpen]=useState(false)
 const count=r.items.length+r.more,when=x=>dateTime(x.at).slice(5,-3)
 const otherWarnings=(r.warnings||[]).filter(w=>!w.startsWith('品項加起來是')&&!w.startsWith('有些品項的金額'))
 const sumWarn=receiptSumWarning(r.items,total||r.amount,r.more,r.sales)
 return <section className="entry-receipt" aria-label="從照片讀到的內容">
  <header><ReceiptText size={17}/><strong>{r.number?'發票 '+r.number:'已讀取收據'}</strong><Button type="button" ghost onClick={onRemove}>移除</Button></header>
  {r.recorded?<p className="entry-doubt" role="alert">這張發票已經記過了{r.recorded.id?`：${when(r.recorded)}「${r.recorded.merchant}」${shown(r.recorded.amount,r.recorded.currency)}`:''}，沒有帶入。</p>:<>
   <p>已填入下面的欄位，請核對後再保存。{!r.store&&(r.seller?'發票上沒有店名，填一次之後，同一家店會自動帶入。':'沒有讀到店名，請自己填。')}</p>
   {otherWarnings.map(w=><p className="entry-doubt" key={w}>{w}</p>)}
   {sumWarn&&<p className="entry-doubt">{sumWarn}</p>}
   {r.similar.map(x=><p className="entry-doubt" key={x.id}>可能重複：{when(x)} 的「{x.merchant}」也是 {shown(x.amount,x.currency)}。</p>)}
   <details open={open} onToggle={e=>setOpen(e.currentTarget.open)}><summary>{count} 個品項{r.more?`（讀到 ${r.items.length} 個）`:''} · 點此查看或修改</summary>
    {open&&<ReceiptItemsEditor items={r.items} currency={r.currency} total={null} more={r.more} sales={r.sales} onChange={onItemsChange}/>}
   </details></>}
 </section>
}
