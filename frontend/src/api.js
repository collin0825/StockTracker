// Sessions use an HttpOnly cookie (never readable here); X-Requested-With is the CSRF guard for writes.
export function detailText(detail){
  if(Array.isArray(detail))return detail.map(x=>x.msg).join('；')
  if(detail&&typeof detail==='object')return detail.message||detail.code||'請求失敗'
  return detail||'請求失敗'
}
// The shared ledger this tab works on; empty = one's own. Requests about a ledger carry it, so no page can forget it.
let space=''
export function workOn(id){space=id||''}
const NOT_ABOUT_A_LEDGER=/^\/(ledger\/(webhook-keys|settings|embeddings?)|wealth\/(questions|affordability|tools))/
function placed(path){return !space||!/^\/(ledger|wealth)\//.test(path)||NOT_ABOUT_A_LEDGER.test(path)||/[?&]space=/.test(path)?path:path+(path.includes('?')?'&':'?')+'space='+encodeURIComponent(space)}
export async function api(path, options={}) {
  const unreachable=()=>Object.assign(new Error('連不上主機，請確認網路後再試'),{code:'offline'})
  const response=await fetch('/api/v1'+placed(path),{credentials:'same-origin',...options,headers:{'Content-Type':'application/json','X-Requested-With':'wos',...options.headers}}).catch(e=>{throw e.name==='AbortError'?e:unreachable()})
  const data=await response.json().catch(()=>{if(response.ok||[502,503,504].includes(response.status))throw unreachable();return {detail:'伺服器回應無法解析'}})   // a page instead of an answer: the proxy, or the sign-in page of a hotel network
  if(response.status===401&&!path.startsWith('/auth/login'))window.dispatchEvent(new Event('auth-required'))
  if(response.status===403&&data?.detail?.code==='password_change_required')window.dispatchEvent(new Event('password-change-required'))
  if(response.status===404&&data?.detail==='找不到這個空間')window.dispatchEvent(new Event('space-gone'))   // removed, or the ledger was closed, while this page was open
  if(!response.ok)throw Object.assign(new Error(detailText(data.detail)),{status:response.status,code:data?.detail?.code,detail:data?.detail})
  return data
}
export const post=(path,data={})=>api(path,{method:'POST',body:JSON.stringify(data)})
export const put=(path,data)=>api(path,{method:'PUT',body:JSON.stringify(data)})
export const patch=(path,data)=>api(path,{method:'PATCH',body:JSON.stringify(data)})
export async function waitJob(job) {
  for(let i=0;i<180;i++){
    const state=await api('/jobs/'+job.id)
    if(state.status==='succeeded')return state.result
    if(['failed','expired','cancelled'].includes(state.status))throw new Error(state.error||'工作已停止')
    await new Promise(resolve=>setTimeout(resolve,700))
  }
  throw new Error('工作仍在背景執行，請至工作紀錄查看進度')
}
export const fmt=(v,digits=0)=>v==null?'—':Number(v).toLocaleString('zh-TW',{maximumFractionDigits:digits,minimumFractionDigits:digits})
export const pct=(v)=>v==null?'—':(Number(v)*100).toFixed(2)+'%'
/** "2330 台積電" for TWSE:2330; the code alone when the list does not have it. */
export const stockName=(instruments,id)=>{const x=instruments.find(i=>i.id===id);return x?x.code+' '+x.name:String(id||'').replace(/^\w+:/,'')}
export const dateTime=(v)=>v?new Date(v).toLocaleString('zh-TW',{timeZone:'Asia/Taipei',hour12:false}):'尚未執行'
export const safeUrl=(v)=>/^https?:\/\//i.test(v||'')?v:undefined

export const del=(path)=>api(path,{method:'DELETE'})
export async function fetchBlob(path){
 const r=await fetch('/api/v1'+path,{credentials:'same-origin'})
 if(r.status===401)window.dispatchEvent(new Event('auth-required'))
 if(!r.ok){const data=await r.json().catch(()=>({}));throw new Error(detailText(data.detail)||'圖表讀取失敗')}
 return r.blob()
}
