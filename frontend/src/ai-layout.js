// The rules of arranging a flow, without anything to draw: where a block may go, and the layout after it went there.
// Targets: 'zone:downloads', 'layer:2' (the end of that layer), 'at:2:0' (before a block of it), 'gap:3' (a new layer there), 'zone:report', 'zone:send'.
export const DOWNLOADS=['tw','us','news']
const PROGRAMS=['quality','screen','monitor']
export const isAi=id=>!DOWNLOADS.includes(id)&&!PROGRAMS.includes(id)&&id!=='send'

export const layerOf=(l,id)=>l.layers.findIndex(x=>x.includes(id))
export const has=(l,id)=>id==='report'?l.summary:id==='send'?l.send:l.downloads.includes(id)||layerOf(l,id)>=0
export const above=(l,id)=>(id==='report'?l.layers:l.layers.slice(0,Math.max(0,layerOf(l,id)))).flat()
export const models=l=>l.layers.flat().filter(isAi)
export const count=l=>l.downloads.length+l.layers.flat().length+Number(l.summary)+Number(l.send)

/** Why a block may not go to a place, or ''. name: what people call a block. */
export function refused(l,id,target,{name,max_ai=10,max_layers=8}){
 const [kind,a]=target.split(':')
 if(id==='report'||id==='send')return `「${name(id)}」的位置是固定的`
 if(DOWNLOADS.includes(id))return target==='zone:downloads'?'':`「${name(id)}」是下載資料，只能放在最上面`
 if(kind==='zone')return a==='downloads'?`「${name(id)}」要用下載好的資料，不能和下載放在一起`:a==='report'?'彙整固定只有一個，在所有角色的下面':'寄出是最後一步，不能放別的方塊'
 if(isAi(id)&&!has(l,id)&&models(l).length+2>max_ai)return `一個流程最多 ${max_ai} 個 AI 步驟（含彙整）`
 if(kind==='gap'&&l.layers.length>=max_layers&&!alone(l,id))return `最多 ${max_layers} 層`
 return ''
}
const alone=(l,id)=>{const n=layerOf(l,id);return n>=0&&l.layers[n].length===1}
/** Whether it would be the same as before. */
export function stays(l,id,target){
 const n=layerOf(l,id);if(DOWNLOADS.includes(id))return l.downloads.includes(id)
 if(n<0)return false
 const [kind,a,b]=target.split(':').map((x,i)=>i?Number(x):x),i=l.layers[n].indexOf(id)
 return kind==='gap'?alone(l,id)&&(a===n||a===n+1):a===n&&(kind==='at'?b===i||b===i+1:i===l.layers[n].length-1)
}

export function without(l,id){
 if(id==='send')return {...l,send:false}
 if(id==='report')return {...l,summary:false,send:false}
 const {[id]:_,...routes}=l.routes,{[id]:__,...data}=l.data
 return {...l,downloads:l.downloads.filter(x=>x!==id),layers:l.layers.map(x=>x.filter(y=>y!==id)).filter(x=>x.length),routes,data}
}
export function moved(l,id,target){
 if(id==='send')return {...l,summary:true,send:true}
 if(id==='report')return {...l,summary:true}
 if(DOWNLOADS.includes(id))return {...l,downloads:DOWNLOADS.filter(x=>x===id||l.downloads.includes(x))}
 const [kind,a,b]=target.split(':').map((x,i)=>i?Number(x):x),next=kind==='at'?l.layers[a][b]:null
 const layers=l.layers.map(x=>x.filter(y=>y!==id))   // empty ones go at the end, so the numbers hold until then
 if(kind==='gap')layers.splice(a,0,[id])
 else{const i=next&&next!==id?layers[a].indexOf(next):kind==='at'&&next===id?b:layers[a].length;layers[a].splice(i,0,id)}
 const first=isAi(id)&&!models(l).length&&!l.summary
 return {...l,layers:layers.filter(x=>x.length),summary:l.summary||isAi(id),send:l.send||first}
}
