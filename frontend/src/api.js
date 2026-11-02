export async function api(path, options={}) {
  const token=sessionStorage.getItem('app_token')||''
  const response=await fetch('/api/v1'+path,{...options,headers:{'Content-Type':'application/json',...(token?{Authorization:'Bearer '+token}:{}),...options.headers}})
  if(response.status===401)window.dispatchEvent(new Event('auth-required'))
  const data=await response.json().catch(()=>({detail:'伺服器回應無法解析'}))
  if(!response.ok)throw new Error(Array.isArray(data.detail)?data.detail.map(x=>x.msg).join('；'):data.detail||'請求失敗')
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
export const dateTime=(v)=>v?new Date(v).toLocaleString('zh-TW',{timeZone:'Asia/Taipei',hour12:false}):'尚未執行'
export const safeUrl=(v)=>/^https?:\/\//i.test(v||'')?v:undefined

export async function fetchBlob(path){
 const token=sessionStorage.getItem('app_token')||''
 const r=await fetch('/api/v1'+path,{headers:token?{Authorization:'Bearer '+token}:{}})
 if(!r.ok){const data=await r.json().catch(()=>({}));throw new Error(data.detail||'圖表讀取失敗')}
 return r.blob()
}
