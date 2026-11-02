import React from 'react'
import {Field,Notice} from './components'
export function RoutingFields({form,set,providers=[]}){
 const config=form.config||{},local=providers.filter(x=>x.kind==='ollama'),cloud=providers.filter(x=>x.kind!=='ollama')
 const legacy=providers.find(x=>x.id===config.provider_id)
 const mode=config.llm_mode||(config.local_only||legacy?.kind==='ollama'?'local_only':'cloud_only')
 function change(patch){set('config',{...config,...patch,local_only:false,provider_id:undefined})}
 const localId=config.local_provider_id||(legacy?.kind==='ollama'?legacy.id:'')
 const cloudId=config.cloud_provider_id||(legacy&&legacy.kind!=='ollama'?legacy.id:'')
 function switchMode(value){change({llm_mode:value,local_provider_id:localId||local[0]?.id||'',cloud_provider_id:cloudId||cloud.find(x=>x.kind==='gemini')?.id||cloud[0]?.id||''})}
 return <div className="route-fields"><Field label="此角色的模型執行方式"><select value={mode} onChange={e=>switchMode(e.target.value)}><option value="cloud_only">只用雲端</option><option value="local_only">只用地端</option><option value="local_then_cloud">先地端，失敗再用雲端備援</option></select></Field>
  {mode!=='cloud_only'&&<Field label="地端模型"><select value={localId} onChange={e=>change({llm_mode:mode,local_provider_id:e.target.value,cloud_provider_id:cloudId})}><option value="">選擇地端配置</option>{local.map(x=><option key={x.id} value={x.id}>{x.name} · {x.model}{x.enabled?'':'（未啟用）'}</option>)}</select></Field>}
  {mode!=='local_only'&&<Field label={mode==='local_then_cloud'?'備援雲端模型':'雲端模型'}><select value={cloudId} onChange={e=>change({llm_mode:mode,cloud_provider_id:e.target.value,local_provider_id:localId})}><option value="">選擇雲端配置</option>{cloud.map(x=><option key={x.id} value={x.id}>{x.name} · {x.model||'尚未指定模型'}{x.enabled?'':'（未啟用）'}</option>)}</select></Field>}
  <p className="route-help">只地端不呼叫雲端；備援模式遇逾時、服務錯誤或輸出驗證失敗才嘗試指定雲端。雲端需要模型與全域推論已啟用；付費呼叫另需允許付費及足夠預算。每次嘗試分別記錄用量。</p>
 </div>
}
