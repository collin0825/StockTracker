import React,{useEffect,useState} from 'react'
import {Download} from 'lucide-react'
import {Button,Panel} from './components'

// Chrome offers installation once, early; keep the offer until someone opens the page with the button.
let offer=null
window.addEventListener('beforeinstallprompt',e=>{e.preventDefault();offer=e;window.dispatchEvent(new Event('install-offer'))})

export function registerApp(){
 if(import.meta.env.PROD&&'serviceWorker' in navigator)window.addEventListener('load',()=>navigator.serviceWorker.register('/sw.js').catch(()=>{}))
}
const installed=()=>matchMedia('(display-mode: standalone)').matches||navigator.standalone===true
const apple=()=>/iPhone|iPad/.test(navigator.userAgent)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1)

export function InstallApp(){
 const [ready,setReady]=useState(!!offer),[done,setDone]=useState(installed())
 useEffect(()=>{const a=()=>setReady(true),b=()=>{offer=null;setReady(false);setDone(true)};window.addEventListener('install-offer',a);window.addEventListener('appinstalled',b);return()=>{window.removeEventListener('install-offer',a);window.removeEventListener('appinstalled',b)}},[])
 if(done)return <Panel title="安裝到手機"><div className="card-body"><div className="notice good">已經以 App 方式開啟。</div></div></Panel>
 return <Panel title="安裝到手機" description="從主畫面開啟，沒有瀏覽器網址列。"><div className="card-body install-app">
  {ready&&<Button onClick={async()=>{offer.prompt();await offer.userChoice;offer=null;setReady(false)}}><Download size={15}/>安裝 Wealth OS</Button>}
  <ul><li hidden={ready&&!apple()}><strong>iPhone／iPad</strong>用 Safari 開啟，按「分享」→「加入主畫面」。</li><li hidden={ready||apple()}><strong>Android</strong>用 Chrome 開啟，按右上角選單 →「安裝應用程式」。</li></ul>
  {!isSecureContext&&<p className="small muted">目前不是 HTTPS 連線，可以加到主畫面，但沒有網路時打不開。請向管理這台主機的人索取 https 開頭的網址。</p>}</div></Panel>
}
