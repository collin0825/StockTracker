import React,{useEffect,useState} from 'react'
import {ArrowUpRight,Send} from 'lucide-react'
import {Button,Notice} from './components'

/** A connection is under way in this stage. */
export const ago=stage=>['link','create','start'].includes(stage)

// Three confirmations happen inside Telegram; the page only follows along. No token is ever shown.
// `link` belongs to the page: it exists only in the answer that created it and must survive a re-render.
export function ConnectFlow({state,link,busy,begin,cancel,label='連接 Telegram',disabled=false,join=false,again=false}){
 const [copied,setCopied]=useState(false)
 const stage=state?.stage||'none'
 const steps=join?['在 Telegram 按「開始」']:['在 Telegram 按「開始」','按「建立我的機器人」並確認','打開新的機器人，按「開始」']
 const at=join?0:{link:0,create:1,start:2}[stage]??-1
 if(!ago(stage))return <div className="form-stack">{state?.expired&&<Notice>上次的連結已過期，請重新開始。</Notice>}<Button className={again?'':'yuzu'} secondary={again} busy={busy} disabled={disabled} onClick={begin}><Send size={14}/>{label}</Button></div>
 return <div className="form-stack">
  <ol className="connect-steps">{steps.map((x,i)=><li key={x} className={i<at?'done':i===at?'now':''} aria-current={i===at?'step':undefined}>{x}</li>)}</ol>
  {stage==='link'&&(link?<div className="toolbar"><a className="button yuzu" href={link} target="_blank" rel="noopener noreferrer">在 Telegram 開啟<ArrowUpRight size={14}/></a><Button secondary onClick={()=>navigator.clipboard.writeText(link).then(()=>setCopied(true)).catch(()=>{})}>{copied?'已複製':'複製連結'}</Button></div>:<Notice>連結只顯示一次。如果剛才沒有開啟，請取消後重新開始。</Notice>)}
  {stage==='link'&&<small className="muted">連結 15 分鐘內有效，只能使用一次，請不要傳給別人。Telegram 在手機上的話，按「複製連結」傳到自己的手機開啟。</small>}
  {stage==='create'&&<Notice>已連到 Telegram 帳號「{state.telegram_name}」。請回到 Telegram，按「建立我的機器人」並確認，名稱用建議的就可以。</Notice>}
  {stage==='start'&&<div className="toolbar"><a className="button yuzu" href={'https://t.me/'+state.username} target="_blank" rel="noopener noreferrer">打開 @{state.username}<ArrowUpRight size={14}/></a></div>}
  <div className="toolbar"><span className="muted small" role="status">等待 Telegram 確認，完成後這裡會自動更新…</span><Button ghost busy={busy} onClick={cancel}>取消</Button></div>
 </div>
}

/** A counter that ticks while a connection is under way, to reload its state. */
export function usePolling(active){
 const [tick,setTick]=useState(0)
 useEffect(()=>{if(!active)return;const timer=setInterval(()=>setTick(x=>x+1),3000);return()=>clearInterval(timer)},[active])
 return tick
}
