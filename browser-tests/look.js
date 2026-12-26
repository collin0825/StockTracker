// Every page at four widths, light and dark, in a real browser: writing has enough contrast and is not too small, everything
// can be touched, nothing is cut off or wider than the screen. Then who finds what in the menus, where former addresses
// lead, that going back and loading again stay on the same page, and that the chosen look stays.
// Started by scripts/test-ui.sh; SEE=1 keeps a picture of every screen, WIDTH=390 and ONLY=home,ledger look at some of them (ONLY=situations: at the first page alone).
import {SHOTS,check,finish,person,problems,show} from './person.js'
import {household,money,newcomer,past,research,signIn} from './life.js'

const PAGES='home,ledger,ledger/review,ledger/imports,ledger/family,ledger/advisor,reminders,research,research/stock,research/flows,research/strategies,research/screener,research/scorecard,research/backtests,research/paper,research/monitor,research/reports,ai/flows,ai/roles,ai/logs,ai/settings,settings/ledger,settings/account,settings/telegram,settings/admin/sources,settings/admin/models,settings/admin/mcp,settings/admin/bots,settings/admin/storage,settings/admin/users'.split(',').filter(p=>!process.env.ONLY||process.env.ONLY.split(',').includes(p))
// The parts of the settings pages, looked at on the widest and the smallest screen; and what opens there: [page, button, name].
const PARTS=[...['categories','holdings','ai','memory','keys'].map(x=>'settings/ledger/'+x),...['sessions','tokens','events'].map(x=>'settings/account/'+x),...['signup','quota','events'].map(x=>'settings/admin/users/'+x)]
const OPENS=[['ai/flows','名稱與時間','flow times'],['settings/ledger','新增帳戶','new account'],['settings/admin/sources','新增來源','new source'],['settings/admin/models','新增模型','new model'],['settings/admin/users','新增使用者','new user']]
const FORMER={wealth:'home',review:'ledger/review',imports:'ledger/imports',advisor:'ledger/advisor',family:'ledger/family','ledger-settings':'settings/ledger',overview:'research',flows:'research/flows',strategies:'research/strategies',screener:'research/screener',scorecard:'research/scorecard',backtests:'research/backtests',paper:'research/paper',monitor:'research/monitor',reports:'research/reports',agents:'ai/flows',schedules:'ai/flows','ai/flows/events':'ai/flows','ai/flows/agents':'ai/roles',sources:'settings/admin/sources',models:'settings/admin/models',mcp:'settings/admin/mcp','telegram-bots':'settings/admin/bots',storage:'settings/admin/storage',users:'settings/admin/users',account:'settings/account',telegram:'settings/telegram'}

const now=who=>who.page.evaluate(()=>({theme:document.documentElement.dataset.theme,back:getComputedStyle(document.body).backgroundColor,bars:[...document.querySelectorAll('meta[name=theme-color]')].map(x=>x.content).join()}))
const address=who=>who.page.evaluate(()=>location.hash.slice(1))
const report=(name,what,bad)=>check(!bad.length,`${name}: ${what}`+bad.map(x=>'\n       '+x).join(''))
const menu=(who,sel)=>who.page.$$eval(sel,all=>all.filter(x=>x.checkVisibility()).map(x=>x.innerText.replace(/[\d+]+|\s|件到期|筆待審核/g,'')).filter(Boolean))

async function tour(name,width){
  const who=await person(name,width),bad=[],look=async where=>bad.push(...await who.looks(where))
  await look('login');await signIn(who,'lin');await past(who);await who.reload()
  for(const page of PAGES){await who.open(page);await look(page);const at=await address(who);if(at!==page)bad.push(`${page}: became ${at}`)}
  if(!process.env.ONLY||process.env.ONLY.includes('settings')){
  if([1440,360].includes(width))for(const page of PARTS){await who.open(page);await look(page);const at=await address(who);if(at!==page)bad.push(`${page}: became ${at}`)}
  if([1440,360].includes(width))for(const [page,label,what] of OPENS){await who.reload();await who.open(page);await who.press(label);await who.page.waitForSelector('dialog form');await look(what)}
  // On a phone a row opens, and shows everything the table has.
  if(width===360)for(const page of ['settings/ledger','settings/admin/sources','settings/admin/users']){await who.reload();await who.open(page);await who.page.waitForSelector('main .items button.item,main .table-empty');const row=await who.page.$('main .items button.item');if(!row){bad.push(page+': no row to open');continue}await row.click();await who.page.waitForSelector('dialog .row-all');await look('row of '+page)}}
  if(!process.env.ONLY){
  await who.reload();await who.open('ledger');await who.page.evaluate(()=>[...document.querySelectorAll('.bottom-nav .add,.sidebar .button')].find(x=>x.checkVisibility()).click());await who.page.waitForSelector('.entry');await look('entry form')
  await who.reload();await who.open('reminders');await who.press('新增提醒','main');await who.page.waitForSelector('dialog .day-choice');await look('reminder form')
  await who.reload();if(width<=960){await who.press('更多','.bottom-nav');await look('more')}
  const home=(await who.api('/spaces')).find(x=>x.name==='我們家').id;await who.open('ledger');await who.reload();await who.ledger(home);await who.page.waitForSelector('.ribbon.shared');await look('shared ledger');await who.open('home');await look('shared home');await who.ledger()}
  if(bad.length)await who.page.screenshot({path:`${SHOTS}/failed-${name}.png`})
  report(name,`${PAGES.length} pages and what opens on them can be read, touched and fit, in both looks`,bad)
  if(![1440,390].includes(width))await who.close()   // the other two are needed below
  return who
}

try{
  const first=await person('first',1440);await signIn(first,'helper')
  const lin=await person('lin',1440),yu=await person('yu',1440),vera=await person('vera',1440),kit=await person('kit',1440)
  await newcomer(first,lin,'lin','林小明','admin');await newcomer(first,yu,'yuki','美美','member');await newcomer(first,vera,'vera','阿姨','viewer');await newcomer(first,kit,'kit','小安','member',['research:read']);const nova=await person('nova',1440);await newcomer(first,nova,'nova','新朋友','member');await nova.close()
  await money(lin);await research(lin);await household(lin,yu,vera);await money(kit,{shares:false});await first.close()
  const tours=[['desktop look',1440],['phone look',390],['tablet look',820],['small phone look',360]].filter(x=>!process.env.WIDTH||process.env.WIDTH.split(',').includes(String(x[1])))
  const seen=[];if(PAGES.length)for(const x of tours)seen.push(await tour(...x))   // one after the other: two at once need more memory than a small machine has
  if(process.env.WIDTH||process.env.ONLY&&PAGES.length)await finish()
  const [desk,phone]=seen

  // ---------- the first page in other situations ----------
  const odd=[],home=(await lin.api('/spaces')).find(x=>x.name==='我們家').id
  const dense=x=>{x.accounts=Array.from({length:9},(_,i)=>({...x.accounts[i%x.accounts.length],id:'a'+i,name:x.accounts[i%x.accounts.length].name+(i>4?' '+i:'')}));x.holdings=Array.from({length:8},(_,i)=>({...x.holdings[i%x.holdings.length],id:'h'+i}));x.month.unconverted=2;x.paper_accounts=[{id:'p',name:'練習帳戶',equity:1012345}]}
  const down=x=>{for(const s of x.series)if(s.date<x.month.start)s.net_worth=Math.round(x.net_worth*1.04);x.budgets.forEach((b,i)=>i||Object.assign(b,{spent:b.budget*1.3,remaining:-b.budget*.3,ratio:1.3}))}
  for(const width of [1440,390]){
    const who=await person('home '+width,width),look=async where=>odd.push(...await who.looks(where)),again=async change=>{await past(who,change);await who.reload();await who.open('home')},count=sel=>who.page.$$eval(sel,all=>all.length)
    await signIn(who,'lin');await again(dense)
    check(await count('.account')===4&&await count('.cockpit-rows>*')===5,`${who.name}: four of nine accounts and five of eight shares at first`)
    await look('home dense');await who.press('展開全部 9 個','main');await who.press('看全部 8 檔','main');check(await count('.account')===9&&await count('.cockpit-rows>*')===8,`${who.name}: and all of them when asked`)
    await who.page.focus('.worth-chart');await who.page.keyboard.press('ArrowLeft');check(/卡費未繳/.test(await who.text('.worth-tip')),`${who.name}: the curve can be read with the keyboard`)
    await again(down);check(/比上月少/.test(await who.text('.hero-pill.down')),`${who.name}: says that it became less`);await look('home down')
    who.expected=true;await again(null);await who.sees(['讀取失敗','伺服器暫時不能用','重試'],'told that nothing could be read');await look('home error')
    who.change=()=>{};await who.press('重試','main');check(await who.until(async()=>await count('.hero-amount')===1),`${who.name}: and trying again helps`);who.expected=false
    for(const [name,where,want,never] of [['kit','research off',['本月消費概覽','總淨資產'],/台股加權|看研究|登錄持股/],['nova','empty',['還沒有帳戶','三步開始'],/接下來需要處理/],['vera','viewer',['總淨資產'],/保存快照|調整預算|管理帳戶|維護持股|記一筆/]]){
      await signIn(who,name);if(name==='vera'){await who.reload();await who.ledger(home)}
      await again(()=>{});await who.sees(want,`home for ${name}`);const said=await who.text('main');check(!never.test(said),`${who.name}: nothing ${name} may not or need not do (${said.match(never)||''})`);await look('home '+where);if(name==='vera')await who.ledger()
    }
    await who.close()
  }
  report('home','every situation can be read, touched and fits, in both looks',odd);if(!PAGES.length)await finish()

  // ---------- 籌碼流向: the drawing, the list and the page of a stock say the same (market.py) ----------
  for(const who of [phone,desk]){
    await who.reload();await who.open('research/flows');await who.page.waitForSelector('.flow-chart circle')
    const facts=await who.api('/market/flows?who=foreign'),group=facts.groups[2],top=group.top[0],shown=()=>who.text('.flow-group')
    await who.press('外資','main');check(await who.until(async()=>(await who.text()).includes('產業買賣超｜外資')&&(await who.page.$$('.flow-chart circle:not(.halo)')).length===8),`${who.name}: one bubble for each industry`)
    check(await address(who)==='research/flows/foreign',`${who.name}: whose trades is part of the address`)
    const spot=await who.page.evaluate(()=>{const c=[...document.querySelectorAll('.flow-chart circle.sold')].sort((a,b)=>b.getAttribute('r')-a.getAttribute('r'))[0];c.scrollIntoView({block:'center'});const r=c.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]})
    if(who===phone)await who.page.touchscreen.tap(...spot);else await who.page.mouse.click(...spot)
    check(await who.until(async()=>/近 20 日\s+▼/.test(await shown())),`${who.name}: a hollow bubble opens an industry that was sold`)
    await who.page.evaluate(name=>[...document.querySelectorAll('.flow-industries button,.flow-pick')].find(x=>x.checkVisibility()&&x.innerText.trim().startsWith(name)).click(),group.name);check(await who.until(async()=>(await shown()).startsWith(group.name)&&(await who.page.$$('.flow-chart circle.chosen')).length===1),`${who.name}: the list chooses the bubble as well`)
    await who.page.evaluate(code=>[...document.querySelectorAll('.flow-group button')].find(x=>x.innerText.includes(code)).click(),top.code);await who.page.waitForSelector('.flow-people')
    const mine=(await who.api(`/instruments/${top.id}/flows`)).summary.foreign.sum5;check(mine===top.shares5&&(await who.text('.flow-people')).includes(Math.round(Math.abs(mine)/1000).toLocaleString('en-US')),`${who.name}: the stock shows the same five days`)
    if(who===phone)await who.close()
  }

  // The same page before enough days are there: says what is missing and draws nothing.
  const facts=await desk.api('/market/flows'),few={...facts,groups:[],sessions:{...facts.sessions,have:17,missing:3,ready:false,gap:facts.sessions.first},progress:{waiting:4,failed:1}},early=await person('early',360)
  await signIn(early,'lin');await early.page.setRequestInterception(true)
  early.page.on('request',r=>r.url().includes('/market/flows')?r.respond({contentType:'application/json',body:JSON.stringify(few)}):r.continue())
  await early.reload();await early.open('research/flows');await early.sees(['還差 3 個交易日的資料','要有 20 個連續交易日','目前連續的有 17 天','還有 4 個工作'],'told how many days are missing')
  report('early','nothing is drawn',[...await early.looks('few days'),...await early.page.$('.flow-chart')?['a chart']:[]])
  await early.close();await desk.close()

  // ---------- who finds what ----------
  const all=['總覽','記帳','提醒','研究'],menus={lin:[...all,'AI與流程','設定'],yuki:[...all,'設定'],vera:[...all,'設定'],kit:['總覽','記帳','提醒','設定']}
  const bars={lin:['總覽','記帳','研究','更多'],yuki:['總覽','記帳','研究','更多'],vera:['總覽','記帳','研究','更多'],kit:['總覽','記帳','更多']}
  for(const [name,want] of Object.entries(menus)){
    const wide={lin,yuki:yu,vera,kit}[name];await wide.reload();const got=await menu(wide,'.sidebar nav a');check(got.join()===want.join(),`${name}: finds ${want.join('、')} (${got.join('、')})`)
    const small=await person(name+' phone',390);await signIn(small,name);await small.reload();const bar=await menu(small,'.bottom-nav a,.bottom-nav button');check(bar.join()===bars[name].join(),`${name}: at the bottom ${bars[name].join('、')} (${bar.join('、')})`)
    const widths=await small.page.$$eval('.bottom-nav>*',all=>all.map(x=>Math.round(x.getBoundingClientRect().width)));check(Math.max(...widths)-Math.min(...widths)<=1,`${name}: at equal distances (${widths.join('、')})`)
    check(!!await small.page.$('.bottom-nav .add')===(name!=='vera'),`${name}: ${name==='vera'?'cannot':'can'} write an entry`)
    if(name!=='lin'){await small.open('settings/admin/users');await small.sees('你不能使用這一頁',`${name}: is told that a page is not for them`)}
    if(name==='kit'){await small.open('research/reports');await small.sees('你不能使用這一頁','kit: nor the research pages')}
    if(name==='vera'){const bad=[];for(const p of PAGES.filter(p=>!/^ai|admin|advisor|review|imports/.test(p))){await small.open(p);bad.push(...await small.looks(p));const said=await small.text();if(/維護持股|儲存為新版本/.test(said))bad.push(p+': offers what would be refused')}report('vera','the pages for looking only',bad)}
    await small.close();if(wide!==lin)await wide.close()
  }

  // ---------- addresses ----------
  const lost=[];for(const [old,is] of Object.entries(FORMER)){await lin.page.goto('about:blank');await lin.visit(`${process.env.BASE_URL}/#${old}`);const at=await address(lin);if(at!==is)lost.push(`${old} became ${at}`)}
  report('lin','every former address leads to the same page',lost)
  await lin.open('settings/ledger');await lin.press('分類與預算','main');const tab=await address(lin);await lin.open('reminders');await lin.page.goBack();await lin.quiet();check(tab.startsWith('settings/ledger/')&&await address(lin)===tab,`going back opens the same part (${tab})`)
  await lin.reload();check(await address(lin)===tab&&await lin.page.evaluate(()=>[...document.querySelectorAll('main [aria-pressed=true]')].some(x=>x.innerText==='分類與預算')),'and so does loading again')
  await lin.close()

  // ---------- the choice ----------
  const me=await person('choice',1440);await me.page.emulateMediaFeatures([{name:'prefers-color-scheme',value:'dark'}])
  check((await now(me)).theme==='dark','follows the device at first')
  await signIn(me,'lin');await me.reload();await me.open('research/stock');await me.page.waitForSelector('.chart canvas')
  const corner=()=>me.page.evaluate(()=>{const c=document.querySelector('.chart canvas');return c&&[...c.getContext('2d').getImageData(3,3,1,1).data].slice(0,3).join()})   // null until the page has drawn it
  check(await me.until(async()=>await corner()==='26,26,31'),'the chart is dark as well')
  await me.press('淺色','.sidebar');let x=await now(me)
  check(x.theme==='light'&&x.back==='rgb(246, 245, 240)'&&x.bars==='#f6f5f0,#f6f5f0','light on a dark device, with the bar of the phone')
  check(await me.until(async()=>await corner()==='255,255,255'),'the chart follows')
  await me.reload();check((await now(me)).theme==='light','the choice is still there after opening again')
  await me.open('settings/account');await me.press('跟隨系統','main');check((await now(me)).theme==='dark','back to the device')
  await me.page.emulateMediaFeatures([{name:'prefers-color-scheme',value:'light'}]);check(await me.until(async()=>(await now(me)).theme==='light'),'changes with the device while open')
}catch(e){console.log(e);problems.push(e.message)}
await finish()
