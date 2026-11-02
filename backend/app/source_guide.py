from .models import Source
from .connectors import api_key


def free_key_guide(db):
    entries=[('fred','FRED_API_KEY','美債利率、匯率與總經','建議優先','免費帳戶申請自己的API Key','https://fred.stlouisfed.org/docs/api/api_key.html'),
        ('alpha_vantage','ALPHA_VANTAGE_API_KEY','SPY／QQQ／SMH等美股日線','美股補強','免費一般額度25次／日；本應用保守20次／日，非免費即時行情','https://www.alphavantage.co/support/#api-key'),
        ('finmind','FINMIND_TOKEN','個股歷史與免費籌碼資料集備援','選配','免費註冊會員600次／小時；本應用保守300次／小時，資料集另有權限','https://finmind.github.io/quickstart/')]
    result=[]
    for sid,ref,purpose,priority,limits,url in entries:
        source=db.get(Source,sid)
        result.append({'id':sid,'reference':source.key_ref if source else ref,'name':sid,'purpose':purpose,'priority':priority,'limits':limits,'url':url,'configured':bool(source and api_key(source.key_ref))})
    return {'entries':result,'no_key_sources':['TWSE／TPEx收盤與歷史','三大法人籌碼／買賣金額','產業分類與營收','Fed／中央社RSS'],
        'note':'台股核心分析不需要另外的Key；上述金鑰可在資料來源編輯視窗加密保存。SEC User-Agent是聯絡識別，並非API金鑰。'}
