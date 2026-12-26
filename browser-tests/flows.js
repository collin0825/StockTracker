// 「AI 與流程」 at work: a flow is copied and arranged with the mouse, with the keyboard, and with the buttons a phone has; a
// role is made, tried and put to use with the flow; a prompt is changed for one flow and for all; times are changed; and a member
// finds none of it. The model is a made-up one that answers here. Started by scripts/test-ui.sh, on the market of market.py.
import http from 'node:http'
import {hostname} from 'node:os'
import {check,finish,person,problems,wait} from './person.js'
import {newcomer} from './life.js'

/** Something that fits whatever is asked for (backend/app/flow_steps.py, modules/compose/questions.py). */
const asked=[],says={}
function answer({messages,format}){
  const system=messages[0].content,ids=JSON.parse(messages[1].content).items.map(x=>x.id),keys=format.properties,defs=format.$defs||{},out={summary:'半導體受到留意'}
  if(keys.observations)Object.assign(out,{observations:ids.length?[{topic:'半導體',summary:'擴產影響供應鏈',evidence_ids:ids.slice(0,1),counterpoints:['需求可能放緩'],invalidation:'計畫取消'}]:[],missing_data:[]})
  if(keys.findings){const about=defs.Objection?.properties.about;Object.assign(out,{findings:ids.length?[{text:'擴產影響供應鏈',evidence_ids:ids.slice(0,1),...(about?{about:about.enum?.[0]??about.const}:{})}]:[],counterpoints:['需求可能放緩'],missing:[]})}
  if(keys.stance)out.stance='偏多'
  if(keys.replies)out.replies=Object.fromEntries(Object.keys(defs.Replies.properties).map(k=>[k,{decision:'採納',reason:'證據足夠'}]))
  if(keys.extra)out.extra=Object.fromEntries(Object.entries(defs.Extra.properties).map(([k,v])=>[k,v.type==='boolean'?true:v.enum?v.enum[0]:'說明']))
  for(const [word,more] of Object.entries(says))if(system.includes(word))Object.assign(out,more)
  return JSON.stringify(out)
}
http.createServer((req,res)=>{let body='';req.on('data',x=>body+=x);req.on('end',async()=>{
  if(req.url!=='/api/chat')return res.end('{"models":[]}')
  const question=JSON.parse(body);asked.push(question);await wait(700);res.setHeader('Content-Type','application/json')
  let content;try{content=answer(question)}catch(e){problems.push('the made-up model: '+e.message);content='{}'}
  res.end(JSON.stringify({message:{content},prompt_eval_count:50,eval_count:20,done_reason:'stop'}))
})}).listen(8097)

const at=(kind,id)=>`[data-${kind}="${id}"]`
/** The blocks as they are on the screen. */
const shape=who=>who.page.evaluate(()=>{const of=x=>[...x.querySelectorAll('[data-block]')].map(b=>b.dataset.block);return {downloads:of(document.querySelector('[data-place="zone:downloads"]')),layers:[...document.querySelectorAll('.layer[data-place^="layer:"]')].map(of),end:[...document.querySelectorAll('[data-place="zone:report"],[data-place="zone:send"]')].flatMap(of)}})
const layers=async who=>JSON.stringify((await shape(who)).layers)
const is=async(who,want,what)=>{let got;const ok=await who.until(async()=>(got=await layers(who))===JSON.stringify(want));check(ok,`${who.name}: ${what}${ok?'':` (${got}, not ${JSON.stringify(want)})`}`)}
const said=(who,words,what)=>who.sees(words,what,'.editor-said')
/** The middle of it; of a layer the part beside its name, where no block is. */
const middle=async(who,sel)=>{await who.page.waitForSelector(sel);return who.page.$eval(sel,e=>{const r=e.getBoundingClientRect(),layer=e.matches('.layer');return [layer?r.right-40:r.x+r.width/2,layer?r.y+16:r.y+r.height/2]})}
/** Takes a block with the mouse to a place; `seen` looks at the screen while it is held. */
async function drag(who,from,to,seen){
  const {mouse}=who.page;await who.page.$eval(from,e=>e.scrollIntoView({block:'nearest'}));await mouse.move(...await middle(who,from));await mouse.down();const [x,y]=await middle(who,from);await mouse.move(x+4,y+12,{steps:4});await who.page.waitForSelector('.step-block.held')
  await mouse.move(...await middle(who,to),{steps:12});await wait(120);await mouse.move(...await middle(who,to),{steps:3});await wait(120);const what=await seen?.();await mouse.up();await who.until(async()=>!await who.page.$('.step-block.held'));await wait(80);return what   // the package swallows a click in the moment after a drop
}
const lit=who=>who.page.$$eval('.can-drop',all=>all.map(x=>x.dataset.place))
const choose=(who,label,value,scope='dialog')=>who.page.evaluate((l,v,s)=>{const e=[...document.querySelectorAll(s+' .field')].find(f=>f.querySelector('span')?.innerText.startsWith(l))?.querySelector('select,input,textarea');if(!e)throw new Error('no field '+l);const p={SELECT:HTMLSelectElement,TEXTAREA:HTMLTextAreaElement}[e.tagName]||HTMLInputElement;Object.getOwnPropertyDescriptor(p.prototype,'value').set.call(e,v);e.dispatchEvent(new Event(e.tagName==='SELECT'?'change':'input',{bubbles:true}))},label,value,scope)
const value=(who,label,scope='dialog')=>who.page.evaluate((l,s)=>[...document.querySelectorAll(s+' .field')].find(f=>f.querySelector('span')?.innerText.startsWith(l))?.querySelector('select,input,textarea')?.value,label,scope)
const tick=(who,words,scope='dialog')=>who.page.evaluate((w,s)=>{const e=[...document.querySelectorAll(s+' label')].find(l=>l.querySelector('input[type=checkbox],input[type=radio]')&&l.innerText.includes(w));if(!e)throw new Error('nothing to tick: '+w);e.querySelector('input').click()},words,scope)
const card=(who,name,label)=>who.until(()=>who.page.evaluate((n,l)=>{const b=[...[...document.querySelectorAll('.flow-card')].find(x=>x.querySelector('h2').innerText.startsWith(n))?.querySelectorAll('button')||[]].find(x=>!x.disabled&&x.innerText.trim()===l);b?.click();return !!b},name,label))
const odd=[],look=async(who,where)=>odd.push(...await who.looks(where))
const fits=(who,what)=>{check(!odd.length,`${who.name}: ${what}`+odd.map(x=>'\n       '+x).join(''));odd.length=0}
const flow=async(who,name)=>(await who.api('/research-flows')).flows.find(x=>x.name===name)

try{
  const admin={username:'helper',password:process.env.INITIAL_ADMIN_PASSWORD}
  const desk=await person('desk',1440);await desk.page.setViewport({width:1440,height:1500});await desk.api('/auth/login','POST',admin);await desk.reload()
  const home=(await desk.api('/llm/providers')).find(x=>x.name==='flows-home')||await desk.api('/llm/providers','POST',{name:'flows-home',kind:'ollama',base_url:`http://${hostname()}:8097`,model:'gemma-test',enabled:true,is_free:true,daily_calls:200})
  if(home.base_url&&!home.base_url.includes(hostname()))await desk.api('/llm/providers/'+home.id,'PUT',{name:'flows-home',kind:'ollama',base_url:`http://${hostname()}:8097`,model:'gemma-test',enabled:true,is_free:true,daily_calls:200})
  // A copy that was kept (KEEP=1) may still have what a test that failed left behind.
  const left=await flow(desk,'午間研究');if(left){await desk.api('/research-flows/'+left.id,'PUT',{name:left.name,description:'',enabled:false,...left.minutes,times:[]});await desk.api('/research-flows/'+left.id,'DELETE')}
  for(const x of (await desk.api('/research-roles')).roles)if(x.made)await desk.api('/research-roles/'+x.id,'DELETE')
  const route={llm_mode:'local_only',local_provider_id:home.id,cloud_provider_id:null,think:null}
  for(const id of ['A3','A6'])await desk.api('/research-roles/'+id,'PUT',{route,ai:true,max_calls:100})

  // ---------- the list, the times, a copy ----------
  const engine=await desk.api('/settings/scheduler');await desk.open('ai/flows');if(!engine.enabled)await desk.press('恢復自動執行','main');await desk.sees(['盤前研究','編排','下次開始'],'finds the flows with their times')
  await desk.press('暫停全部','main');await desk.sees(['自動執行已暫停','恢復自動執行'],'stops everything that starts by itself');check(!(await desk.api('/settings/scheduler')).enabled,'desk: and the program knows')
  const all=(await desk.api('/research-flows')).flows,first=all.find(x=>x.steps.some(s=>s.id==='digest')&&x.times.length);await look(desk,'flows')
  await card(desk,first.name,'看每一步在做什麼');await desk.press('新增流程','main');await choose(desk,'名稱','午間研究');await choose(desk,'從哪裡開始',first.id);await choose(desk,'幾點開始','12:10');await look(desk,'flows new')
  const clocks=[await value(desk,'資料截止'),await value(desk,'寄出'),await value(desk,'最後期限')];check(clocks.every((x,i)=>x>(clocks[i-1]||'12:10')),`desk: minutes are shown as clock times (${clocks.join('、')})`)
  await choose(desk,'寄出','12:12');await desk.sees('時間順序要是：開始 → 資料截止 → 寄出 → 最後期限','a message before the data is complete is refused','dialog');await choose(desk,'寄出',clocks[1]);await desk.press('建立並編排','dialog')
  await desk.page.waitForSelector('.editor.wide');await desk.sees(['編排：午間研究','12:10 開始'],'the copy opens to be arranged');const mine=await flow(desk,'午間研究'),start=await shape(desk);check(!mine.enabled&&mine.draft,'desk: and it does not run yet')
  check(start.downloads.length>=2&&start.layers.flat().includes('digest')&&start.end.join()==='report,send',`desk: with the steps of the other flow (${JSON.stringify(start)})`)

  // ---------- the mouse ----------
  const rest=start.layers.flat().filter(x=>x!=='digest');for(const x of rest){await desk.page.click(at('block',x));await desk.press('移除','.editor-block')}
  await is(desk,[['digest']],'blocks can be taken out')
  let open=await drag(desk,at('add','quality'),at('place','gap:0'),()=>lit(desk));await is(desk,[['quality'],['digest']],'a step dragged above the first layer makes a layer of its own');check(open.includes('gap:0')&&open.includes('layer:0')&&!open.includes('zone:downloads')&&!open.includes('zone:report'),`desk: only the places that are allowed light up (${open.join('、')})`)
  await said(desk,'加到第 1 層','says where it went');check(await desk.text('.editor-block h2')===(await desk.text(at('block','quality')+' strong')),'desk: and its settings are open')
  await drag(desk,at('add','screen'),at('place','layer:1'));await is(desk,[['quality'],['digest','screen']],'another one beside a step')
  await drag(desk,at('block','screen'),at('place','at:1:0'));await is(desk,[['quality'],['screen','digest']],'dropped on a block it goes in front of it')
  await drag(desk,at('block','quality'),at('place','zone:report'));await said(desk,'彙整固定只有一個','a place that is not allowed says why');await is(desk,[['quality'],['screen','digest']],'and the block is back where it was')
  await drag(desk,at('block','quality'),at('place','zone:downloads'));await said(desk,'不能和下載放在一起','as does the place for the downloads')
  await drag(desk,at('block','quality'),at('place','gap:2'));await is(desk,[['screen','digest'],['quality']],'below all others');await desk.press('復原','.editor-top');await is(desk,[['quality'],['screen','digest']],'one step back')
  const [bx,by]=await middle(desk,at('block','screen'));await desk.page.mouse.move(bx,by);await desk.page.mouse.down();await desk.page.mouse.move(bx+30,by+30,{steps:5});await desk.page.waitForSelector('.step-block.held');await desk.page.keyboard.press('Escape');await desk.page.mouse.up();await is(desk,[['quality'],['screen','digest']],'Esc puts it back')

  // ---------- the keyboard ----------
  const key=k=>desk.page.keyboard.press(k).then(()=>wait(260)),spoken=()=>desk.page.evaluate(()=>[...document.querySelectorAll('[aria-live]')].map(x=>x.textContent).join(' '))
  await desk.page.focus(at('block','quality'));await key('Space');await desk.page.waitForSelector('.step-block.held');check(/拿起「/.test(await spoken()),`desk: what is picked up is read out (${await spoken()})`)
  await key('ArrowDown');const over=await spoken();check(/放到/.test(over),`desk: and where it would go (${over})`);for(let i=0;i<8&&!/在第 3 層的位置/.test(await spoken());i++)await key('ArrowDown');await key('Space');await is(desk,[['screen','digest'],['quality']],'the arrow keys move it below all others')
  await desk.page.focus(at('block','quality'));await key('Space');await key('ArrowUp');await key('Escape');await is(desk,[['screen','digest'],['quality']],'Esc leaves it where it was')
  await desk.page.focus(at('block','digest'));await key('Enter');check(await desk.until(async()=>(await desk.text('.editor-block h2'))===(await desk.text(at('block','digest')+' strong'))),'desk: Enter opens the settings');await look(desk,'editor')

  // ---------- a role of its own ----------
  await desk.press('新增自訂角色','.editor-add');await desk.page.waitForSelector('.templates');await look(desk,'editor templates')
  await desk.page.evaluate(()=>[...document.querySelectorAll('.templates button')].find(x=>x.innerText.startsWith('產業分析師')).click());await desk.page.waitForSelector('.data-choice');await look(desk,'editor new role');await desk.press('建立角色','dialog');await desk.done()
  const industry=(await desk.api('/research-roles')).roles.find(x=>x.name==='產業分析師');await is(desk,[['screen','digest'],['quality',industry.id]],'a role from a template stands in the last layer')
  await drag(desk,at('block',industry.id),at('place','gap:2'));await is(desk,[['screen','digest'],['quality'],[industry.id]],'and can be dragged like the others')
  await desk.press('資料與模型','.editor-block');await desk.sees(['會收到的上游結果','跟著角色的設定'],'what it reads is said','.editor-block');await look(desk,'editor role data');await desk.press('交接 JSON','.editor-block');await desk.sees('evidence_ids','the form of what it hands on','.editor-block')

  // ---------- leaving ----------
  desk.asked.length=0;await desk.page.evaluate(()=>{location.hash='home'});await desk.page.waitForSelector('dialog.ask');check((await desk.text('dialog.ask')).includes('還沒有存成草稿'),'desk: asks before something unsaved is left');await desk.press('取消','dialog.ask');check(await desk.page.evaluate(()=>location.hash)===`#ai/flows/${mine.id}/edit`&&(await layers(desk)).includes(industry.id),'desk: and stays when told to')
  await desk.press('儲存草稿','.editor-top');await desk.sees('草稿 第','saves a draft','.editor-top');await desk.reload();await desk.page.waitForSelector('.editor.wide');await is(desk,[['screen','digest'],['quality'],[industry.id]],'which is there after loading again')

  // ---------- trying and putting to use ----------
  asked.length=0;await desk.press('試跑整個流程','.editor-top');await desk.sees(['會問模型 3 次','不會寄出'],'says what a trial costs','dialog');await look(desk,'editor trial');await desk.press('開始試跑','dialog');await desk.sees('試跑通過：3 個 AI 步驟都沒問題','the whole flow is tried');check(asked.length===3,`desk: with one question for each step (${asked.length})`);await look(desk,'editor tried')
  check(asked[1]?.messages[1].content.includes('半導體受到留意'),'desk: and the role read what the step above it had found')
  await desk.press('啟用流程','.editor-top');await desk.sees(['一起啟用的 prompt 草稿','產業分析師','試跑通過'],'the text of the new role goes with it','dialog');await look(desk,'editor activate')
  await desk.page.evaluate(()=>[...document.querySelectorAll('dialog .modal-actions button')].at(-1).click());await desk.done();await desk.sees('使用中 第','is in use','.editor-top');check((await flow(desk,'午間研究')).ready,'desk: and ready to be run')

  // ---------- times ----------
  await desk.press('流程','.editor-top');await card(desk,'午間研究','名稱與時間');await choose(desk,'幾點開始','12:20');await desk.press('再加一個開始時間','dialog');await desk.sees('08:00 開始的那一次','a second start is said in clock times','dialog');await look(desk,'flows times');await desk.press('儲存','dialog');await desk.done()
  let now=await flow(desk,'午間研究');check(now.enabled&&now.times.map(t=>t.start).sort().join()==='08:00,12:20','desk: on, with two starts');await desk.sees(['12:20 開始','08:00 開始'],'both are on the card')
  await card(desk,'午間研究','名稱與時間');await desk.page.evaluate(()=>[...document.querySelectorAll('dialog .start-time')].at(-1).querySelector('.row-actions button').click());await desk.press('儲存','dialog');await desk.done();now=await flow(desk,'午間研究');check(now.times.length===1,'desk: one is taken away again')

  // ---------- a run by hand: nothing is downloaded here, so those steps are taken out first, which makes a second version ----------
  await card(desk,'午間研究','編排');await desk.page.waitForSelector('.editor.wide');for(const x of start.downloads){await desk.page.click(at('block',x));await desk.press('移除','.editor-block')}
  await desk.press('啟用流程','.editor-top');await desk.sees('下一次執行就會用這個編排','a changed flow is put to use without saving it first','dialog');await desk.page.evaluate(()=>[...document.querySelectorAll('dialog .modal-actions button')].at(-1).click());await desk.done();await desk.sees('使用中 第 2 版','as the second version','.editor-top');await desk.press('流程','.editor-top')
  asked.length=0;await card(desk,'午間研究','立即執行');await desk.sees('執行中','runs when asked');check(await desk.until(async()=>!!(await flow(desk,'午間研究')).last_run?.ended_at),'desk: and comes to an end');const run=(await flow(desk,'午間研究')).last_run
  await desk.open('ai/logs');await desk.sees([`午間研究 · 今天`,'產業分析師','過去的執行'],'every step of it is in the log');await look(desk,'logs run');check(!!run&&(await desk.api('/research-runs/'+run.id)).steps.length>=5,'desk: with all steps')

  // ---------- a prompt ----------
  says['改成看電子股']={summary:'電子股最受留意'};await desk.open('ai/roles/'+industry.id);await desk.sees(['產業分析師','自訂','用在 午間研究'],'a role has a page of its own');const text=await value(desk,'Prompt','.role-main');await choose(desk,'Prompt',text+'\n改成看電子股。','.role-main');await desk.sees('看改了哪裡','a changed text can be compared','.role-main')
  await desk.press('試跑並比較','.role-main');await desk.page.waitForSelector('.compare .after .answer');await desk.sees(['半導體受到留意','電子股最受留意'],'both texts are answered side by side','.compare');await look(desk,'roles tried')
  await desk.page.evaluate(()=>[...document.querySelectorAll('.role-main .row-actions button')].find(x=>x.innerText.startsWith('啟用')).click());await desk.sees('使用中：第 2 版','the new text is in use','.role-main')
  await desk.press('歷史版本','.role-main');await desk.sees(['第 1 版','第 2 版'],'both versions are kept','dialog');await look(desk,'roles versions');await desk.press('換回這一版','dialog');await desk.sees('使用中：第 1 版','and one can go back','.role-main')
  await desk.press('資料與模型','.role-main');await look(desk,'roles data');await desk.press('名稱與封存','.role-main');check(await desk.page.$eval('.role-main .danger',x=>x.disabled),'desk: a role in use cannot be deleted')
  await desk.open('ai/roles/receipt');const locked=await desk.page.$('.role-main textarea[readonly]');check(!!locked||(await desk.text('.role-main')).includes('找不到'),'desk: a text that belongs to the program can only be read')
  const only=(await desk.api('/prompts')).filter?.(x=>!x.editable)||[];for(const x of only.slice(0,5)){await desk.open('ai/roles/'+x.id);if(!await desk.until(()=>desk.page.$('.role-main textarea[readonly]')))problems.push(`desk: ${x.id} is not shown for reading`)}
  fits(desk,'everything on the way fits and can be read, in both looks')

  // ---------- the same on a phone ----------
  const phone=await person('phone',360);await phone.api('/auth/login','POST',admin);await phone.reload();await phone.open('ai/flows');await phone.sees('午間研究','finds the flow');await look(phone,'flows');await card(phone,'午間研究','編排');await phone.page.waitForSelector('.editor .pipeline');await phone.sees('編排：午間研究','opens it')
  check(!await phone.page.$('.editor-add')&&!await phone.page.$('.step-block.movable'),'phone: nothing has to be dragged');await look(phone,'editor')
  const tap=async x=>{await phone.page.$eval(at('block',x),e=>e.click());await phone.page.waitForSelector('dialog .block-settings')},shut=()=>phone.press('關閉','dialog')
  await tap('quality');await look(phone,'editor block');await phone.press('上一層','dialog');await is(phone,[['screen','digest','quality'],[industry.id]],'a button moves a step up, and the empty layer is gone')
  await phone.press('在同一層往前','dialog');await is(phone,[['screen','quality','digest'],[industry.id]],'another one moves it forward');await choose(phone,'放在','gap:2');await is(phone,[['screen','digest'],[industry.id],['quality']],'or it is put into a layer of its own');await phone.press('移除','dialog');await is(phone,[['screen','digest'],[industry.id]],'taken out');await phone.press('復原','.editor-top');await is(phone,[['screen','digest'],[industry.id],['quality']],'and back again')
  await tap(industry.id);await look(phone,'editor role');await phone.press('下一層','dialog');await is(phone,[['screen','digest'],['quality',industry.id]],'one layer down');await shut()
  await phone.press('加入','.pipeline');await phone.page.waitForSelector('dialog.sheet .add-list');await look(phone,'editor add');await phone.press('新增自訂角色','dialog');await phone.page.waitForSelector('.templates');await phone.page.evaluate(()=>[...document.querySelectorAll('.templates button')].find(x=>x.innerText.startsWith('反方檢查')).click());await phone.page.waitForSelector('.data-choice');await look(phone,'editor new role');await phone.press('建立角色','dialog')
  const against=await (async()=>{await phone.until(async()=>(await phone.api('/research-roles')).roles.some(x=>x.name==='反方檢查'));return (await phone.api('/research-roles')).roles.find(x=>x.name==='反方檢查').id})();await is(phone,[['screen','digest'],['quality',industry.id],[against]],'somebody who objects stands below the others')
  await shut().catch(()=>{});asked.length=0;await phone.press('試跑整個流程','.editor-top');await phone.press('開始試跑','dialog');await phone.sees('試跑通過：4 個 AI 步驟都沒問題','the flow with an objection passes');await look(phone,'editor tried')
  await phone.press('版本','.editor-top');await phone.page.waitForSelector('dialog .versions');await look(phone,'editor versions');await shut()
  for(const [page,where] of [['ai/roles','roles'],['ai/roles/'+industry.id,'role'],['ai/logs/'+run.id,'logs run'],['ai/settings','settings']]){if(page==='ai/roles')await phone.page.evaluate(()=>{location.hash='ai/roles'});else await phone.open(page);if(await phone.page.$('dialog.ask'))await phone.agree();await phone.quiet();await look(phone,where)}
  fits(phone,'everything fits a narrow phone, in both looks')

  // ---------- put away again ----------
  await phone.close();await desk.open(`ai/flows/${mine.id}/edit`);await desk.page.waitForSelector('.editor.wide');await desk.press('版本','.editor-top')
  if(await desk.page.evaluate(()=>[...document.querySelectorAll('dialog button')].some(x=>x.innerText.trim()==='放棄草稿'))){await desk.press('放棄草稿','dialog');await desk.agree();await desk.done().catch(()=>{})}else await desk.press('關閉','dialog')
  await desk.open('ai/roles/'+against);await desk.press('名稱與封存','.role-main');await desk.press('封存','.role-main');await desk.agree();await desk.sees('已封存','a role can be put away','.role-main')
  await desk.open('ai/flows');await card(desk,'午間研究','名稱與時間');await tick(desk,'使用這個流程');await desk.press('儲存','dialog');await desk.done();await card(desk,'午間研究','名稱與時間');await desk.press('刪除流程','dialog');await desk.agree();check(await desk.until(async()=>!await flow(desk,'午間研究')),'desk: a flow can be deleted')
  for(const id of [industry.id,against]){await desk.open('ai/roles/'+id);await desk.press('名稱與封存','.role-main');await desk.press('刪除','.role-main');await desk.agree();await desk.quiet()}
  check(!(await desk.api('/research-roles')).roles.some(x=>x.made),'desk: and so can roles nobody uses')
  await desk.open('ai/settings');await tick(desk,'暫停全部自動執行','main');check(await desk.until(async()=>(await desk.api('/settings/scheduler')).enabled),'desk: everything starts by itself again');await desk.api('/settings/scheduler','PUT',{enabled:engine.enabled,catch_up:engine.catch_up})
  await desk.open('settings/admin/users/events');await desk.sees(['啟用流程版本','新增 AI 角色'],'what was changed is on record')

  // ---------- who may not ----------
  const other=await person('other',1440);await newcomer(desk,other,'rina','莉娜','member');await other.reload();for(const p of ['ai/flows','ai/roles','ai/logs','ai/settings'])if(await other.open(p),!await other.until(async()=>(await other.text()).includes('你不能使用這一頁')))problems.push(`a member can open ${p}`)
  check(!(await other.text('.sidebar')).includes('AI 與流程'),'other: a member finds nothing of this in the menu');await other.close()
}catch(e){console.log(e);problems.push(e.message)}
await finish()
