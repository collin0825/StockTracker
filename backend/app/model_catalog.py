from .llm import effective_endpoint
from .connectors import client,api_key
from .credentials import validate_reference


def list_models(data):
    base=effective_endpoint(data.kind,data.base_url)
    if data.key_ref:validate_reference(data.key_ref)
    key=data.api_key.strip() or api_key(data.key_ref)
    headers={'Content-Type':'application/json'}
    if data.kind=='ollama':url=base+'/api/tags'
    else:
        if not key:raise ValueError('請先填入 API Key，或保存已有金鑰的模型配置')
        if data.kind=='gemini':url=base+'/v1beta/models';headers['x-goog-api-key']=key
        elif data.kind=='openai':url=base.removesuffix('/v1')+'/v1/models';headers['Authorization']='Bearer '+key
        else:url=base.removesuffix('/v1')+'/v1/models';headers.update({'x-api-key':key,'anthropic-version':'2023-06-01'})
    try:
        with client() as http:
            response=http.get(url,headers=headers,timeout=15,follow_redirects=False)
            if response.is_error:raise ValueError(f'讀取模型清單失敗（HTTP {response.status_code}），請確認金鑰與服務權限')
            payload=response.json()
    except ValueError:raise
    except Exception:raise ValueError('模型服務連線失敗，請確認端點及網路；金鑰已隱藏') from None
    if data.kind=='ollama':
        models=[{'id':x['name'],'name':x['name'],'details':x.get('details',{})} for x in payload.get('models',[])]
    elif data.kind=='gemini':
        models=[{'id':x['name'].removeprefix('models/'),'name':x.get('displayName',x['name']),'input_token_limit':x.get('inputTokenLimit')} for x in payload.get('models',[]) if 'generateContent' in x.get('supportedGenerationMethods',[])]
    else:models=[{'id':x['id'],'name':x.get('display_name',x['id'])} for x in payload.get('data',[])]
    return {'models':models,'note':'這是模型清單查詢，未執行推論；同一端點可建立多個獨立模型配置。'}
