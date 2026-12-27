// Captures clean documentation screenshots (docs/screenshots/*.jpg) using fictional demo data only.
// Run via `sh scripts/screenshots.sh` (never against a real database or wealth-os-dev).
import {stat} from 'node:fs/promises'
import {SHOTS,check,finish,person,problems,show,wait} from './person.js'
import {household,newcomer,past,research,signIn} from './life.js'

const OUT=process.env.OUT||SHOTS
const local=days=>{const d=new Date(Date.now()+8*36e5-days*864e5);return d.toISOString().slice(0,10)}
const at=(days,time)=>new Date(`${local(days)}T${time}:00+08:00`).toISOString()
const DAY=Number(local(0).slice(8))-1

const SPENT=[
  [0,'08:15','早餐店蛋餅豆漿',85,'外食','cash'],
  [0,'12:30','悠遊卡加值',500,'大眾運輸','cash'],
  [1,'11:15','全聯福利中心',1260,'生鮮雜貨','card'],
  [1,'13:10','星巴克',165,'飲料咖啡','card'],
  [1,'19:30','7-ELEVEN',145,'','cash'],
  [2,'21:10','台灣大車隊',280,'計程車','card'],
  [3,'19:00','鼎泰豐',1480,'外食','card'],
  [4,'10:00','影音訂閱月費',390,'影音訂閱','card'],
  [5,'14:20','中油直營站',1350,'油資停車','card'],
  [8,'09:00','房租',18000,'房租房貸','bank'],
  [10,'16:40','無印良品',3420,'服飾','card'],
  [13,'08:20','早餐店',95,'外食','cash'],
  [15,'11:00','台電電費',1420,'水電瓦斯','bank'],
  [17,'20:05','家樂福',2210,'日用品','card'],
  [19,'13:00','牛肉麵',260,'外食','cash'],
  [21,'15:30','誠品書店',860,'教育學習','card'],
]

async function demoMoney(who){
  const account=async body=>(await who.api('/ledger/accounts','POST',body)).id
  const ids={
    bank:await account({name:'薪轉帳戶',kind:'bank',opening_balance:'268000',opening_date:local(90)}),
    cash:await account({name:'現金',kind:'cash',opening_balance:'8000',opening_date:local(90)}),
    card:await account({name:'國泰 CUBE 卡',kind:'credit_card',opening_balance:'0',statement_day:20,due_day:28,remind_due:true}),
    stock:await account({name:'證券交割戶',kind:'securities',opening_balance:'120000',opening_date:local(90)}),
    usd:await account({name:'美元帳戶',kind:'bank',currency:'USD',opening_balance:'1500',opening_date:local(90)}),
  }
  const categories=await who.api('/ledger/categories'),find=n=>categories.find(c=>c.name===n)?.id||null
  for(const [name,budget] of [['餐飲',9000],['居住',20000],['交通',3500],['購物',8000],['娛樂',3000]]){
    const c=categories.find(x=>x.name===name&&!x.parent_id)
    if(c)await who.api('/ledger/categories/'+c.id,'PUT',{name:c.name,parent_id:null,kind:c.kind,monthly_budget:budget,description:c.description,sort:c.sort,archived:false,version:c.version})
  }
  for(const [ago,time,merchant,amount,category,where] of SPENT){
    const occurred=ago===0&&at(0,time)>new Date().toISOString()?new Date().toISOString():at(Math.min(ago,DAY),time)
    await who.api('/ledger/transactions','POST',{amount:String(amount),merchant,direction:'expense',account_id:ids[where],category_id:find(category),occurred_at:occurred})
  }
  await who.api('/ledger/transactions','POST',{amount:'62000',merchant:'公司薪資',direction:'income',account_id:ids.bank,category_id:find('薪資'),occurred_at:at(DAY,'09:00')})
  for(const [code,quantity,avg_cost] of [['9101',2000,38],['9106',1000,81.5],['9111',3000,104]]){
    await who.api('/wealth/holdings','PUT',{instrument_id:code,quantity,avg_cost})
  }
  for(const [name,days,amount,repeat] of [
    ['中華電信手機費',0,699,'monthly'],
    ['房租',5,18000,'monthly'],
    ['自來水費',12,520,'bimonthly'],
    ['牌照稅',40,11230,'yearly'],
  ]){
    await who.api('/reminders','POST',{name,amount:String(amount),due_on:local(-days),repeat})
  }
}

async function snap(who,file,{height=900,quality=82,fullPage=false}={}){
  const cur=who.page.viewport()
  if(cur.height!==height)await who.page.setViewport({...cur,height})
  await show(who,'light')
  await who.page.emulateMediaFeatures([{name:'prefers-reduced-motion',value:'reduce'}])
  await who.quiet()
  await wait(300)
  const dest=`${OUT}/${file}`
  await who.page.screenshot({path:dest,type:'jpeg',quality,fullPage})
  const kb=Math.round((await stat(dest)).size/1024)
  check(kb<=200,`${file} (${kb} KB)`)
}

try{
  const first=await person('first',1280);await signIn(first,'helper')
  const lin=await person('lin',1280),yu=await person('yu',1280)
  await newcomer(first,lin,'lin','林小明','admin')
  await newcomer(first,yu,'yuki','美美','member')
  await demoMoney(lin)
  await research(lin)
  await household(lin,yu,null)
  await first.close();await yu.close()

  // Intercept only the 1-year net worth curve (so total net worth chart has rich history) and clean delivery status.
  await lin.page.setRequestInterception(true)
  lin.page.on('request',async r=>{
    const url=r.url()
    if(url.includes('/wealth/overview')&&!url.includes('real=1')){
      const answer=await lin.page.evaluate(async u=>(await fetch(u)).json(),url+'&real=1').catch(()=>null)
      if(!answer?.series)return r.continue()
      const last=answer.series.at(-1),end=Date.parse(last.date)
      answer.series=Array.from({length:366},(_,i)=>{
        const left=(365-i)/365,wave=Math.sin(i/9)*.012+Math.sin(i/23)*.02,worth=Math.round(last.net_worth*(1-left*.24+wave))
        return {...last,date:new Date(end-(365-i)*864e5).toISOString().slice(0,10),net_worth:i===365?last.net_worth:worth,liabilities:Math.round(last.liabilities*(.5+(i%30)/40))}
      })
      return r.respond({contentType:'application/json',body:JSON.stringify(answer)}).catch(()=>{})
    }
    if(url.endsWith('/api/v1/research-flows')&&r.method()==='GET'){
      const answer=await lin.page.evaluate(async u=>(await fetch(u)).json(),url+'?real=1').catch(()=>null)
      if(answer){
        answer.delivery_recipients=[{id:'demo',name:'林小明'}]
        return r.respond({contentType:'application/json',body:JSON.stringify(answer)}).catch(()=>{})
      }
    }
    return r.continue()
  })

  // 1. 首頁總覽（電腦）
  await lin.reload();await lin.open('home')
  await lin.sees(['總淨資產','現金與存款'],'home ready')
  await lin.page.waitForSelector('.worth-chart svg')
  await snap(lin,'wealth.jpg',{height:940})

  // 2. 首頁總覽（手機）
  const phone=await person('phone',390)
  await signIn(phone,'lin');await past(phone);await phone.reload();await phone.open('home')
  await phone.sees(['總淨資產'],'phone home ready')
  await phone.page.waitForSelector('.worth-chart svg')
  await snap(phone,'phone.jpg',{height:844})
  await phone.close()

  // 3. 記帳總覽
  await lin.open('ledger')
  await lin.sees(['全聯福利中心','鼎泰豐'],'ledger ready')
  await snap(lin,'ledger.jpg',{height:940})

  // 4. 記一筆
  await lin.page.evaluate(()=>[...document.querySelectorAll('.sidebar .button')].find(x=>x.checkVisibility()).click())
  await lin.page.waitForSelector('dialog .entry-amount input')
  await lin.fill('dialog .entry-amount input','165')
  await lin.fill('dialog input','星巴克',1)
  await snap(lin,'quick-entry.jpg',{height:820})

  // 5. 拍收據後的確認與修改品項
  const fileIn=await lin.page.$('dialog input[type=file]')
  await fileIn.uploadFile(`${SHOTS}/receipt-first.jpg`)
  await lin.sees(['發票 AB12345678','3 個品項'],'receipt scanned','dialog .entry-receipt')
  await lin.fill('dialog input','街角文具',1)
  await lin.page.click('dialog .entry-receipt details summary')
  await lin.page.waitForSelector('dialog .receipt-item-name')
  await snap(lin,'receipt-edit.jpg',{height:920})
  await lin.page.click('dialog button[aria-label="關閉"]')
  await lin.done()

  // 6. 提醒
  await lin.open('reminders')
  await lin.sees(['中華電信手機費','房租'],'reminders ready')
  await snap(lin,'reminders.jpg',{height:820})

  // 7. 個股研究（有 K 線圖與均線）
  await lin.open('research/stock')
  await lin.page.waitForSelector('.chart canvas')
  await wait(400)
  await snap(lin,'research.jpg',{height:920})

  // 8. 研究報告
  await lin.open('research/reports')
  await lin.sees(['台股研究','手動整理一次'],'reports ready')
  await snap(lin,'reports.jpg',{height:920})

  // 9. 手動整理一次（勾選「整理完寄到 Telegram」並開啟確認視窗）
  await lin.page.select('.manual-refresh select','event-holiday')
  await lin.page.click('.manual-refresh input[type=checkbox]')
  await lin.press('手動整理一次','.manual-refresh')
  await lin.page.waitForSelector('dialog.ask')
  await snap(lin,'manual-refresh.jpg',{height:820})
  await lin.press('取消','dialog.ask')
  await lin.done()

  // 10. AI 與流程：流程頁（此拋棄式環境沒有啟動 scheduler、worker-data 與 Telegram bot，開啟設定只為呈現正常運作畫面）
  await lin.api('/settings/scheduler','PUT',{enabled:true})
  await lin.open('ai/flows')
  await lin.sees(['盤前研究','盤後研究','休市日整理','暫停全部'],'flows ready')
  await snap(lin,'flows.jpg',{height:940})

  // 11. AI 與流程：編排頁
  await lin.open('ai/flows/event-preopen/edit')
  await lin.sees(['下載','綜合研判'],'flow editor ready')
  await lin.page.evaluate(()=>[...document.querySelectorAll('main button')].find(x=>x.innerText.includes('綜合研判'))?.click())
  await wait(250)
  await snap(lin,'flow-editor.jpg',{height:980})

  // 12. 系統管理（資料來源與網站）
  await lin.open('settings/admin/sources')
  await lin.sees(['資料來源與網站','同步免費來源'],'admin sources ready')
  await snap(lin,'admin.jpg',{height:900})

  await lin.close()
}catch(e){console.log(e);problems.push(e.message)}
await finish()
