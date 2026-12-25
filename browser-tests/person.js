// What the browser tests share: a person at a screen, and what that person can do and see.
import puppeteer from 'puppeteer-core'

const BASE=process.env.BASE_URL
export const SHOTS=process.env.SHOTS
export const LEDGER_PAGES=['wealth','ledger','reminders','review','imports','advisor','ledger-settings','family','telegram']
export const problems=[]
export const wait=ms=>new Promise(r=>setTimeout(r,ms))
export const check=(ok,what)=>{console.log(ok?'ok  ':'BAD ',what);if(!ok)problems.push(what)}

const browser=await puppeteer.launch({executablePath:process.env.CHROME||'/usr/bin/chromium',args:['--no-sandbox','--disable-dev-shm-usage','--disable-gpu','--lang=zh-TW']})

/** Somebody at a screen `width` wide. `base`: through another address; `device`: the browser of an earlier person. */
export async function person(name,width,{base=BASE,device}={}){
  const phone=width<500,context=device||await browser.createBrowserContext(),page=await context.newPage()
  await page.setViewport({width,height:phone?780:900,isMobile:phone,hasTouch:phone});page.setDefaultTimeout(30000)
  const who={name,page,device:context,at:'',expected:false,asked:[]}
  page.on('dialog',d=>{who.asked.push(d.message());d.accept()})
  page.on('pageerror',e=>problems.push(`${name} ${who.at}: ${e.message}`))
  page.on('response',r=>{if(r.status()>=400&&!who.expected&&!r.url().includes('/auth/'))problems.push(`${name} ${who.at}: ${r.status()} ${r.url().replace(base,'')}`)})

  who.api=async(path,method='GET',body)=>{
    const r=await page.evaluate(async(p,m,b)=>{const r=await fetch('/api/v1'+p,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'wos'},body:b&&JSON.stringify(b)});return {status:r.status,body:await r.json().catch(()=>null)}},path,method,body)
    if(r.status>=300)throw new Error(`${name} ${method} ${path}: ${r.status} ${JSON.stringify(r.body)}`)
    return r.body
  }
  // Quiet is only a hint that a page is ready: on a busy machine the browser may never report it. The checks wait for what they need.
  who.quiet=()=>page.waitForNetworkIdle({idleTime:250,timeout:5000}).catch(()=>{})
  who.there=async()=>{await page.waitForSelector('.login form,.login-card h1,.app-shell');await who.quiet()}
  who.visit=async address=>{await page.goto(address,{waitUntil:'load'});await who.there()}
  who.text=(sel='main')=>page.evaluate(s=>document.querySelector(s)?.innerText||'',sel)
  // Waits for what a person would wait for, instead of for a fixed time.
  who.until=async(test,what)=>{
    for(const end=Date.now()+20000;Date.now()<end;await wait(100))if(await test())return true
    await page.screenshot({path:`${SHOTS}/failed-${name}.png`,fullPage:true}).catch(()=>{});return false
  }
  who.sees=async(words,what,sel='main')=>check(await who.until(async()=>{const t=(await who.text(sel)).replace(/\s+/g,' ');return [].concat(words).every(w=>t.includes(w))}),`${name}: ${what}`)
  who.never=async(word,what,sel='main')=>check(!(await who.text(sel)).includes(word),`${name}: ${what}`)
  who.open=async page_=>{who.at=page_;await page.evaluate(h=>{location.hash=h},page_);await who.quiet()}
  who.reload=async()=>{await page.reload({waitUntil:'load'});await who.there()}
  who.press=async(label,scope='body')=>{
    const found=()=>page.evaluate((l,s)=>{const b=[...document.querySelectorAll(s+' button')].find(x=>!x.disabled&&(x.innerText.trim()===l||x.ariaLabel===l));b?.click();return !!b},label,scope)
    if(!await who.until(found))throw new Error(`${name} ${who.at}: no button「${label}」`)
    await who.quiet()
  }
  who.pressAt=(row,label)=>who.until(()=>page.evaluate((r,l)=>{const b=[...document.querySelectorAll('table.tx-cards tr')].find(x=>x.innerText.includes(r))?.querySelector(`[aria-label="${l}"]`);b?.click();return !!b},row,label))
  who.fill=async(sel,value,n=0)=>{
    await page.waitForSelector(sel)
    await page.evaluate((s,v,n)=>{const e=document.querySelectorAll(s)[n],p=e.tagName==='SELECT'?HTMLSelectElement:HTMLInputElement;Object.getOwnPropertyDescriptor(p.prototype,'value').set.call(e,v);e.dispatchEvent(new Event(e.tagName==='SELECT'?'change':'input',{bubbles:true}))},sel,value,n)
  }
  who.ledger=async id=>{await who.fill('.space-bar select',id||await page.$eval('.space-bar option',o=>o.value));await who.quiet()}
  who.done=async()=>check(await who.until(async()=>!await page.$('dialog')),`${name}: the window closes`)
  if(!device)await who.visit(base)
  return who
}

export async function finish(){
  await browser.close()
  console.log(problems.length?'\nProblems:\n - '+[...new Set(problems)].join('\n - '):'\nAll good');process.exit(problems.length?1:0)
}
