// A made-up household for the pages that are looked at: a month of money, shares, bills, and four people who may do different things.
import {wait} from './person.js'

const PASSWORD='sunny-window-42'
const local=days=>{const d=new Date(Date.now()+8*36e5-days*864e5);return d.toISOString().slice(0,10)}
const at=(days,time)=>new Date(`${local(days)}T${time}:00+08:00`).toISOString()
const DAY=Number(local(0).slice(8))-1   // days of this month that are over
// [days ago, time, merchant, amount, category, account]
const SPENT=[[0,'08:10','早餐店蛋餅豆漿',85,'外食','cash'],[0,'12:30','悠遊卡加值',500,'大眾運輸','cash'],[1,'11:15','全聯福利中心',1260,'生鮮雜貨','card'],[1,'12:30','星巴克',165,'飲料咖啡','card'],[1,'19:30','7-ELEVEN 台北車站門市',145,'','cash'],[2,'21:10','台灣大車隊',280,'計程車','card'],[3,'19:00','鼎泰豐',1480,'外食','card'],[4,'10:00','Netflix 月費',390,'影音訂閱','card'],[5,'14:20','中油直營站',1350,'油資停車','card'],[8,'09:00','房租',18000,'房租房貸','bank'],[10,'16:40','MUJI 無印良品',3420,'服飾','card'],[13,'08:20','早餐店',95,'外食','cash'],[15,'11:00','台電電費',1420,'水電瓦斯','bank'],[17,'20:05','家樂福',2210,'日用品','card'],[19,'13:00','牛肉麵',260,'外食','cash'],[21,'15:30','一間名字特別長的獨立書店與咖啡複合空間',860,'教育學習','card']]

/** Signs a new person in on this screen, with a password of their own. Whoever is there already (a copy that was kept) only signs in. */
export async function newcomer(boss,who,username,display_name,role,disabled_scopes=[]){
  if(await who.page.evaluate(async(username,password)=>(await fetch('/api/v1/auth/login',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'wos'},body:JSON.stringify({username,password})})).ok,username,PASSWORD))return
  const made=await boss.api('/auth/users','POST',{username,display_name,role,password:PASSWORD+'-first',disabled_scopes})
  await who.api('/auth/login','POST',{username,password:PASSWORD+'-first'})
  await who.api('/auth/me/password','POST',{current_password:PASSWORD+'-first',new_password:PASSWORD})
}
export const signIn=(who,username)=>who.api('/auth/login','POST',{username,password:username==='helper'?process.env.INITIAL_ADMIN_PASSWORD:PASSWORD})

/** Fills the ledger of whoever is signed in on this screen. Answers the ids of the accounts. */
export async function money(who,{shares=true}={}){
  if((await who.api('/ledger/accounts')).length)return
  const account=async body=>(await who.api('/ledger/accounts','POST',body)).id
  const ids={bank:await account({name:'薪轉帳戶',kind:'bank',opening_balance:'268000',opening_date:local(90)}),cash:await account({name:'現金',kind:'cash',opening_balance:'8000',opening_date:local(90)}),card:await account({name:'國泰 CUBE 卡',kind:'credit_card',opening_balance:'0',statement_day:20,due_day:28,remind_due:true}),stock:await account({name:'證券交割戶',kind:'securities',opening_balance:'120000',opening_date:local(90)}),usd:await account({name:'美元帳戶',kind:'bank',currency:'USD',opening_balance:'1500',opening_date:local(90)})}
  const categories=await who.api('/ledger/categories'),find=n=>categories.find(c=>c.name===n)?.id||null
  for(const [name,budget] of [['餐飲',9000],['居住',20000],['交通',3500],['購物',8000],['娛樂',3000]]){const c=categories.find(x=>x.name===name&&!x.parent_id);if(c)await who.api('/ledger/categories/'+c.id,'PUT',{name:c.name,parent_id:null,kind:c.kind,monthly_budget:budget,description:c.description,sort:c.sort,archived:false,version:c.version})}
  for(const [ago,time,merchant,amount,category,where] of SPENT)await who.api('/ledger/transactions','POST',{amount:String(amount),merchant,direction:'expense',account_id:ids[where],category_id:find(category),occurred_at:ago===0&&at(0,time)>new Date().toISOString()?new Date().toISOString():at(Math.min(ago,DAY),time)})
  await who.api('/ledger/transactions','POST',{amount:'62000',merchant:'公司薪資',direction:'income',account_id:ids.bank,category_id:find('薪資'),occurred_at:at(DAY,'09:00')})
  if(shares)for(const [code,quantity,avg_cost] of [['9101',2000,38],['9106',1000,81.5],['9111',3000,104]])await who.api('/wealth/holdings','PUT',{instrument_id:code,quantity,avg_cost})
  for(const [name,days,amount,repeat] of [['中華電信手機費',0,699,'monthly'],['房租',5,18000,'monthly'],['一個很長的名稱，用來確認手機上的提醒不會超出畫面',3,null,'none'],['牌照稅',40,11230,'yearly']])await who.api('/reminders','POST',{name,amount:amount&&String(amount),due_on:local(-days),repeat})
  return ids
}
/** A ledger of this person's household, joined by another, and by one who only looks on. */
export async function household(owner,member,guest){
  if((await owner.api('/spaces')).some(x=>x.name==='我們家'))return
  const home=(await owner.api('/spaces','POST',{name:'我們家'})).id,invite=await owner.api(`/spaces/${home}/invites`,'POST',{role:'editor'})
  await member.api('/spaces/invites/accept','POST',{token:invite.token})
  const wallet=(await owner.api('/ledger/accounts?space='+home,'POST',{name:'共同基金',kind:'bank',opening_balance:'50000'})).id,people=(await owner.api('/spaces')).find(x=>x.id===home).members.map(m=>m.user_id)
  for(const [ago,merchant,amount,by] of [[1,'大賣場',2400,0],[3,'瓦斯費',900,1],[6,'火鍋',1800,0]])await owner.api('/ledger/transactions?space='+home,'POST',{amount:String(amount),merchant,direction:'expense',account_id:wallet,occurred_at:at(Math.min(ago,DAY),'19:00'),split:{paid_by:people[by],method:'equal',parts:people.map(user_id=>({user_id}))}})
  if(guest)await guest.api('/spaces/invites/accept','POST',{token:(await owner.api(`/spaces/${home}/invites`,'POST',{role:'viewer'})).token})
  return home
}
export {wait}

/** Waits for a job in the background, and answers what came of it. */
export async function done(who,job){for(let i=0;i<200;i++,await wait(300)){const x=await who.api('/jobs/'+job.id);if(x.status==='succeeded')return x.result;if(!['pending','running'].includes(x.status))throw new Error(job.kind+': '+x.error)}throw new Error(job.kind+' never ended')}
/** Shares to follow, a strategy that finds something, a back-test, an account with practice money, prices to watch and a report (market.py). */
export async function research(who){
  if((await who.api('/paper/accounts')).length)return
  const as_of=(await who.api('/market/flows')).sessions.last,spec=(await who.api('/strategies'))[0].spec
  for(const id of ['TWSE:9101','TWSE:9102','TPEX:9104','TWSE:9105','TWSE:9109'])await who.api(`/instruments/${id}/watch`,'PATCH',{watched:true})
  const mine=await who.api('/strategies','POST',{name:'站上均線而且有量',description:'測試用的條件，讓每一種狀態都看得到',enabled:true,spec:{...spec,universe:'all',mode:'any',min_score:30,min_turnover:3e8,factors:[{factor:'trend',op:'gte',threshold:1,weight:60,required:true},{factor:'volume_ratio',op:'gte',threshold:1.2,weight:25,required:false},{factor:'revenue_yoy',op:'between',threshold:5,upper:60,weight:15,required:false}]}})
  await done(who,await who.api(`/strategies/${mine.id}/runs`,'POST',{as_of}))
  await done(who,await who.api('/backtests','POST',{instrument_id:'TWSE:9103',strategy:'breakout',fast:20,slow:60,allow_unverified_events:true}))
  await done(who,await who.api('/backtests','POST',{instrument_id:'TWSE:9101',strategy:'ma_cross',fast:5,slow:20,initial_cash:1000000,commission_bps:14.25,sell_tax_bps:30,slippage_bps:10,lot_size:1000,allocation:.9,max_volume_fraction:.01,allow_unverified_events:true}))
  const account=(await who.api('/paper/accounts','POST',{name:'練習帳戶',initial_cash:1000000})).id
  await who.api(`/paper/accounts/${account}/orders`,'POST',{instrument_id:'TWSE:9106',side:'buy',quantity:1000,reason:'突破前高，量也跟上'})
  await who.api('/notes','POST',{instrument_id:'TWSE:9101',content:'看營收能不能連三個月成長。\n跌破季線就算想法錯了。'})
  for(const [instrument_id,direction,price] of [['TWSE:9101','above',30],['TWSE:9102','below',44.5]])await who.api('/alert-rules','POST',{instrument_id,direction,price,cooldown_minutes:30})
  await done(who,await who.api('/monitor/quotes','POST',{instrument_id:'TWSE:9101',price:39.5,event_time:new Date().toISOString(),mode:'replay'}))
  await done(who,await who.api('/reports','POST'))
}
// What only weeks of evenings bring: put into what the server answers, so that these pages are not looked at empty.
const LATER={
 '/paper/accounts':x=>{const a=x[0];if(!a)return;a.positions=[{id:1,instrument_id:'TWSE:9101',quantity:2000,cost:71200,market_value:79800},{id:2,instrument_id:'TPEX:9104',quantity:3000,cost:201500,market_value:188700}];a.cash=727300;a.equity=995800;const past=(id,instrument_id,side,quantity,status,days,more)=>({id,instrument_id,side,quantity,status,submitted_at:at(days,'20:10'),reason:'',fees:0,fill_price:null,...more});a.orders.push(past('o1','TWSE:9101','buy',2000,'filled',9,{fill_price:35.55,fees:102,reason:'回檔到月線'}),past('o2','TPEX:9104','buy',3000,'filled',6,{fill_price:67.1,fees:287}),past('o3','TWSE:9120','buy',90000,'rejected',4,{reason:'想試試看錢不夠時會怎樣'}))},
 '/strategy-scorecard':(x,s)=>{x.groups=s.slice(0,2).flatMap((a,n)=>[5,10,20].map(horizon=>({strategy_id:a.id,version:a.version,horizon,engine_version:'1',evaluated:n?12:44-horizon,pending:horizon/5,untradeable:0,sample_status:n||horizon===20?'insufficient':'sufficient',mean_net_return:(n?-1:1)*horizon*.0011,win_rate:n||horizon===20?null:.561,worst_drawdown:-.004*horizon,mean_excess_return:n?null:.0007*horizon})))},
 '/strategy-signals':(x,s)=>{for(let i=0;i<12;i++)x.push({id:'s'+i,strategy_id:s[i%2].id,version:s[i%2].version,instrument_id:'TWSE:91'+['01','02','05','06'][i%4],signal_date:local(10+i),snapshot:{row:{score:88.4-i}},outcomes:i<2?[]:[5,10,20].map(horizon=>horizon===20?{horizon,status:'pending'}:{horizon,status:'evaluated',result:{net_return:(i%3-1)*.021}})})},
 '/reports':x=>{const r=x.reports[0];if(!r)return;r.evidence.route_attempts=[{location:'local',status:'invalid_claims',why:'AI 寫了證據裡沒有的數字'},{location:'cloud',status:'timeout',why:'到截止時間還沒有寫完'}];x.deliveries=[{id:'d1',report_id:r.id,created_at:at(0,'05:30'),status:'sent',message_ids:[1,2],error:''},{id:'d2',report_id:'x',created_at:at(1,'05:30'),status:'unknown',message_ids:[1],error:'外部交付未確認，請核對 Telegram，避免盲目重送。'}]}}

/** A year of evenings, which no request can write: put into what the server answers about the wealth of whoever is signed in here.
    change(answer) may alter more of it, for situations that would take long to live through; no change (null): the server is out of order. */
export async function past(who,change=()=>{}){
  who.change=change;if(who.past)return;who.past=true;await who.page.setRequestInterception(true)
  who.page.on('request',async r=>{
    const url=new URL(r.url()),later=LATER[url.pathname.replace('/api/v1','')]
    if(later&&r.method()==='GET'&&!url.search){const [answer,s]=await who.page.evaluate(async u=>Promise.all([u+'?real=1','/api/v1/strategies'].map(async x=>(await fetch(x)).json())),r.url()).catch(()=>[]);if(!s?.length)return r.continue();later(answer,s);return r.respond({contentType:'application/json',body:JSON.stringify(answer)}).catch(()=>{})}
    if(!r.url().includes('/wealth/overview')||r.url().includes('real=1'))return r.continue()
    const answer=await who.page.evaluate(async u=>(await fetch(u)).json(),r.url()+'&real=1').catch(()=>null);if(!answer?.series)return r.continue()
    if(!who.change)return r.respond({status:503,contentType:'application/json',body:'{"detail":"伺服器暫時不能用"}'})
    const now=answer.series.at(-1),end=Date.parse(now.date);answer.series=Array.from({length:366},(_,i)=>{const left=(365-i)/365,wave=Math.sin(i/9)*.012+Math.sin(i/23)*.02,worth=i===365?now.net_worth:Math.round(now.net_worth*(1-left*.24+wave));return {...now,date:new Date(end-(365-i)*864e5).toISOString().slice(0,10),net_worth:worth,liabilities:Math.round(now.liabilities*(.5+(i%30)/40))}})
    who.change(answer);r.respond({contentType:'application/json',body:JSON.stringify(answer)}).catch(()=>{})
  })
}
