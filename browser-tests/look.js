// Every page on a phone 360 px wide and on a desktop, light and dark, in a real browser:
// text has enough contrast and is not too small, nothing is wider than the screen, the chosen look stays.
// Started by scripts/test-ui.sh.
import {SHOTS,check,finish,person,problems,show} from './person.js'

const PAGES='wealth,ledger,reminders,review,imports,advisor,ledger-settings,family,overview,research,flows,strategies,screener,scorecard,backtests,paper,monitor,reports,agents,sources,schedules,models,mcp,telegram-bots,storage,users,account,telegram'.split(',')

const now=who=>who.page.evaluate(()=>({theme:document.documentElement.dataset.theme,back:getComputedStyle(document.body).backgroundColor,bars:[...document.querySelectorAll('meta[name=theme-color]')].map(x=>x.content).join()}))

async function tour(name,width){
  const who=await person(name,width),bad=[]
  const look=async where=>bad.push(...await who.looks(where))
  await look('login')
  await who.api('/auth/login','POST',{username:'helper',password:process.env.INITIAL_ADMIN_PASSWORD});await who.reload()
  for(const page of PAGES){await who.open(page);await look(page)}
  await who.open('ledger');await who.page.evaluate(()=>[...document.querySelectorAll('.bottom-nav .add,main .button')].find(x=>x.checkVisibility()&&(x.className==='add'||x.innerText.includes('新增交易'))).click())
  await who.page.waitForSelector('.entry');await look('entry form')
  await who.reload();await who.open('reminders');await who.press('新增提醒','main');await who.page.waitForSelector('dialog .day-choice');await look('reminder form')
  if(bad.length)await who.page.screenshot({path:`${SHOTS}/failed-${name}.png`})
  check(!bad.length,`${name}: ${PAGES.length+3} screens in both looks can be read and fit`+bad.map(x=>'\n       '+x).join(''))
  return who
}

try{
  const first=await person('first',1280);await first.api('/auth/login','POST',{username:'helper',password:process.env.INITIAL_ADMIN_PASSWORD})
  const wallet=(await first.api('/ledger/accounts','POST',{name:'錢包',kind:'cash',opening_balance:'5000'})).id
  for(const [amount,merchant,direction] of [[120,'早餐店','expense'],[980,'超市','expense'],[3000,'禮金','income']])await first.api('/ledger/transactions','POST',{amount:String(amount),merchant,direction,account_id:wallet,occurred_at:new Date().toISOString()})
  await first.api('/ledger/accounts','POST',{name:'信用卡',kind:'credit_card',statement_day:20,due_day:15,remind_due:true})
  for(const [name,days,repeat] of [['房租',0,'monthly'],['一個很長的名稱，用來確認手機上的提醒不會超出畫面',3,'none'],['牌照稅',40,'yearly']])await first.api('/reminders','POST',{name,amount:'15000',due_on:new Date(Date.now()+8*36e5+days*864e5).toISOString().slice(0,10),repeat})
  const [phone,desk]=await Promise.all([tour('phone look',360),tour('desktop look',1280)])

  // ---------- 籌碼流向: the drawing, the list and the page of a stock say the same (market.py) ----------
  for(const who of [phone,desk]){
    await who.reload();await who.open('flows');await who.page.waitForSelector('.flow-chart circle')
    const facts=await who.api('/market/flows?who=foreign'),group=facts.groups[2],top=group.top[0],shown=()=>who.text('.flow-group')
    await who.press('外資','.page-tabs');check(await who.until(async()=>(await who.text()).includes('產業買賣超｜外資')&&(await who.page.$$('.flow-chart circle')).length===8),`${who.name}: one bubble for each industry`)
    const spot=await who.page.evaluate(()=>{const c=[...document.querySelectorAll('.flow-chart circle.sold')].sort((a,b)=>b.getAttribute('r')-a.getAttribute('r'))[0];c.scrollIntoView({block:'center'});const r=c.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]})
    if(who===phone)await who.page.touchscreen.tap(...spot);else await who.page.mouse.click(...spot)
    check(await who.until(async()=>/近 20 日\s+−/.test(await shown())),`${who.name}: a hollow bubble opens an industry that was sold`)
    await who.press(group.name,'.flow-industries');check(await who.until(async()=>(await shown()).startsWith(group.name)&&(await who.page.$$('.flow-chart circle.chosen')).length===1),`${who.name}: the list chooses the bubble as well`)
    await who.page.evaluate(code=>[...document.querySelectorAll('.flow-group button')].find(x=>x.innerText.includes(code)).click(),top.code);await who.page.waitForSelector('.flow-people')
    const mine=(await who.api(`/instruments/${top.id}/flows`)).summary.foreign.sum5;check(mine===top.shares5&&(await who.text('.flow-people')).includes(Math.round(Math.abs(mine)/1000).toLocaleString('en-US')),`${who.name}: the stock shows the same five days`)
  }

  // The same page before enough days are there: says what is missing and draws nothing.
  const facts=await desk.api('/market/flows'),few={...facts,groups:[],sessions:{...facts.sessions,have:17,missing:3,ready:false,gap:facts.sessions.first},progress:{waiting:4,failed:1}},early=await person('early',360)
  await early.api('/auth/login','POST',{username:'helper',password:process.env.INITIAL_ADMIN_PASSWORD});await early.page.setRequestInterception(true)
  early.page.on('request',r=>r.url().includes('/market/flows')?r.respond({contentType:'application/json',body:JSON.stringify(few)}):r.continue())
  await early.reload();await early.open('flows');await early.sees(['還差 3 個交易日的資料','要有 20 個連續交易日','目前連續的有 17 天','還有 4 個工作'],'told how many days are missing')
  const odd=await early.looks('few days');check(!odd.length&&!await early.page.$('.flow-chart'),`early: nothing is drawn${odd.map(x=>'\n       '+x).join('')}`)

  // ---------- the choice ----------
  const me=await person('choice',1280);await me.page.emulateMediaFeatures([{name:'prefers-color-scheme',value:'dark'}])
  check((await now(me)).theme==='dark','follows the device at first')
  await me.api('/auth/login','POST',{username:'helper',password:process.env.INITIAL_ADMIN_PASSWORD});await me.reload();await me.open('wealth');await me.page.waitForSelector('.chart canvas')
  const corner=()=>me.page.evaluate(()=>{const c=document.querySelector('.chart canvas');return c&&[...c.getContext('2d').getImageData(3,3,1,1).data].slice(0,3).join()})   // null until the page has drawn it
  check(await me.until(async()=>await corner()==='30,30,34'),'the chart is dark as well')
  await me.open('account');await me.press('淺色');let x=await now(me)
  check(x.theme==='light'&&x.back==='rgb(246, 246, 243)'&&x.bars==='#f6f6f3,#f6f6f3','light on a dark device, with the bar of the phone')
  await me.open('wealth');check(await me.until(async()=>await corner()==='255,255,255'),'the chart follows')
  await me.reload();check((await now(me)).theme==='light','the choice is still there after opening again')
  await me.open('account');await me.press('跟隨系統');check((await now(me)).theme==='dark','back to the device')
  await me.page.emulateMediaFeatures([{name:'prefers-color-scheme',value:'light'}]);check(await me.until(async()=>(await now(me)).theme==='light'),'changes with the device while open')
}catch(e){console.log(e);problems.push(e.message)}
await finish()
