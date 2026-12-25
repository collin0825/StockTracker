// A photographed receipt fills the entry form. Nothing is recorded by it: the person looks at it and saves.
import React,{useEffect,useRef,useState} from 'react'
import {Camera,Images,LoaderCircle,ReceiptText} from 'lucide-react'
import {api,dateTime} from './api'
import {Button} from './components'
import {shown} from './split-panel'

const SIDE=3000,WAIT=1500,PATIENCE=180e3
const UNREADABLE='這個檔案不能當照片讀取。請用 JPEG、PNG 或 WebP，或直接拍照。'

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
   :<><div className="entry-photo">{phone&&<button type="button" onClick={()=>open(camera)}><Camera size={17}/>拍照</button>}<button type="button" onClick={()=>open(album)}><Images size={17}/>{phone?'從相簿選':'從照片讀取發票或收據'}</button></div>{state.error&&<p className="entry-doubt" role="alert">{state.error}</p>}</>,
  // At the end of the form, so that they are never the first field of it.
  inputs:<><input ref={camera} type="file" accept="image/*" capture="environment" hidden aria-label="拍照" onChange={chosen}/><input ref={album} type="file" accept="image/*" hidden aria-label="選照片" onChange={chosen}/></>
 }
}

/** What was read, to be compared with the paper. */
export function ReceiptFacts({receipt:r,onRemove}){
 const count=r.items.length+r.more,when=x=>dateTime(x.at).slice(5,-3)
 return <section className="entry-receipt" aria-label="從照片讀到的內容">
  <header><ReceiptText size={17}/><strong>{r.number?'發票 '+r.number:'已讀取收據'}</strong><Button type="button" ghost onClick={onRemove}>移除</Button></header>
  {r.recorded?<p className="entry-doubt" role="alert">這張發票已經記過了{r.recorded.id?`：${when(r.recorded)}「${r.recorded.merchant}」${shown(r.recorded.amount,r.recorded.currency)}`:''}，沒有帶入。</p>:<>
   <p>已填入下面的欄位，請核對後再保存。{!r.store&&(r.seller?'發票上沒有店名，填一次之後，同一家店會自動帶入。':'沒有讀到店名，請自己填。')}</p>
   {r.warnings.map(w=><p className="entry-doubt" key={w}>{w}</p>)}
   {r.similar.map(x=><p className="entry-doubt" key={x.id}>可能重複：{when(x)} 的「{x.merchant}」也是 {shown(x.amount,x.currency)}。</p>)}
   {r.items.length>0&&<details><summary>{count} 個品項{r.more?`（讀到 ${r.items.length} 個）`:''}</summary><ul>{r.items.map((x,i)=><li key={i}><span>{x.name}{x.quantity&&x.quantity!=='1'?` ×${x.quantity}`:''}</span><b>{x.amount==null?'—':shown(x.amount,r.currency)}</b></li>)}</ul></details>}</>}
 </section>
}
