// Two people share a ledger, in a real browser: one at a desk, one on a phone 360 px wide.
// invite → join → record → split → pay back → hidden account → share one's own purchase → remove a member.
// Started by scripts/test-ui.sh against an empty copy of the application.
import puppeteer from 'puppeteer-core'

const BASE=process.env.BASE_URL,FIRST_PASSWORD=process.env.INITIAL_ADMIN_PASSWORD,SHOTS=process.env.SHOTS
const LEDGER_PAGES=['wealth','ledger','review','imports','advisor','ledger-settings','family','telegram']
const problems=[]
const wait=ms=>new Promise(r=>setTimeout(r,ms))
const check=(ok,what)=>{console.log(ok?'ok  ':'BAD ',what);if(!ok)problems.push(what)}

const browser=await puppeteer.launch({executablePath:process.env.CHROME||'/usr/bin/chromium',args:['--no-sandbox','--disable-dev-shm-usage','--disable-gpu','--lang=zh-TW']})

async function person(name,width){
  const phone=width<500,page=await (await browser.createBrowserContext()).newPage()
  await page.setViewport({width,height:phone?780:900,isMobile:phone,hasTouch:phone});page.setDefaultTimeout(10000)
  const who={name,page,at:'',expected:false,asked:[]}
  page.on('dialog',d=>{who.asked.push(d.message());d.accept()})
  page.on('pageerror',e=>problems.push(`${name} ${who.at}: ${e.message}`))
  page.on('response',r=>{if(r.status()>=400&&!who.expected&&!r.url().includes('/auth/'))problems.push(`${name} ${who.at}: ${r.status()} ${r.url().replace(BASE,'')}`)})

  who.api=async(path,method='GET',body)=>{
    const r=await page.evaluate(async(p,m,b)=>{const r=await fetch('/api/v1'+p,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'wos'},body:b&&JSON.stringify(b)});return {status:r.status,body:await r.json().catch(()=>null)}},path,method,body)
    if(r.status>=300)throw new Error(`${name} ${method} ${path}: ${r.status} ${JSON.stringify(r.body)}`)
    return r.body
  }
  who.text=(sel='main')=>page.evaluate(s=>document.querySelector(s)?.innerText||'',sel)
  // Waits for what a person would wait for, instead of for a fixed time.
  who.until=async(test,what)=>{
    for(const end=Date.now()+10000;Date.now()<end;await wait(100))if(await test())return true
    await page.screenshot({path:`${SHOTS}/failed-${name}.png`,fullPage:true}).catch(()=>{});return false
  }
  who.sees=async(words,what,sel='main')=>check(await who.until(async()=>{const t=(await who.text(sel)).replace(/\s+/g,' ');return [].concat(words).every(w=>t.includes(w))}),`${name}: ${what}`)
  who.never=async(word,what,sel='main')=>check(!(await who.text(sel)).includes(word),`${name}: ${what}`)
  who.open=async page_=>{who.at=page_;await page.evaluate(h=>{location.hash=h},page_);await page.waitForNetworkIdle({idleTime:250})}
  who.reload=async()=>page.reload({waitUntil:'networkidle0'})
  who.press=async(label,scope='body')=>{
    const found=()=>page.evaluate((l,s)=>{const b=[...document.querySelectorAll(s+' button')].find(x=>!x.disabled&&(x.innerText.trim()===l||x.ariaLabel===l));b?.click();return !!b},label,scope)
    if(!await who.until(found))throw new Error(`${name} ${who.at}: no button「${label}」`)
    await page.waitForNetworkIdle({idleTime:250})
  }
  who.pressAt=(row,label)=>who.until(()=>page.evaluate((r,l)=>{const b=[...document.querySelectorAll('table.tx-cards tr')].find(x=>x.innerText.includes(r))?.querySelector(`[aria-label="${l}"]`);b?.click();return !!b},row,label))
  who.fill=async(sel,value,n=0)=>{
    await page.waitForSelector(sel)
    await page.evaluate((s,v,n)=>{const e=document.querySelectorAll(s)[n],p=e.tagName==='SELECT'?HTMLSelectElement:HTMLInputElement;Object.getOwnPropertyDescriptor(p.prototype,'value').set.call(e,v);e.dispatchEvent(new Event(e.tagName==='SELECT'?'change':'input',{bubbles:true}))},sel,value,n)
  }
  who.ledger=async id=>{await who.fill('.space-bar select',id||await page.$eval('.space-bar option',o=>o.value));await page.waitForNetworkIdle({idleTime:250})}
  who.done=async()=>check(await who.until(async()=>!await page.$('dialog')),`${name}: the window closes`)
  await page.goto(BASE,{waitUntil:'networkidle0'});return who
}

try{
  const anna=await person('desk',1280),mei=await person('phone',360)

  // ---------- accounts and an invitation ----------
  await anna.api('/auth/login','POST',{username:'admin',password:FIRST_PASSWORD});await anna.api('/auth/me/password','POST',{current_password:FIRST_PASSWORD,new_password:'browser-test-Desk-1'})
  await anna.api('/auth/users','POST',{username:'mei',display_name:'美美',role:'member',password:'browser-test-First-1'})
  await mei.api('/auth/login','POST',{username:'mei',password:'browser-test-First-1'});await mei.api('/auth/me/password','POST',{current_password:'browser-test-First-1',new_password:'browser-test-Phone-1'});await mei.api('/auth/logout','POST')
  await anna.reload();await anna.open('ledger');check(!await anna.page.$('.space-bar'),'desk: no ledger switcher without a shared ledger')
  await anna.open('family');await anna.fill('main input[placeholder="例如 我們家"]','我們家');await anna.press('建立','main');await anna.sees('1 位成員 · 你是擁有者','made a household')
  await anna.press('邀請','main');await anna.press('產生連結','dialog');await anna.page.waitForSelector('dialog code');const link=await anna.text('dialog code');await anna.press('關閉','dialog')
  await mei.page.goto('about:blank');await mei.page.goto(link,{waitUntil:'networkidle0'});check(!mei.page.url().includes('join_'),'phone: the secret left the address bar')
  await mei.fill('.login input','mei');await mei.fill('.login input','browser-test-Phone-1',1);await mei.page.evaluate(()=>document.querySelector('.login form').requestSubmit())
  await mei.sees(['我們家','記帳者','你的個人帳本不會因此被看到'],'the invitation explains itself','dialog');await mei.press('加入','dialog');await mei.sees('你是記帳者','joined','.space-bar')

  // ---------- record and split on the phone ----------
  await mei.press('新增交易','.bottom-nav');await mei.fill('dialog input','301');await mei.fill('dialog input','全聯',1)
  await mei.page.evaluate(()=>[...document.querySelectorAll('dialog label')].find(l=>l.innerText.includes('要分帳')).querySelector('input').click());await mei.press('比例','dialog');await mei.fill('.split-value input','70')
  await mei.sees('目前合計 120%，要剛好 100%','says when the parts do not add up','dialog');await mei.press('平均','dialog');await mei.press('保存','dialog');await mei.done()
  await mei.sees(['你 先付 · 你分攤 NT$151','可以收回 NT$150'],'paid 301, bears 151')
  await anna.reload();await anna.open('ledger');await anna.ledger(await anna.page.$eval('.space-bar option:last-child',o=>o.value));const home=await anna.page.evaluate(()=>sessionStorage.getItem('space')),at='?space='+home
  await anna.sees(['美美 記','還要付 NT$150','建議這樣還'],'sees who recorded it and what is owed')
  await anna.press('已經還了','main');await anna.press('保存','dialog');await anna.done();await anna.sees(['大家都結清了','還款紀錄（1）'],'paid back')

  // ---------- two people change the same thing ----------
  const food=(await anna.api('/ledger/categories'+at)).find(c=>c.name==='外食').id
  await anna.page.evaluate(id=>{const s=[...document.querySelectorAll('table.tx-cards tr')].find(r=>r.innerText.includes('全聯')).querySelector('select');Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set.call(s,id);s.dispatchEvent(new Event('change',{bubbles:true}))},food);await anna.page.waitForNetworkIdle({idleTime:250})
  mei.expected=true;await mei.pressAt('全聯','刪除交易');await mei.sees('剛剛已經有人改過','an outdated page cannot overwrite','.toast');mei.expected=false

  // ---------- an account the member may not look into ----------
  const account=await anna.api('/ledger/accounts'+at,'POST',{name:'家用戶頭',kind:'bank',opening_balance:'30000'})
  await anna.api('/ledger/transactions'+at,'POST',{amount:'5000',merchant:'紀念日禮物',account_id:account.id,category_id:food,occurred_at:new Date().toISOString()})
  await anna.api(`/ledger/accounts/${account.id}/grants${at}`,'PUT',{kind:'user',id:(await anna.api('/spaces')).find(s=>s.id===home).members.find(m=>m.display_name==='美美').user_id,level:'balance'})
  await mei.reload();await mei.open('ledger');await mei.sees('1 筆、共 NT$5,000 的支出來自沒有對你公開的帳戶','hidden account: only the sum');await mei.never('紀念日禮物','and not what it was')

  // ---------- one's own purchase, shared ----------
  await mei.ledger();await mei.api('/ledger/transactions','POST',{amount:'400',merchant:'火鍋',occurred_at:new Date().toISOString(),note:'秘密備註'});await mei.reload();await mei.sees('火鍋','own ledger')
  await mei.pressAt('火鍋','分享到共用帳本');await mei.press('分享','dialog');await mei.done();await mei.sees(['已分享 · 自己分攤 NT$200','本月支出 NT$200'],'only the own part counts')
  await anna.reload();await anna.open('ledger');await anna.sees(['火鍋','美美 先付'],'sees what was shared');await anna.never('秘密備註','but not the note')

  // ---------- every page of both, on both screens ----------
  for(const who of [anna,mei])for(const page of LEDGER_PAGES){
    await who.open(page);const wide=await who.page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),text=await who.text()
    if(wide)problems.push(`${who.name} ${page}: wider than the screen`);if(text.length<20)problems.push(`${who.name} ${page}: empty`)
  }

  // ---------- removing somebody ----------
  await anna.open('family');anna.expected=true;await anna.press('離開','main');await anna.sees('唯一的擁有者','the last owner stays','.toast')
  await anna.press('移除','main');await anna.sees('1 位成員','removed the member');check(anna.asked.some(x=>x.includes('美美還有 NT$')&&x.includes('沒有收回')),'desk: asked again because of the open balance');anna.expected=false
  await anna.open('ledger');await anna.sees('（已離開）','what is still owed stays on the list')
  await mei.open('wealth');mei.expected=true;await mei.page.evaluate(h=>sessionStorage.setItem('space',h),home);await mei.reload();await mei.open('ledger');await mei.sees('火鍋','back in the own ledger')
  check(!await mei.page.$('.space-bar'),'phone: nothing left of the household');await mei.never('全聯','nor of its transactions')
}catch(e){problems.push(String(e.message||e))}
finally{await browser.close()}
console.log(problems.length?'\nProblems:\n - '+[...new Set(problems)].join('\n - '):'\nAll good');process.exit(problems.length?1:0)
