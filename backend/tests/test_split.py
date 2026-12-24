"""Splitting and settling in a household, and what a shared purchase does to one's own totals."""
import random
from datetime import timedelta
from decimal import Decimal
import pytest
from app.core import spaces
from app.db import now
from app.modules.ledger import split
from app.modules.ledger.models import LedgerTransaction,Settlement,TransactionLink,TransactionShare
from app.modules.wealth.models import FxRate
from test_auth import make_user,signed_in as login
from test_household import L,S,W,Person,family  # noqa: F401
from test_telegram_chat import Phone,classify
from test_telegram_setup import tg  # noqa: F401

D=Decimal
real=pytest.mark.real_auth


def test_shares_add_up_exactly():
    assert split.divide(D(100),'TWD','equal',[('a',None),('b',None),('c',None)],'b')=={'a':33,'b':34,'c':33}  # the rest is the payer's
    assert split.divide(D('10.01'),'USD','equal',[('a',None),('b',None)])=={'a':D('5.01'),'b':D('5.00')}
    assert split.divide(D(100),'TWD','percent',[('a',70),('b',30),('c',0)])=={'a':70,'b':30}
    assert split.divide(D(100),'TWD','amount',[('a','99.5'),('b','0.5')])=={'a':D('99.5'),'b':D('0.5')} and split.divide(D(5),'TWD','equal',[])=={}
    for bad in (('percent',[('a',70),('b',20)]),('amount',[('a',70),('b',20)]),('equal',[('a',None),('a',None)]),('percent',[('a',-10),('b',110)]),('amount',[('a','nan'),('b',1)])):
        with pytest.raises(ValueError):split.divide(D(100),'TWD',*bad)
    dice=random.Random(7)
    for _ in range(500):
        amount=D(dice.randint(1,10**dice.randint(1,8)))/dice.choice([1,1,100]);people=[(str(i),dice.randint(0,9)) for i in range(dice.randint(1,7))];payer=dice.choice(['0','9',None])
        if any(v for _,v in people):shares=split.divide(amount,dice.choice(['TWD','USD']),'equal',people,payer);assert sum(shares.values())==amount and all(v>0 for v in shares.values())


def test_balances_always_add_up_to_zero(db):
    """Random households: foreign currencies, refunds, corrections, deletions and repayments."""
    dice=random.Random(11);people=[make_user(db,f'member{i}') for i in range(5)];home=spaces.create_household(db,people[0],'家')
    for u in people[1:]:db.add(spaces.SpaceMember(space_id=home.id,user_id=u.id,role='editor',display_name=u.username))
    db.flush();me=spaces.SpaceContext(home.id,people[0].id,'owner','家');ids=[u.id for u in people];rows=[]
    def record():
        amount=D(dice.randint(1,900000))/100;foreign=dice.random()<.3
        tx=LedgerTransaction(space_id=home.id,occurred_at=now(),amount=amount,currency='USD' if foreign else 'TWD',amount_twd=(amount*D('31.47')).quantize(split.CENT) if foreign and dice.random()<.9 else None,direction=dice.choice(['expense']*5+['income']),merchant_raw='x',created_by=ids[0]);db.add(tx);db.flush();rows.append(tx);change(tx)
    def change(tx):
        chosen=dice.sample(ids,dice.randint(1,5));payer=dice.choice([*ids,None])
        split.assign(db,me,tx,payer,'equal',[(p,None) for p in chosen])
    def check():
        db.flush();b=split.balances(db,home.id);left={m['user_id']:D(str(m['balance'])) for m in b['members']};assert sum(left.values())==0
        assert len(b['suggestions'])<=len(ids)-1
        for x in b['suggestions']:left[x['from_user']]+=D(str(x['amount']));left[x['to_user']]-=D(str(x['amount']))
        assert all(abs(v)<1 for v in left.values());return b
    for step in range(120):
        record() if step<60 else change(dice.choice(rows)) if step%3 else db.delete(rows.pop(dice.randrange(len(rows))))
        if step%5==0:
            b=check()
            if step%20==0:
                for x in b['suggestions']:db.add(Settlement(space_id=home.id,from_user=x['from_user'],to_user=x['to_user'],amount=D(str(x['amount'])),settled_on=now().date(),created_by=ids[0]))
                assert not check()['suggestions']
    assert check()['waiting']==sum(1 for t in rows if t.currency=='USD' and t.amount_twd is None and db.query(TransactionShare).filter_by(transaction_id=t.id).count())


def everyone(*people):return [{'user_id':p.id} for p in people]
def owed(who):return {m['name']:m['balance'] for m in who.get(L+'balances')['members']}


@real
def test_who_paid_and_who_owes(db,family):  # noqa: F811
    olga,eddy,cody,vera=(family[n] for n in ('olga','eddy','cody','vera'));four=everyone(olga,eddy,cody,vera)
    a=cody.spend(1000,'烤肉',split={'paid_by':cody.id,'parts':four});assert owed(vera)=={'olga':-250,'eddy':-250,'cody':750,'vera':-250}
    common=olga.spend(400,'瓦斯',split={'parts':everyone(olga,eddy)});assert owed(olga)['olga']==-250  # common money: used, but nobody owes
    month={m['name']:m['month'] for m in olga.get(L+'balances')['members']};assert month=={'olga':450,'eddy':450,'cody':250,'vera':250}
    # Corrections count at once, and only by those who may change the row.
    path=f'{L}transactions/{a["id"]}/split';body={'paid_by':cody.id,'method':'amount','parts':[{'user_id':eddy.id,'value':'900'},{'user_id':cody.id,'value':'100'}],'version':1}
    done=cody.do('PUT',path,body);assert done['version']==2 and done['shares'][0]=={'user_id':eddy.id,'amount':900} and owed(olga)=={'olga':0,'eddy':-900,'cody':900,'vera':0}
    cody.do('PUT',f'{L}transactions/{common["id"]}/split',{'parts':[],'version':1},expect=403);vera.do('PUT',path,{**body,'version':2},expect=403);eddy.do('PUT',path,body,expect=409)
    make_user(db,'stranger');stranger=Person(login('stranger'))
    for bad in ({'paid_by':stranger.id},{'parts':everyone(stranger)},{'method':'percent','parts':[{'user_id':olga.id,'value':50}]}):olga.do('PUT',path,{**body,**bad,'version':2},expect=422)
    olga.do('PATCH',L+'transactions/'+a['id'],{'direction':'transfer','version':2},expect=422)
    listed=next(x for x in vera.get(L+'transactions') if x['id']==a['id']);assert listed['paid_by']==cody.id and len(listed['shares'])==2
    # Repayments: about oneself; they change balances but never spending.
    spent=olga.get(L+'summary')['by_category'];pay={'from_user':eddy.id,'to_user':cody.id,'amount':'500','note':'轉帳'}
    olga.do('POST',L+'settlements',{**pay,'amount':'1'});vera.do('POST',L+'settlements',pay,expect=403);got=cody.do('POST',L+'settlements',pay)
    eddy.do('POST',L+'settlements',{'from_user':olga.id,'to_user':cody.id,'amount':'5'},expect=422);eddy.do('POST',L+'settlements',{**pay,'to_user':stranger.id},expect=422);eddy.do('POST',L+'settlements',{**pay,'to_user':eddy.id},expect=422)
    assert owed(olga)['eddy']==-399 and olga.get(L+'summary')['by_category']==spent and olga.get(L+'balances')['suggestions']==[{'from_user':eddy.id,'to_user':cody.id,'amount':399}]
    first=next(x for x in cody.get(L+'settlements') if x['amount']==1);assert not first['editable'];cody.do('DELETE',L+'settlements/'+first['id'],expect=403);eddy.do('DELETE',L+'settlements/'+got['id']);assert owed(olga)['eddy']==-899
    texts=[x['summary'] for x in vera.get(f'{S}/{vera.home}/events')];assert '烤肉 NT$1,000：cody 先付，分攤 eddy 900、cody 100' in texts and 'eddy 還給 cody NT$500' in texts and '刪除還款：eddy 還給 cody NT$500' in texts
    # Leaving with open balances needs a second thought; the balance stays.
    member=f'{S}/{olga.home}/members/{eddy.id}';told=olga.do('DELETE',member,expect=409)['detail'];assert told['code']=='unsettled' and 'NT$899 沒有還' in told['message']
    olga.do('DELETE',member,confirm='true');left=next(m for m in olga.get(L+'balances')['members'] if m['name']=='eddy');assert left['left'] and left['balance']==-899
    olga.do('POST',L+'settlements',{**pay,'amount':'899'});assert not olga.get(L+'balances')['suggestions']
    olga.do('PUT',path,{'paid_by':cody.id,'parts':[*everyone(eddy,cody)],'version':2})  # somebody who left can stay in an old entry
    olga.do('GET',L+'balances',own=True,expect=422);olga.do('DELETE',L+'transactions/'+a['id'],version=3);assert not db.query(TransactionShare).filter_by(transaction_id=a['id']).count()


@real
def test_sharing_a_personal_purchase_counts_once(db,family):  # noqa: F811
    olga,eddy,vera=family['olga'],family['eddy'],family['vera'];food=next(c for c in eddy.get(L+'categories',own=True) if c['name']=='外食');eddy.do('PUT',L+'categories/'+food['id'],{'name':'外食','parent_id':food['parent_id'],'monthly_budget':'1000'},own=True)
    card=eddy.do('POST',L+'accounts',{'name':'我的卡','kind':'credit_card'},own=True);tx=eddy.spend(300,'火鍋',own=True,category_id=food['id'],account_id=card['id'],note='和她吵架後');path=f'{L}transactions/{tx["id"]}'
    mine=lambda:(sum(x['amount'] for x in eddy.get(L+'summary',own=True)['by_category']),eddy.get(L+'summary',own=True)['budgets'][0]['spent'],eddy.get(W+'overview',own=True)['month']['spending'],sum(x['amount'] for x in eddy.get(L+'summary',own=True)['by_day']))
    assert mine()==(300,300,300,300);done=eddy.do('POST',path+'/share',{'space_id':eddy.home,'parts':everyone(olga,eddy,vera)},own=True);assert done=={'transaction_id':done['transaction_id'],'space_id':eddy.home,'own_amount':100}
    assert mine()==(100,100,100,100) and eddy.get(L+'accounts',own=True)[0]['balance']==300  # the card still paid all of it
    assert sum(x['amount'] for x in olga.get(L+'summary')['by_category'])==300 and owed(olga)=={'olga':-100,'eddy':200,'cody':0,'vera':-100}
    copy=olga.get(L+'transactions')[0];assert (copy['merchant_raw'],copy['category_name'],copy['paid_by'],copy['note'],copy['account_id'],copy['source'])==('火鍋','餐飲／外食',eddy.id,'',None,'shared') and tx['id'] not in str({k:v for k,v in copy.items() if k!='client_ref'})
    assert eddy.get(L+'transactions',own=True)[0]['shared']['own_amount']==100
    # Changing the parts in the household changes one's own total; the payer cannot change.
    split_path=f'{L}transactions/{copy["id"]}/split';olga.do('PUT',split_path,{'paid_by':olga.id,'parts':everyone(olga),'version':copy['version']},expect=422)
    olga.do('PUT',split_path,{'paid_by':eddy.id,'parts':everyone(olga,eddy),'version':copy['version']});assert mine()[0]==150
    eddy.do('POST',path+'/share',{'space_id':eddy.home},own=True,expect=422)
    for who,row in ((eddy,path),(olga,L+'transactions/'+copy['id'])):who.do('PATCH',row,{'direction':'income','version':2 if who is olga else 1},own=who is eddy,expect=422)
    eddy.do('DELETE',path+'/share',own=True);assert mine()[0]==300 and olga.get(L+'transactions')==[] and not db.query(TransactionLink).count()
    # Shared again, then deleted by the household: counts in full. Shared again, then they leave: their part stays.
    share=lambda:eddy.do('POST',path+'/share',{'space_id':eddy.home,'parts':everyone(olga,eddy)},own=True)
    again=share()['transaction_id'];olga.do('DELETE',L+'transactions/'+again,version=1);assert mine()[0]==300
    share();olga.do('DELETE',f'{S}/{olga.home}/members/{eddy.id}',confirm='true');assert mine()[0]==150;eddy.do('DELETE',path+'/share',own=True,expect=422)
    eddy.do('DELETE',path,own=True);assert len(olga.get(L+'transactions'))==1 and owed(olga)['eddy']==150
    # Only from one's own ledger into a household one may write to.
    other=vera.spend(9,'茶',own=True);vera.do('POST',f'{L}transactions/{other["id"]}/share',{'space_id':vera.home},own=True,expect=422);olga.do('POST',f'{L}transactions/{other["id"]}/share',{'space_id':olga.home},own=True,expect=404)
    here=olga.spend(9,'茶');olga.do('POST',f'{L}transactions/{here["id"]}/share',{'space_id':olga.home},expect=422)


@real
def test_the_bill_of_a_shared_foreign_purchase_also_counts_in_the_household(db,family):  # noqa: F811
    """What the card charged replaces the estimate on both sides, as long as the person belongs to the household."""
    olga,eddy=family['olga'],family['eddy'];db.add(FxRate(currency='JPY',day=now().date()-timedelta(days=2),rate=Decimal('0.2'),source='test'));db.commit()
    card=eddy.do('POST',L+'accounts',{'name':'我的卡','kind':'credit_card'},own=True)['id'];day=(now()+timedelta(hours=8)).strftime('%Y/%m/%d')
    def purchase(yen,name):tx=eddy.spend(yen,name,own=True,currency='JPY',account_id=card);eddy.do('POST',L+f'transactions/{tx["id"]}/share',{'space_id':eddy.home,'parts':everyone(olga,eddy)},own=True);return tx['id']
    def bill(name,twd):r=eddy.do('POST',L+'imports',{'account_id':card,'csv_text':f'消費日,說明,新臺幣金額\n{day},{name},{twd}\n'},own=True);assert r['results'][0]['billed'];return r
    purchase(1000,'居酒屋 渋谷');assert owed(eddy)['eddy']==100 and owed(eddy)['olga']==-100   # 1000 yen, estimated at 200
    bill('居酒屋 渋谷',206);assert owed(eddy)['eddy']==103 and owed(olga)['olga']==-103
    assert [x['amount_twd'] for x in olga.get(L+'transactions')]==[206] and '依帳單改為 NT$206' in olga.get(f'{S}/{olga.home}/events')[0]['summary']
    later=purchase(2000,'藥妝店');olga.do('DELETE',f'{S}/{olga.home}/members/{eddy.id}',confirm='true');before=owed(olga);bill('藥妝店',410)
    assert owed(olga)==before and next(x for x in eddy.get(L+'transactions',own=True) if x['id']==later)['amount_twd']==410   # gone: that ledger is not theirs to change


@real
def test_a_shown_account_does_not_tell_where_else_something_was_shared(db,family):  # noqa: F811
    olga,eddy=family['olga'],family['eddy'];card=eddy.do('POST',L+'accounts',{'name':'我的卡','kind':'credit_card'},own=True)['id'];tx=eddy.spend(300,'火鍋',own=True,account_id=card);club=eddy.do('POST',S,{'name':'社團'})['id']
    eddy.do('POST',f'{L}transactions/{tx["id"]}/share',{'space_id':club,'parts':everyone(eddy)},own=True);eddy.do('PUT',f'{L}accounts/{card}/grants',{'kind':'space','id':eddy.home,'level':'read'},own=True)
    row,=olga.get(L+'transactions',account_id=card);assert row['shared'] is None and club not in str(row)


@real
def test_hidden_transactions_count_in_balances_but_say_so(db,family):  # noqa: F811
    olga,cody=family['olga'],family['cody'];aid=olga.do('POST',L+'accounts',{'name':'驚喜基金','kind':'bank'})['id'];olga.spend(100,'求婚餐廳',account_id=aid,split={'paid_by':olga.id,'parts':everyone(olga,cody)})
    olga.do('PUT',f'{L}accounts/{aid}/grants',{'kind':'user','id':cody.id,'level':'none'});b=cody.get(L+'balances');assert owed(cody)['cody']==-50 and b['unseen']==1 and olga.get(L+'balances')['unseen']==0 and '求婚' not in str(b)+str(cody.get(f'{S}/{cody.home}/events'))


@real
def test_household_bookkeeping_in_telegram(db,family,tg,monkeypatch):  # noqa: F811
    olga,cody=family['olga'],family['cody'];phone=Phone(monkeypatch,db,cody.id);labels=lambda:[b['text'] for b in phone.buttons()]
    config=lambda **k:cody.do('PUT','/api/v1/me/telegram',{'enabled':True,'chat_id':str(phone.me),**k});make_user(db,'stranger')
    # Recorded for oneself, then shared with one button.
    assert '→' not in phone.send('火鍋 400') and '分享到「我們家」，平分' in labels();text=phone.press('分享到');assert '已分享到「我們家」，自己分攤 100 元' in text and owed(olga)['cody']==300
    assert '分享' not in phone.press('取消分享') and olga.get(L+'transactions')==[] and '分享到「我們家」，平分' in labels();phone.press('分享到');assert '已復原' in phone.press('復原') and olga.get(L+'transactions')==[] and cody.get(L+'transactions',own=True)==[]
    # Messages can go straight to the household.
    assert Person(login('stranger')).do('PUT','/api/v1/me/telegram',{'ledger':olga.home},expect=422) and config(ledger=olga.home)['ledger']==olga.home and config()['ledger']==olga.home
    text=phone.send('買菜 200');number=max(phone.messages);assert '已記支出 200 元 → 我們家' in text and '我先付，大家平分' in labels();row,=olga.get(L+'transactions');assert row['created_by']==cody.id and row['source']=='telegram'
    classify(db);assert '還沒有分類' in phone.messages[number][0]  # the background result reaches the person who wrote it
    assert 'cody 先付，分攤' in phone.press('我先付',number) and owed(olga)['cody']==150 and '餐飲／外食' in (phone.press('選分類',number),phone.press('外食',number))[1]
    assert phone.send('/owe').startswith('【我們家】\n・cody 可以收回 150 元') and 'olga → cody 50 元' in phone.last and phone.send('/month').startswith('【我們家】') and '沒有支出' in phone.send('/today 個人') and '我們家' in phone.send('/month 不存在') and '分帳' in phone.send('/owe 個人')
    assert '取消分帳' not in phone.press('取消分帳',number) and owed(olga)['cody']==0
    olga.do('DELETE',L+'transactions/'+row['id'],version=olga.get(L+'transactions')[0]['version']);assert '不在帳上' in phone.press('改分類',number)
    # Closed to them: recorded in their own ledger instead, and the buttons of the household do nothing.
    phone.send('晚餐 90');number=max(phone.messages);olga.do('PATCH',f'{S}/{olga.home}/members/{cody.id}',{'role':'viewer'});phone.press('復原',number);assert '不能由你修改' in phone.last and len(olga.get(L+'transactions'))==1
    assert '→' not in phone.send('宵夜 60') and labels()==['選分類','復原'] and [x['merchant_raw'] for x in cody.get(L+'transactions',own=True)]==['宵夜']
    olga.do('DELETE',f'{S}/{olga.home}/members/{cody.id}');assert '不在帳上' in phone.press('選分類',number) and '還沒有共用帳本' in phone.send('/owe')
