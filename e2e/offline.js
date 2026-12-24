// Recording on a phone without a network, in a real browser 360 px wide.
// airplane mode, the app closed halfway, an answer that got lost, a refused entry, two people on one phone.
// Started by scripts/test-ui.sh. The phone reaches the application through a line that this test can cut.
import http from 'node:http'
import {SHOTS,check,finish,person,problems,wait} from './person.js'

const target=new URL(process.env.BASE_URL)
let line='on'   // on | cut (nothing gets through) | lost (entries arrive, their answers do not) | down (entries: server unavailable)
const proxy=http.createServer((req,res)=>{
  const entry=req.method==='POST'&&req.url.startsWith('/api/v1/ledger/transactions')
  if(line==='cut'){req.socket.destroy();return}
  if(line==='down'&&entry){res.writeHead(503,{'Content-Type':'text/html'}).end('<html>unavailable</html>');return}
  const mode=line,on=http.request({host:target.hostname,port:target.port,method:req.method,path:req.url,headers:req.headers},answer=>{
    if(mode==='lost'&&entry){answer.resume();answer.on('end',()=>req.socket.destroy());return}
    res.writeHead(answer.statusCode,answer.headers);answer.pipe(res)})
  on.on('error',()=>req.socket.destroy());req.pipe(on)
})
await new Promise(done=>proxy.listen(0,'127.0.0.1',done))
const base='http://localhost:'+proxy.address().port   // a secure origin, so the service worker runs as it does over https

const kept=who=>who.page.evaluate(()=>new Promise(done=>{const r=indexedDB.open('wealth-os');r.onsuccess=()=>{const t=r.result.transaction(['entries','kits']),a=t.objectStore('entries').getAll(),b=t.objectStore('kits').getAll();t.oncomplete=()=>{r.result.close();done({entries:a.result,kits:b.result})}};r.onerror=()=>done({entries:[],kits:[]})}))
const airplane=async(who,on)=>{line=on?'cut':'on';await who.page.setOfflineMode(on)}
const type=async(who,amount)=>{for(const k of String(amount))await who.page.evaluate(k=>[...document.querySelectorAll('.entry-pad button')].find(b=>(b.ariaLabel||b.innerText)===(k==='.'?'小數點':k)).click(),k)}
const click=(who,label,scope='dialog')=>who.press(label,scope)
const shot=(who,name)=>who.page.screenshot({path:`${SHOTS}/${name}.png`})
const wide=async(who,where)=>{if(await who.page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1||[...document.querySelectorAll('dialog')].some(d=>d.scrollWidth>d.clientWidth+1)))problems.push(where+': wider than the screen')}
const login=async(who,name,password)=>{await who.fill('.login input',name);await who.fill('.login input',password,1);await who.page.evaluate(()=>document.querySelector('.login form').requestSubmit());await who.page.waitForSelector('.app-shell');await who.page.waitForNetworkIdle({idleTime:300})}

try{
  // ---------- two people, each with an account of their own; `mine` looks at the ledger from another computer ----------
  const desk=await person('desk',1280);await desk.api('/auth/login','POST',{username:'helper',password:process.env.INITIAL_ADMIN_PASSWORD})
  for(const [user,name] of [['ann','小安'],['ben','阿本']])await desk.api('/auth/users','POST',{username:user,display_name:name,role:'member',password:'browser-test-First-1'})
  const mine=await person('elsewhere',1280),bens=await person('ben elsewhere',1280)
  for(const [who,user] of [[mine,'ann'],[bens,'ben']]){await who.api('/auth/login','POST',{username:user,password:'browser-test-First-1'});await who.api('/auth/me/password','POST',{current_password:'browser-test-First-1',new_password:'browser-test-Phone-1'})}
  await mine.api('/ledger/accounts','POST',{name:'錢包',kind:'cash',opening_balance:'5000'})
  const ann=(await mine.api('/auth/status')).user.id,home=(await bens.api('/spaces','POST',{name:'租屋處'})).id
  await mine.api('/spaces/invites/accept','POST',{token:(await bens.api(`/spaces/${home}/invites`,'POST',{role:'editor'})).token})
  const rows=async(who=mine)=>(await who.api('/ledger/transactions?limit=500')).map(x=>({...x,amount:Number(x.amount)})),count=async(amount,who)=>(await rows(who)).filter(x=>x.amount===amount).length

  let phone=await person('phone',360,{base});await login(phone,'ann','browser-test-Phone-1')
  await phone.page.evaluate(()=>navigator.serviceWorker.ready);check(await phone.until(async()=>(await kept(phone)).kits[0]?.ledgers.length===2&&(await kept(phone)).kits[0].ledgers[0].accounts.length===1),'phone: the names are ready for later')

  // ---------- with a network: number pad, one tap for the category ----------
  await phone.press('新增交易','.bottom-nav');check(await phone.page.evaluate(()=>document.activeElement?.ariaLabel==='金額'&&document.activeElement.inputMode==='none'),'phone: the amount is ready, without the system keyboard')
  await type(phone,'120');await click(phone,'外食');await phone.fill('dialog select[aria-label="分類"]',await phone.page.$eval('dialog select[aria-label="分類"]',e=>e.value));await wide(phone,'entry form');await shot(phone,'entry')
  check(await phone.page.evaluate(()=>{const d=document.querySelector('dialog'),b=[...d.querySelectorAll('button')].find(x=>x.innerText.trim()==='保存').getBoundingClientRect();return b.bottom<=innerHeight&&b.top>=0}),'phone: the save button is in sight')
  await click(phone,'保存');await phone.done();await phone.open('ledger');await phone.sees(['外食','NT$120'],'recorded with four taps');check((await kept(phone)).entries.length===0,'phone: nothing waits')

  // ---------- airplane mode, the app closed halfway ----------
  phone.expected=true;await airplane(phone,true)
  await phone.press('新增交易','.bottom-nav');await phone.fill('dialog .form-grid select',await phone.page.$eval('dialog .form-grid option:last-child',o=>o.value))
  for(let i=1;i<=10;i++){await type(phone,1000+i);await phone.fill('dialog input','離線 '+i,1);await click(phone,'保存並再記一筆');if(i===1)await phone.sees('已存在這台裝置','says that it was only kept','.entry-saved');await phone.until(async()=>(await kept(phone)).entries.length===i)}
  await click(phone,'關閉');await phone.sees('10 筆還沒同步','the count stays in sight')
  await phone.page.close()
  phone=await person('phone',360,{base,device:phone.device});phone.expected=true;await phone.page.setOfflineMode(true);await phone.page.goto(base+'/#add').catch(()=>{})
  await phone.page.waitForSelector('dialog .entry-pad');check(true,'phone: opens without a network, straight to the form')
  for(let i=11;i<=20;i++){await type(phone,1000+i);await phone.fill('dialog input','離線 '+i,1);await click(phone,'保存並再記一筆');await phone.until(async()=>(await kept(phone)).entries.length===i)}
  await click(phone,'關閉');await phone.sees(['小安','20 筆還沒同步'],'all twenty are there','.login-card');await wide(phone,'start without a network');await shot(phone,'offline-start')
  await click(phone,'查看','.login-card');await phone.page.evaluate(()=>[...document.querySelectorAll('.waiting-list li')].find(x=>x.innerText.includes('離線 3')).querySelector('[aria-label="修改"]').click())
  await phone.page.waitForSelector('dialog .entry-amount');await phone.fill('dialog input','2003');await click(phone,'保存');await phone.done();check((await rows()).length===1,'the server has none of them yet')
  await airplane(phone,false);await phone.page.waitForSelector('.app-shell',{timeout:25000});check(await phone.until(async()=>(await kept(phone)).entries.length===0),'phone: sent by itself once the network is back')
  await phone.sees('已送出 20 筆','says so','.toast')
  const got=(await rows()).map(x=>x.amount).filter(x=>x>1000).sort((a,b)=>a-b);check(got.length===20&&new Set(got).size===20&&got.includes(2003)&&!got.includes(1003),`exactly twenty, with the correction (${got.length})`)
  check((await rows()).find(x=>x.amount===1001).account_id,'with the account chosen offline')

  // ---------- the server got it, the answer was lost ----------
  await phone.open('ledger');line='lost';await phone.press('新增交易','.bottom-nav');await type(phone,'501');await phone.fill('dialog input','回覆不見了',1);await click(phone,'保存');await phone.done()
  await phone.sees('1 筆還沒同步','keeps what was not confirmed');await click(phone,'查看','main');await phone.sees('送出後沒收到回覆','explains it','dialog');await shot(phone,'waiting-list')
  check(await phone.page.$eval('.waiting-list [aria-label="修改"]',b=>b.disabled),'phone: cannot be changed while that is unclear');await click(phone,'關閉');check(await count(501)===1,'the server has it once')
  line='on';await click(phone,'同步','main');check(await phone.until(async()=>(await kept(phone)).entries.length===0),'phone: confirmed');check(await count(501)===1,'still once after sending again')

  // ---------- refused: stays, says why, can be corrected ----------
  await phone.ledger(home);await airplane(phone,true);await phone.press('新增交易','.bottom-nav');await phone.sees('這本帳的成員都看得到這筆','says who will see it','dialog');await type(phone,'602');await click(phone,'外食');await click(phone,'保存');await phone.done()
  await bens.api(`/spaces/${home}/members/${ann}`,'DELETE');await airplane(phone,false)
  await phone.sees('其中 1 筆被退回','a refusal is not silent');await click(phone,'查看','main');await phone.sees(['租屋處','你已經不能使用'],'with the reason','dialog');await shot(phone,'refused')
  await click(phone,'修改');await phone.page.waitForSelector('dialog .entry-amount');await click(phone,'外食');await click(phone,'保存');await phone.done();check(await count(602)===1,'recorded in the own ledger instead')

  // ---------- two people on one phone ----------
  line='down';await phone.press('新增交易','.bottom-nav');await type(phone,'703');await phone.fill('dialog input','小安的秘密',1);await click(phone,'保存');await phone.done();await phone.sees('1 筆還沒同步','waits for the server')
  await phone.press('更多','.bottom-nav');await phone.page.evaluate(()=>[...document.querySelectorAll('.sidebar-bottom button')].find(b=>/登出/.test(b.innerText+b.ariaLabel+b.title)).click())
  await phone.sees('1 筆交易還沒送出','the login page only says how many','.login-card');check(phone.asked.some(x=>x.includes('還有 1 筆交易沒有送出')),'phone: asked before signing out');await phone.never('秘密','and not what','body')
  check((await kept(phone)).kits.length===0,'phone: no names left after signing out')
  line='on';await login(phone,'ben','browser-test-Phone-1');await wait(1500);await phone.never('秘密','the next person does not see it','body');await phone.never('還沒同步','nor that it is there','body')
  check((await rows(bens)).length===0&&await count(703)===0,'and did not send it');check((await kept(phone)).entries.length===1,'phone: it is still kept')
  await phone.press('更多','.bottom-nav');await phone.page.evaluate(()=>[...document.querySelectorAll('.sidebar-bottom button')].find(b=>/登出/.test(b.innerText+b.ariaLabel+b.title)).click());await phone.page.waitForSelector('.login form')
  await login(phone,'ann','browser-test-Phone-1');check(await phone.until(async()=>(await kept(phone)).entries.length===0)&&await count(703)===1,'sent when its owner is back')

  // ---------- the same entry five times ----------
  const same={amount:'804',merchant:'重送',occurred_at:new Date().toISOString(),client_ref:'0b9f8a52-4c1d-4e7a-9b8e-2f6a1c3d5e70'};for(let i=0;i<5;i++)await mine.api('/ledger/transactions','POST',same);check(await count(804)===1,'sent five times, recorded once')
}catch(e){problems.push(String(e.stack||e))}
await finish()
