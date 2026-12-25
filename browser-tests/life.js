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

/** A year of evenings, which no request can write: put into what the server answers about the wealth of whoever is signed in here.
    change(answer) may alter more of it, for situations that would take long to live through; no change (null): the server is out of order. */
export async function past(who,change=()=>{}){
  who.change=change;if(who.past)return;who.past=true;await who.page.setRequestInterception(true)
  who.page.on('request',async r=>{
    if(!r.url().includes('/wealth/overview')||r.url().includes('real=1'))return r.continue()
    const answer=await who.page.evaluate(async u=>(await fetch(u)).json(),r.url()+'&real=1').catch(()=>null);if(!answer?.series)return r.continue()
    if(!who.change)return r.respond({status:503,contentType:'application/json',body:'{"detail":"伺服器暫時不能用"}'})
    const now=answer.series.at(-1),end=Date.parse(now.date);answer.series=Array.from({length:366},(_,i)=>{const left=(365-i)/365,wave=Math.sin(i/9)*.012+Math.sin(i/23)*.02,worth=i===365?now.net_worth:Math.round(now.net_worth*(1-left*.24+wave));return {...now,date:new Date(end-(365-i)*864e5).toISOString().slice(0,10),net_worth:worth,liabilities:Math.round(now.liabilities*(.5+(i%30)/40))}})
    who.change(answer);r.respond({contentType:'application/json',body:JSON.stringify(answer)}).catch(()=>{})
  })
}
