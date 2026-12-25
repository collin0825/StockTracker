// What the browser tests share: a person at a screen, and what that person can do and see.
import puppeteer from 'puppeteer-core'

const BASE=process.env.BASE_URL
export const SHOTS=process.env.SHOTS
export const LEDGER_PAGES=['wealth','ledger','reminders','review','imports','advisor','ledger-settings','family','telegram']
export const problems=[]
export const wait=ms=>new Promise(r=>setTimeout(r,ms))
export const check=(ok,what)=>{console.log(ok?'ok  ':'BAD ',what);if(!ok)problems.push(what)}

const browser=await puppeteer.launch({executablePath:process.env.CHROME||'/usr/bin/chromium',args:['--no-sandbox','--disable-dev-shm-usage','--disable-gpu','--lang=zh-TW']})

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
    if(/undefined|NaN|\[object|,\d+,(?!\d)/.test(words))found.add(`「${words.slice(0,40)}」 is not for people`)
    const style=getComputedStyle(e),size=parseFloat(style.fontSize),layers=[];let seen=1,behind=[255,255,255,1]
    for(let p=e;p;p=p===dialog?null:p.parentElement){const s=getComputedStyle(p),c=numbers(s.backgroundColor);seen*=Number(s.opacity);if(c[3]>0)layers.push(c);if(c[3]===1)break}
    // Writing inside a shape of a drawing is read against that shape.
    const shape=[...e.closest('svg')?.querySelectorAll('circle,rect')||[]].findLast(x=>{const b=x.getBoundingClientRect();return getComputedStyle(x).fill!=='none'&&b.left<=box.left&&b.right>=box.right&&b.top<=box.top&&b.bottom>=box.bottom})
    if(shape){const s=getComputedStyle(shape),c=numbers(s.fill);c[3]*=Number(s.fillOpacity)*Number(s.opacity);layers.unshift(c)}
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
export const show=(who,theme)=>who.page.evaluate(t=>{localStorage.setItem('theme',t);window.applyTheme()},theme)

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
  /** What cannot be read or does not fit on the screen as it is now, in both looks. */
  who.looks=async where=>{
    const bad=[];await page.emulateMediaFeatures([{name:'prefers-reduced-motion',value:'reduce'}])   // colours that fade over would be measured halfway
    for(const theme of ['light','dark']){await show(who,theme);bad.push(...(await page.evaluate(audit)).map(x=>`${where} ${theme}: ${x}`))}
    return bad
  }
  who.done=async()=>check(await who.until(async()=>!await page.$('dialog')),`${name}: the window closes`)
  if(!device)await who.visit(base)
  return who
}

export async function finish(){
  await browser.close()
  console.log(problems.length?'\nProblems:\n - '+[...new Set(problems)].join('\n - '):'\nAll good');process.exit(problems.length?1:0)
}
