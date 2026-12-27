// A receipt photographed in the entry window, on a phone 360 px wide and on a desktop: the QR codes of an electronic
// invoice, another one read by a model (a made-up one that answers here), and what happens without a connection.
// The photos come from receipts.py. Started by scripts/test-ui.sh.
import http from 'node:http'
import {hostname} from 'node:os'
import {stat} from 'node:fs/promises'
import {SHOTS,check,finish,person,problems,wait} from './person.js'

const day=new Date(Date.now()+8*36e5-864e5).toISOString().slice(0,10),asked=[]
const paper={is_receipt:true,store:'夜市小吃',invoice_number:'',date:day.replaceAll('-','/'),time:'19:40',total:'150',items:[{name:'蚵仔煎',amount:'80'},{name:'木瓜牛奶',amount:'60'}]}
http.createServer((req,res)=>{let body='';req.on('data',x=>body+=x);req.on('end',async()=>{
  if(req.url==='/api/chat'){asked.push(JSON.parse(body));await wait(2500);res.setHeader('Content-Type','application/json');res.end(JSON.stringify({message:{content:JSON.stringify(paper)},done_reason:'stop'}))}
  else res.end('{"models":[]}')
})}).listen(8099)

const value=(who,label)=>who.page.evaluate(l=>[...document.querySelectorAll('dialog .field')].find(f=>f.querySelector('span')?.innerText.startsWith(l))?.querySelector('input,select')?.value,label)
const amount=who=>who.page.$eval('.entry-amount input',e=>e.value)
const open=async who=>{await who.open('ledger');await who.page.evaluate(()=>[...document.querySelectorAll('.bottom-nav .add,.sidebar .button')].find(x=>x.checkVisibility()).click());await who.page.waitForSelector('dialog .entry-photo')}
const pick=async(who,file,which='選照片')=>(await who.page.$(`dialog input[aria-label="${which}"]`)).uploadFile(`${SHOTS}/${file}.jpg`)
const facts=(who,words,what)=>who.sees(words,what,'dialog .entry-receipt')
const old=new Set(),recorded=async who=>(await who.api('/ledger/transactions?limit=50')).filter(x=>!old.has(x.id))   // other tests used the same ledger

try{
  const admin=await person('admin',1280);await admin.page.emulateTimezone('Asia/Taipei');await admin.api('/auth/login','POST',{username:'helper',password:process.env.INITIAL_ADMIN_PASSWORD})
  const phone=await person('phone',360);await phone.page.emulateTimezone('Asia/Taipei');await phone.api('/auth/login','POST',{username:'helper',password:process.env.INITIAL_ADMIN_PASSWORD});for(const x of await recorded(phone))old.add(x.id);await phone.reload()
  check((await stat(`${SHOTS}/receipt-first.jpg`)).size>3e6,'the photo is as large as one from a phone')

  // ---------- an electronic invoice on the phone ----------
  await open(phone);const [camera,album]=await phone.page.$$eval('dialog input[type=file]',x=>x.map(i=>({capture:i.getAttribute('capture'),accept:i.accept})))
  check(camera.capture==='environment'&&album.capture===null&&camera.accept==='image/*','phone: one button for the camera, one for the pictures it has')
  await phone.sees(['拍照','選照片'],'both can be seen','dialog .entry-photo');let sent=0;phone.page.on('request',r=>{if(r.url().includes('/ledger/receipts')&&r.method()==='POST')sent=Number(r.headers()['content-length'])||r.postData()?.length||sent})
  await pick(phone,'receipt-first','拍照');await facts(phone,['發票 AB12345678','發票上沒有店名','3 個品項'],'phone: says what was read and what is missing')
  check(await amount(phone)==='340'&&await value(phone,'商家')===''&&(await phone.page.$eval('dialog input[type=datetime-local]',e=>e.value))===day+'T12:00','phone: the amount and the day are filled in, the name is not made up')
  const looks=await phone.looks('receipt');check(!looks.length,'phone: the window with a receipt can be read and fits'+looks.map(x=>'\n       '+x).join(''));await phone.page.screenshot({path:`${SHOTS}/receipt-phone.png`})
  check(!(await recorded(phone)).length,'nothing is recorded by reading')
  await phone.fill('dialog input','街角文具',1);await phone.press('記下這筆','dialog');await phone.done()
  const [tx]=await recorded(phone);check(tx.merchant_raw==='街角文具'&&Number(tx.amount)===340&&tx.note==='發票 AB12345678：乾電池、口罩、牛奶'&&tx.occurred_at.startsWith(day),'recorded as confirmed, with the items as a note')

  await open(phone);await pick(phone,'receipt-first');await facts(phone,['已經記過了','街角文具','沒有帶入'],'the same invoice again: says so');check(await amount(phone)==='','and fills nothing in')
  await phone.press('移除','dialog');await pick(phone,'receipt-second');await facts(phone,['發票 CD12345678','1 個品項'],'another invoice of the same shop');check(await value(phone,'商家')==='街角文具'&&await amount(phone)==='90','the name of the shop is remembered')
  await phone.press('再記一筆','dialog');await phone.sees('已新增','the window stays for the next one','dialog .entry-saved');check(!await phone.page.$('.entry-receipt')&&await amount(phone)===''&&(await recorded(phone)).length===2,'and starts empty')

  // ---------- without a connection ----------
  phone.expected=true;await phone.page.setOfflineMode(true);let chooser=false;phone.page.waitForFileChooser({timeout:1500}).then(()=>{chooser=true}).catch(()=>{});await phone.press('拍照','dialog')
  await phone.sees('讀照片需要連上主機','phone: without a connection it says so','dialog .entry-photo + .entry-doubt');await wait(1600);check(!chooser,'before the camera opens');await phone.page.setOfflineMode(false);phone.expected=false

  // ---------- a receipt without a code ----------
  phone.expected=true;await pick(phone,'receipt-paper');await phone.sees('沒有讀到電子發票的 QR code','no code and no model: says what can be done','dialog .entry-photo + .entry-doubt');phone.expected=false
  const provider=await admin.api('/llm/providers','POST',{name:'home',kind:'ollama',base_url:`http://${hostname()}:8099`,model:'gemma-test',enabled:true,is_free:true,daily_calls:100});await admin.api('/agents/A11','PATCH',{provider_id:provider.id,llm_enabled:true})
  await pick(phone,'receipt-paper');await phone.sees('由家裡的模型讀取','phone: says that it takes a while','dialog .entry-photo');const waiting=await phone.looks('reading');check(!waiting.length,'phone: the wait can be read'+waiting.map(x=>'\n       '+x).join(''))
  await facts(phone,['已讀取收據','品項加起來是 140，和總額 150 不同'],'phone: the sum is checked');check(await value(phone,'商家')==='夜市小吃'&&await amount(phone)==='150','what the model copied is filled in')
  check(asked.length===1&&asked[0].messages.some(m=>m.images?.length===1),'one picture went to the model at home')
  check((await phone.page.$eval('dialog input[type=datetime-local]',e=>e.value))===day+'T19:40','at the time that is printed on it')
  // Edit receipt items right on the phone confirmation screen: rename, edit amount, add, delete
  await phone.page.click('dialog .entry-receipt details summary')
  await phone.page.waitForSelector('dialog .receipt-item-name')
  const itemsLooks=await phone.looks('receipt-items');check(!itemsLooks.length,'phone: receipt item editor fits cleanly'+itemsLooks.map(x=>'\n       '+x).join(''))
  await phone.fill('dialog input[aria-label="第 2 項名稱"]','綜合木瓜牛奶')
  await phone.fill('dialog input[aria-label="第 2 項金額"]','70')
  await phone.press('新增品項','dialog .entry-receipt')
  await phone.fill('dialog input[aria-label="第 3 項名稱"]','多餘項目')
  await phone.page.click('dialog button[aria-label="刪除第 3 項"]')
  check(await amount(phone)==='150','editing items never auto-changes total')
  await phone.press('記下這筆','dialog');await phone.done()
  const nightTx=(await recorded(phone)).find(x=>x.merchant_raw==='夜市小吃'&&Number(x.amount)===150)
  check(nightTx&&nightTx.receipt_items?.length===2&&nightTx.receipt_items[1].name==='綜合木瓜牛奶'&&nightTx.note.includes('綜合木瓜牛奶'),'phone: edited receipt items and note are saved')
  await open(phone);await pick(phone,'receipt-paper');await phone.sees('由家裡的模型讀取','reading again','dialog .entry-photo');await phone.press('取消','dialog');await phone.fill('dialog input','55');await wait(4000);check(await amount(phone)==='55'&&!await phone.page.$('.entry-receipt'),'phone: a cancelled reading changes nothing')

  // ---------- on a desktop: confirmation + transaction detail edit (receipt vs plain tx) ----------
  await admin.reload();await open(admin);await admin.sees('從照片讀取發票或收據','desktop: one button','dialog .entry-photo');check(!(await admin.text('dialog')).includes('拍照'),'desktop: no camera');await pick(admin,'receipt-paper');await facts(admin,['可能重複','夜市小吃'],'desktop: the same purchase is pointed out')
  const desk=await admin.looks('receipt');check(!desk.length,'desktop: the window with a receipt can be read and fits'+desk.map(x=>'\n       '+x).join(''));await admin.page.screenshot({path:`${SHOTS}/receipt-desktop.png`})
  await admin.page.click('dialog button[aria-label="關閉"]')
  // Create a plain non-receipt tx to verify old/plain transactions only edit note (no receipt items editor)
  const plainTx=await admin.api('/ledger/transactions','POST',{amount:'99',merchant:'普通早餐',occurred_at:day+'T08:00:00+08:00',note:'原本備註'})
  await admin.reload();await admin.open('ledger')
  // Edit receipt transaction on desktop: has receipt items editor and syncs note
  await admin.page.click('button[aria-label="編輯 夜市小吃"]')
  await admin.page.waitForSelector('dialog .receipt-items')
  await admin.fill('dialog input[aria-label="第 1 項名稱"]','加蛋蚵仔煎')
  const editDeskLooks=await admin.looks('tx-receipt-edit');check(!editDeskLooks.length,'desktop: transaction receipt item edit modal fits'+editDeskLooks.map(x=>'\n       '+x).join(''))
  await admin.press('保存','dialog');await admin.done()
  const afterNight=(await admin.api('/ledger/transactions?limit=50')).find(x=>x.id===nightTx.id)
  check(afterNight.receipt_items[0].name==='加蛋蚵仔煎'&&afterNight.note.includes('加蛋蚵仔煎'),'desktop: post-booking receipt item edit syncs note')
  // Edit plain transaction on desktop: NO receipt items editor, note is editable
  await admin.page.click('button[aria-label="編輯 普通早餐"]')
  await admin.page.waitForSelector('dialog')
  check(!(await admin.page.$('dialog .receipt-items')),'plain transaction has no receipt items editor')
  await admin.fill('dialog input[maxlength="500"]','更新後的備註')
  await admin.press('保存','dialog');await admin.done()
  const afterPlain=(await admin.api('/ledger/transactions?limit=50')).find(x=>x.id===plainTx.id)
  check(afterPlain.note==='更新後的備註','plain transaction note can be edited')
  // Also check edit modal on 360px phone in dark mode
  await phone.page.evaluate(()=>{localStorage.setItem('theme','dark');document.documentElement.dataset.theme='dark'})
  await phone.reload();await phone.open('ledger')
  await phone.page.click('button[aria-label="編輯 夜市小吃"]')
  await phone.page.waitForSelector('dialog .receipt-items')
  const editPhoneDark=await phone.looks('tx-receipt-edit-phone-dark');check(!editPhoneDark.length,'phone dark: transaction receipt item edit modal fits'+editPhoneDark.map(x=>'\n       '+x).join(''))
  await phone.page.screenshot({path:`${SHOTS}/receipt-edit-phone-dark.png`})
}catch(e){problems.push(e.message)}
await finish()
