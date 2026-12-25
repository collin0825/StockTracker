// Every page on a phone 360 px wide and on a desktop, light and dark, in a real browser:
// text has enough contrast and is not too small, nothing is wider than the screen, the chosen look stays.
// Started by scripts/test-ui.sh.
import {SHOTS,check,finish,person,problems} from './person.js'

const PAGES='wealth,ledger,reminders,review,imports,advisor,ledger-settings,family,overview,research,strategies,screener,scorecard,backtests,paper,monitor,reports,agents,sources,schedules,models,mcp,telegram-bots,storage,users,account,telegram'.split(',')

/** Runs in the page: what is hard to read or does not fit, one line for each kind. */
function audit(){
  const numbers=c=>{const m=(c.match(/[\d.]+/g)||[]).map(Number);return [m[0]||0,m[1]||0,m[2]||0,m[3]??1]}
  const over=(a,b)=>[0,1,2].map(i=>a[i]*a[3]+b[i]*(1-a[3])).concat(1)
  const light=c=>{const f=v=>{v/=255;return v<=.03928?v/12.92:((v+.055)/1.055)**2.4};return .2126*f(c[0])+.7152*f(c[1])+.0722*f(c[2])}
  const found=new Set(),dialog=document.querySelector('dialog[open]'),root=dialog||document.body,texts=document.createTreeWalker(root,NodeFilter.SHOW_TEXT)
  while(texts.nextNode()){
    const words=texts.currentNode.textContent.trim(),e=texts.currentNode.parentElement
    if(!words||e.closest('script,style,option,:disabled,.chart')||!e.checkVisibility({opacityProperty:true,visibilityProperty:true}))continue
    const range=document.createRange();range.selectNodeContents(texts.currentNode);const box=range.getBoundingClientRect()
    if(!box.width||box.right<=0||box.left>=innerWidth)continue
    const style=getComputedStyle(e),size=parseFloat(style.fontSize),layers=[];let seen=1,behind=[255,255,255,1]
    for(let p=e;p;p=p===dialog?null:p.parentElement){const s=getComputedStyle(p),c=numbers(s.backgroundColor);seen*=Number(s.opacity);if(c[3]>0)layers.push(c);if(c[3]===1)break}
    for(const layer of layers.reverse())behind=over(layer,behind)
    const ink=numbers(e.closest('svg')?style.fill:style.color);ink[3]*=seen
    const [hi,lo]=[light(over(ink,behind)),light(behind)].sort((a,b)=>b-a),ratio=(hi+.05)/(lo+.05),large=size>=24||size>=18.66&&Number(style.fontWeight)>=600
    const where=`${e.tagName.toLowerCase()}.${String(e.className?.baseVal??e.className).trim().replace(/ +/g,'.')}`
    if(ratio<(large?3:4.5))found.add(`contrast ${ratio.toFixed(2)} in ${where}`)
    if(size<12)found.add(`${size}px writing in ${where}`)
  }
  if(document.documentElement.scrollWidth>innerWidth+1||dialog&&dialog.scrollWidth>dialog.clientWidth+1)found.add('wider than the screen')
  return [...found]
}
const show=(who,theme)=>who.page.evaluate(t=>{localStorage.setItem('theme',t);window.applyTheme()},theme)
const now=who=>who.page.evaluate(()=>({theme:document.documentElement.dataset.theme,back:getComputedStyle(document.body).backgroundColor,bars:[...document.querySelectorAll('meta[name=theme-color]')].map(x=>x.content).join()}))

async function tour(name,width){
  const who=await person(name,width),bad=[]
  await who.page.emulateMediaFeatures([{name:'prefers-reduced-motion',value:'reduce'}])   // colours that fade over would be measured halfway
  const look=async where=>{for(const theme of ['light','dark']){await show(who,theme);for(const x of await who.page.evaluate(audit))bad.push(`${where} ${theme}: ${x}`)}}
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
  const [phone]=await Promise.all([tour('phone look',360),tour('desktop look',1280)])

  // ---------- the choice ----------
  const me=await person('choice',1280);await me.page.emulateMediaFeatures([{name:'prefers-color-scheme',value:'dark'}])
  check((await now(me)).theme==='dark','follows the device at first')
  await me.api('/auth/login','POST',{username:'helper',password:process.env.INITIAL_ADMIN_PASSWORD});await me.reload();await me.open('wealth');await me.page.waitForSelector('.chart canvas')
  const corner=()=>me.page.evaluate(()=>[...document.querySelector('.chart canvas').getContext('2d').getImageData(3,3,1,1).data].slice(0,3).join())
  check(await me.until(async()=>await corner()==='30,30,34'),'the chart is dark as well')
  await me.open('account');await me.press('淺色');let x=await now(me)
  check(x.theme==='light'&&x.back==='rgb(246, 246, 243)'&&x.bars==='#f6f6f3,#f6f6f3','light on a dark device, with the bar of the phone')
  await me.open('wealth');check(await me.until(async()=>await corner()==='255,255,255'),'the chart follows')
  await me.reload();check((await now(me)).theme==='light','the choice is still there after opening again')
  await me.open('account');await me.press('跟隨系統');check((await now(me)).theme==='dark','back to the device')
  await me.page.emulateMediaFeatures([{name:'prefers-color-scheme',value:'light'}]);check(await me.until(async()=>(await now(me)).theme==='light'),'changes with the device while open')
}catch(e){console.log(e);problems.push(e.message)}
await finish()
