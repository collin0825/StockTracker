// A card statement on the import page, on a phone 360 px wide and on a desktop: a PDF with a password, a photographed page
// read by a model (a made-up one that answers here), a bill with nothing to import, and a CSV file.
// The files come from statements.py. Started by scripts/test-ui.sh.
import http from 'node:http'
import {hostname} from 'node:os'
import {SHOTS,check,finish,person,problems,wait} from './person.js'

const ago=n=>new Date(Date.now()+8*36e5-n*864e5).toISOString().slice(0,10),md=n=>ago(n).slice(5).replace('-','/'),asked=[]
const none=Object.fromEntries(['issuer','last4','closing_date','pay_before_date','total_amount','minimum_amount','new_charges','previous_amount','paid_amount'].map(k=>[k,'']))
const page={...none,is_bill:true,credit_card:true,issuer:'國泰世華銀行',last4:'5678',new_charges:'5,000',rows:[{date:md(9),description:'臺灣高鐵',amount:'1,490'},{date:md(8),description:'誠品生活',amount:'2,510'},{date:'',description:'糊掉的店',amount:'1,000'}]}
http.createServer((req,res)=>{let body='';req.on('data',x=>body+=x);req.on('end',async()=>{
  if(req.url==='/api/chat'){asked.push(JSON.parse(body));await wait(2500);res.setHeader('Content-Type','application/json');res.end(JSON.stringify({message:{content:JSON.stringify(page)},done_reason:'stop'}))}
  else res.end('{"models":[]}')
})}).listen(8098)

const pick=async(who,file,which='帳單檔案')=>(await who.page.$(`main input[aria-label="${which}"]`)).uploadFile(`${SHOTS}/${file}`)
const row=(who,name)=>who.page.$$eval('.statement-lines>li',(all,n)=>all.map(x=>x.innerText.replace(/\s+/g,' ')).find(x=>x.includes(n)),name)
const tick=(who,name)=>who.page.$$eval('.statement-lines>li',(all,n)=>all.find(x=>x.innerText.includes(n)).querySelector('input[type=checkbox]').click(),name)
const booked=async who=>(await who.api('/ledger/transactions?limit=100')).filter(x=>[x.account_id,x.counter_account_id].includes(card.id))
const looks=async(who,what)=>{const found=await who.looks('statement');check(!found.length,`${who.name}: ${what} can be read and fits`+found.map(x=>'\n       '+x).join(''))}
let card

try{
  const admin=await person('admin',1280);await admin.page.emulateTimezone('Asia/Taipei');await admin.api('/auth/login','POST',{username:'helper',password:process.env.INITIAL_ADMIN_PASSWORD})
  const phone=await person('phone',360);await phone.page.emulateTimezone('Asia/Taipei');await phone.api('/auth/login','POST',{username:'helper',password:process.env.INITIAL_ADMIN_PASSWORD})
  card=await phone.api('/ledger/accounts','POST',{name:'國泰 5678',kind:'credit_card'});await phone.api('/ledger/transactions','POST',{amount:'2360',merchant:'全聯 晚餐食材',occurred_at:ago(15)+'T19:00:00+08:00',account_id:card.id});await phone.reload()

  // ---------- a PDF with a password, on the phone ----------
  await phone.open('ledger/imports');await phone.sees(['選擇檔案','拍帳單','讀完就丟'],'phone: a file or the camera');await looks(phone,'the page before anything is chosen')
  await pick(phone,'statement-locked.pdf');await phone.sees('「statement-locked.pdf」有密碼','asks for the password');check(await phone.page.$eval('input[name=statement-password]',e=>e.type==='password'&&e.autocomplete==='off'),'which cannot be seen');await looks(phone,'the question for the password')
  await phone.fill('input[name=statement-password]','wrong');await phone.press('打開','main');await phone.sees('密碼不對','a wrong one is said to be wrong')
  let sent='';phone.page.on('request',r=>{if(r.url().includes('/password'))sent=r.url()});await phone.fill('input[name=statement-password]','A123456789');await phone.press('打開','main')
  await phone.sees(['請確認：國泰世華銀行信用卡帳單','✓ 明細加總 4,000 元','新增 3 筆、對到原有記錄 1 筆','設定繳款提醒'],'the right one opens it: every line, and that it adds up');check(sent&&!sent.includes('A123456789'),'the password is in no address')
  check(await phone.page.$$eval('.statement-lines>li',x=>x.length)===4&&(await row(phone,'全聯福利中心')).includes('已對到「全聯 晚餐食材」')&&(await row(phone,'感謝您')).includes('−NT$12,000'),'what is known already is matched');check((await phone.page.$eval('.statement-facts',e=>e.innerText)).includes('NT$4,000'),'the figures of the statement are there')
  await looks(phone,'a statement to be confirmed');await phone.page.screenshot({path:`${SHOTS}/statement-phone.png`,fullPage:true});check((await booked(phone)).length===1,'nothing is recorded by reading')
  await tick(phone,'台灣高鐵');await phone.sees('差 1,490 元','a line left out: the sum says so');await tick(phone,'台灣高鐵');await phone.sees('✓ 明細加總','and back')
  await phone.press('修改 統一超商 台北車站','main');await phone.page.waitForSelector('.statement-edit');await looks(phone,'a line that is changed');await phone.fill('.statement-edit input','160',1);await phone.sees('差 10 元','a changed amount counts');await phone.fill('.statement-edit input','150',1);await phone.sees('✓ 明細加總','corrected')
  await phone.press('確認匯入 4 筆','main');await phone.sees(['結果：對到 1、新增 3','已設定繳款提醒'],'imported');check((await booked(phone)).length===4,'each line once');await looks(phone,'the result')
  check((await phone.api('/reminders')).items.some(r=>r.account_id===card.id&&Number(r.amount)===4000),'the reminder has the day and the amount');check((await phone.api('/ledger/accounts')).find(a=>a.id===card.id).statement_password===true,'the password is kept')

  // ---------- the same one on a desktop ----------
  await admin.reload();await admin.open('ledger/imports');check(!(await admin.text()).includes('拍帳單'),'desktop: no camera');await pick(admin,'statement-locked.pdf');await admin.sees('略過之前匯入過的 4 筆','desktop: opens by itself, and knows every line');await looks(admin,'a statement to be confirmed');await admin.page.screenshot({path:`${SHOTS}/statement-desktop.png`,fullPage:true})
  await admin.press('取消','main');await admin.sees('選擇檔案','cancelled');check((await booked(admin)).length===4,'and nothing happened')

  // ---------- a photographed page ----------
  await admin.api('/agents/A11','PATCH',{llm_enabled:false});admin.expected=phone.expected=true;await phone.reload();await phone.open('ledger/imports');await pick(phone,'statement-page.jpg','拍帳單');await phone.sees('還沒有設定看圖的模型','without a model: says what can be done');phone.expected=admin.expected=false
  const provider=await admin.api('/llm/providers','POST',{name:'home',kind:'ollama',base_url:`http://${hostname()}:8098`,model:'gemma-test',enabled:true,is_free:true,daily_calls:100});await admin.api('/agents/A11','PATCH',{provider_id:provider.id,llm_enabled:true})
  await pick(phone,'statement-page.jpg','拍帳單');await phone.sees('由家裡的模型讀取','phone: says who reads it');await phone.sees(['差 1,000 元','有 1 行沒有讀清楚','糊掉的店 1,000','請核對每一行的日期和金額'],'what is missing is said')
  check(asked.length===1&&asked[0].messages.some(m=>m.images?.length===1),'one picture went to the model at home');check((await row(phone,'高鐵')).includes('已匯入過'),'spelled differently, still the same line')
  await phone.press('加一行','main');const last=await phone.page.$$eval('.statement-edit input',x=>x.length)-3;await phone.fill('.statement-edit input',ago(7),last);await phone.fill('.statement-edit input','1000',last+1);await phone.fill('.statement-edit input','轉角麵店',last+2);await phone.sees('✓ 明細加總 5,000 元','a line written by hand completes it');await looks(phone,'a photographed statement')
  await phone.press('確認匯入 3 筆','main');await phone.sees('結果：對到 0、新增 2、略過 1','imported');check((await booked(phone)).length===6,'only what is new')

  // ---------- nothing to import, and a CSV file ----------
  await pick(phone,'statement-power.pdf');await phone.sees(['台灣電力公司','沒有消費明細','NT$2,346'],'an electricity bill has no lines');await looks(phone,'another bill');await phone.press('設定繳款提醒','main');await phone.sees('已設定提醒','but can be a reminder');check((await phone.api('/reminders')).items.some(r=>r.name.includes('台灣電力公司')&&Number(r.amount)===2346),'with its amount')
  await pick(phone,'statement.csv');await phone.sees('statement.csv','a CSV file asks for the account');await phone.fill('main select',card.id);await phone.press('匯入並對帳','main');await phone.sees('結果：對到 0、新增 1、略過 1','what came from the PDF is not taken again')

  // ---------- the password of a card ----------
  await admin.open('settings/ledger');await admin.sees('國泰 5678','the card');await admin.page.evaluate(()=>[...document.querySelectorAll('main tr')].find(x=>x.innerText.includes('國泰 5678')).querySelector('button[aria-label*="編輯"],button').click());await admin.page.waitForSelector('dialog input[name=statement-password]')
  check(await admin.page.$eval('dialog input[name=statement-password]',e=>e.value===''&&e.placeholder.includes('已儲存')),'says that there is one, not what it is');await looks(admin,'the account');await admin.press('移除','dialog');await admin.press('保存','dialog');await admin.until(async()=>!(await admin.page.$('dialog')));check((await admin.api('/ledger/accounts')).find(a=>a.id===card.id).statement_password===false,'and it can be removed')
}catch(e){problems.push(e.message)}
await finish()
