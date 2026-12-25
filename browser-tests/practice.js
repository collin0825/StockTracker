// The research pages at work: a member at a desk and one at a phone who follow shares, change a strategy, let it search, look
// at one result closely, try it on the past, trade with practice money and watch a price. Then an administrator and a report,
// and what a member and somebody who only looks on do not find. Nothing here asks a model or an exchange.
// Started by scripts/test-ui.sh, against the made-up market of market.py; SEE=1 keeps a picture of every window that is opened.
import {check,finish,person,problems} from './person.js'
import {newcomer,research,signIn} from './life.js'

const PAGES='research,research/stock,research/flows,research/strategies,research/screener,research/scorecard,research/backtests,research/paper,research/monitor,research/reports'.split(',')
const WRITING=['執行選股','新增策略','編輯條件','複製','回測比較','產生草稿','加入自選','已追蹤','補抓','建立模擬','處理待成交','新增規則','執行回測','新增筆記','上移','發送此報告'],RUNNING=['手動整理一次','管理大盤來源','產生規則預覽','更新追蹤','查看執行紀錄','設定來源','到資料來源設定金鑰']
const buttons=who=>who.page.$$eval('main button',all=>all.filter(x=>x.checkVisibility()).map(x=>x.innerText.trim()))

/** Writes into the field that is called `label`, or ticks it. */
async function set(who,label,value,scope='main'){
  const found=await who.until(()=>who.page.evaluate((label,value,scope)=>{
    const l=[...document.querySelectorAll(scope+' label')].find(x=>x.innerText.trim().startsWith(label)),e=l?.querySelector('input,select,textarea')||document.querySelector(`${scope} [aria-label="${label}"]`);if(!e||e.disabled)return false
    if(['checkbox','radio'].includes(e.type)){if(e.checked!==value)e.click();return true}
    if(e.tagName==='SELECT'&&![...e.options].some(o=>o.value===String(value)))return false
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e),'value').set.call(e,value);e.dispatchEvent(new Event(e.tagName==='SELECT'?'change':'input',{bubbles:true}));return true
  },label,value,scope));if(!found)throw new Error(`${who.name} ${who.at}: no field「${label}」`)
}
const pick=(who,id)=>set(who,'選擇股票',id)
const said=(who,words)=>who.sees(words,`says 「${words}」`,'.toast')
/** Presses a button inside the card or row that contains `words`. */
const within=async(who,sel,words,label)=>{if(!await who.until(()=>who.page.evaluate((sel,words,label)=>{const b=[...document.querySelectorAll(sel)].find(x=>x.innerText.includes(words))?.querySelectorAll('button'),x=[...b||[]].find(x=>!label||x.innerText.trim()===label);x?.click();return !!x},sel,words,label)))throw new Error(`${who.name} ${who.at}: no「${label||words}」`);await who.quiet()}

async function practise(who,other){
  const bad=[],look=async where=>bad.push(...await who.looks(where)),chart=()=>who.page.waitForSelector('main .chart canvas')
  // ---------- one stock, and the list of those one follows ----------
  await who.reload();await who.open('research');await who.sees('還沒有自選股','starts without shares to follow');await look('research at first')
  await who.open('research/stock');await pick(who,'TWSE:9101');await chart();await who.press('加入自選','main');await said(who,'自選清單已更新')
  check((await who.api('/instruments')).filter(x=>x.watched).map(x=>x.id).join()==='TWSE:9101',`${who.name}: follows it`)
  await who.sees(['已追蹤','背景正在補抓歷史日線','消息與公告','測試1（9101）公告十一月營收'],'is told that the history is on its way, and what is new about it');await who.never('測試2 董事會','but nothing about another stock')
  await who.press('週 K','main');await who.sees(['根週 K','本週'],'weeks as well as days')
  await set(who,'新的筆記','跌破季線就算想法錯了。');await who.press('新增筆記','main');await said(who,'研究筆記已保存');await who.sees('跌破季線就算想法錯了。','keeps the note');await look('one stock')
  await pick(who,'TWSE:9102');await who.sees('測試2 董事會通過股利分派','another stock, its own news');await who.never('跌破季線','and its own notes');await who.press('加入自選','main');await said(who,'自選清單已更新')
  await who.open('research');await who.sees(['1. 9101 測試1','2. 9102 測試2','自選股顯示順序','籌碼與事件'],'both are on the first page');await who.press('下移 測試1','main');await said(who,'自選順序已保存')
  await who.sees(['1. 9102 測試2','2. 9101 測試1'],'in the order that was chosen');check((await who.api('/dashboard')).watchlist.map(x=>x.code).join()==='9102,9101',`${who.name}: also for the server`)

  // ---------- a strategy: a new version, a sentence, a search ----------
  await who.open('research/strategies');await who.page.waitForSelector('.strategy-grid');const first=(await who.api('/strategies'))[0]
  await within(who,'.strategy-grid .panel',first.name,'編輯條件');await who.sees(`儲存後會變成 v${first.version+1}`,'says what saving does');await look('strategy form')
  await set(who,'策略名稱','我改過的策略');await set(who,'權重 %','1');await who.sees('要剛好 100','weights that do not add up');check(await who.page.evaluate(()=>[...document.querySelectorAll('main button')].find(x=>x.innerText==='儲存為新版本').disabled),`${who.name}: cannot be saved`)
  await set(who,'權重 %',String(first.spec.factors[0].weight));await set(who,'啟用，每天選股時一起跑',true);await set(who,'股票範圍','all');await set(who,'條件組合','any')
  await who.page.evaluate(()=>{for(const x of document.querySelectorAll('.scroll-target details'))x.open=true});await set(who,'最低加權分數','0');await set(who,'最低官方成交額 TWD','0')
  await who.press('儲存為新版本','main');await said(who,'策略已儲存');await who.sees(['我改過的策略',`v${first.version+1}`],'a new version')
  await within(who,'.strategy-grid .panel','我改過的策略','版本紀錄');await who.sees([`v${first.version+1}`,`v${first.version}`,'目前'],'the version before is still there','dialog');await look('versions');await who.press('關閉','dialog');await who.done()
  await set(who,'策略需求','只看自選股，放量突破，停損8%，停利16%，持有20日');await who.press('產生草稿','main');await said(who,'草稿已產生');await who.page.waitForSelector('.scroll-target');await set(who,'策略名稱','一句話寫的策略');await who.press('儲存策略','main');await said(who,'策略已儲存')
  const written=(await who.api('/strategies')).find(x=>x.name==='一句話寫的策略');check(written?.spec.universe==='watchlist'&&written.spec.stop_pct===8&&written.spec.target_pct===16,`${who.name}: a sentence became a strategy`)
  await within(who,'.strategy-grid .panel','我改過的策略','去選股');await who.sees(['我改過的策略','還沒有選股結果'],'which has not searched yet');await who.press('執行選股','main');await said(who,'選股結果已保存')
  await who.sees('24 檔','looked at every stock');const run=await who.api('/screening-runs/'+(await who.api('/screening-runs?limit=1'))[0].id),best=run.result.rows[0];check(best.status==='candidate',`${who.name}: finds some (${run.result.summary.matched})`);await look('search result')
  await who.page.evaluate(code=>[...document.querySelectorAll('main button')].find(x=>x.innerText.includes(code)).click(),best.instrument.code)
  await who.sees([best.instrument.code+' '+best.instrument.name,'加權分數','風險參考','為什麼現在關注'],'one of them closely','dialog');await look('research card');await who.press('開啟個股 K 線','dialog');await who.done();check(await who.page.evaluate(()=>location.hash==='#research/stock'),`${who.name}: on to the stock`);await who.sees(best.instrument.name,'the same one','.stock-bar')

  // ---------- trying it on the past ----------
  await who.open('research/strategies');await who.press('回測比較','main');await set(who,'普通股','TWSE:9101','dialog');await set(who,'公司事件還沒驗證',true,'dialog');await who.press('執行並儲存','dialog');await said(who,'回測比較已保存');await who.sees(['樣本外','限制、驗證與成交明細'],'two strategies on the same past','dialog');await look('comparison');await who.press('關閉','dialog');await who.done()
  await who.open('research/backtests');await set(who,'選擇股票','TWSE:9102');await set(who,'短均線（日）','5');await set(who,'長均線（日）','20');await set(who,'公司事件還沒驗證',true);await who.press('執行回測','main');await said(who,'回測完成');await who.sees(['策略報酬','同期持有不動','資金曲線','成交明細','9102 測試2 · 均線交叉'],'the curve and every trade');await look('back-test');check((await who.api('/backtests')).length===3,`${who.name}: and all are kept`)

  // ---------- practice money ----------
  await who.open('research/paper');await who.press('建立模擬帳戶','main');await set(who,'帳戶名稱','練習','dialog');await set(who,'初始虛擬資金','500000','dialog');await look('practice account');await who.press('建立帳戶','dialog');await who.done();await who.sees(['練習總資產','500,000'],'an account')
  await set(who,'選擇股票','TWSE:9101');await set(who,'操作理由','回檔到月線');await who.press('加入模擬委託','main');await said(who,'模擬委託已建立');await who.sees(['買進 1,000 股','回檔到月線','現在有 1 筆在等'],'an order that waits');await who.press('處理待成交委託','main');await said(who,'待成交的委託已檢查');await look('practice')

  // ---------- a price to watch ----------
  await who.open('research/monitor');await pick(who,'TWSE:9101');await set(who,'觸發價','30');await who.press('新增規則','main');await said(who,'規則已建立');await who.sees('9101 測試1 價格 ≥ 30','a rule')
  await set(who,'測試價格','29');await who.press('測試','main');await said(who,'沒有規則被觸發');await set(who,'測試價格','31.5');await who.press('測試','main');await said(who,'觸發了 1 條規則');await who.sees('31.5','which is listed')
  await who.page.evaluate(()=>[...document.querySelectorAll('main .items input[type=checkbox]')][0].click());await said(who,'規則已更新');check((await who.api('/monitor')).rules[0].enabled===false,`${who.name}: and can be switched off`)
  await who.open('research/reports');await who.sees('還沒有報告','no report without a bot of one\'s own');await look('no report')
  const theirs=await Promise.all(['/notes?iid=TWSE:9101','/paper/accounts','/backtests'].map(p=>other.api(p)));check(theirs.every(x=>!JSON.stringify(x).includes('跌破季線就算想法錯了。')&&!x.some(y=>y.name==='練習')),`${who.name}: nobody else sees any of it`)
  if(bad.length)await who.page.screenshot({path:`${process.env.SHOTS}/failed-${who.name}.png`})
  check(!bad.length,`${who.name}: every window can be read, touched and fits, in both looks`+bad.map(x=>'\n       '+x).join(''))
}

try{
  const boss=await person('boss',1440);await signIn(boss,'helper')
  const lin=await person('lin',1440),vera=await person('vera',390),yuki=await person('yuki',1440)
  await newcomer(boss,lin,'lin','林小明','admin');await newcomer(boss,vera,'vera','阿姨','viewer');await newcomer(boss,yuki,'yuki','美美','member');await research(lin)
  for(const [name,called,width] of [['mia','小雅',1440],['noah','阿樂',390]]){const who=await person(name,width);await newcomer(boss,who,name,called,'member');await practise(who,yuki);await who.close()}
  await boss.close()

  // ---------- an administrator and a report ----------
  const bad=[];for(const width of [1440,390]){
    const who=await person('lin '+width,width);await signIn(who,'lin');await who.reload();await who.open('research/reports');const before=(await who.api('/reports')).reports.length
    await who.press('產生規則預覽','main');await said(who,'已產生最新的規則預覽');check((await who.api('/reports')).reports.length===before+1,`${who.name}: one more report`)
    await who.page.evaluate(()=>{for(const x of document.querySelectorAll('main details'))x.open=true});check(await who.until(()=>who.page.evaluate(()=>(document.querySelector('.report-image')?.naturalWidth||0)>300)),`${who.name}: with its picture`)
    await who.sees(['上漲／下跌','有法人資料','自選股的文字分析','下載 PNG','資料來源與完整性','到資料來源設定金鑰'],'everything can be opened');bad.push(...await who.looks('report opened'));await who.close()
  }
  // A live source of prices, which there is none of: five bids and offers as it would send them.
  for(const width of [1440,390]){
    const who=await person('live '+width,width);await signIn(who,'lin')
    await who.page.evaluateOnNewDocument(()=>{const side=(from,by)=>Array.from({length:5},(_,i)=>({price:from+by*i,volume:120*(i+1)+7}));window.WebSocket=class{constructor(){setTimeout(()=>{this.onopen?.();this.onmessage?.({data:JSON.stringify({status:'盤中',quote:{mode:'live',last_price:42.35,event_time:new Date().toISOString(),volume_unit:'張',bids:side(42.3,-.05),asks:side(42.4,.05)}})})},50)}send(){}close(){}}})
    await who.reload();await who.open('research/stock');await who.sees(['即時','42.35','42.10','42.60','607','量的單位：張'],'five bids and offers when a source sends them','.orderbook');bad.push(...await who.looks('live prices'));await who.close()
  }
  check(!bad.length,'lin: a report and live prices can be read and fit, in both looks'+bad.map(x=>'\n       '+x).join(''))

  // ---------- what others do not find ----------
  for(const [who,name,never] of [[yuki,'yuki',RUNNING],[vera,'vera',[...RUNNING,...WRITING]]]){
    await signIn(who,name);await who.reload();const odd=[]
    for(const p of PAGES){await who.open(p);await who.until(async()=>(await who.text()).length>40);await who.page.evaluate(()=>{for(const x of document.querySelectorAll('main details'))x.open=true})
      const text=await who.text(),has=await buttons(who);for(const w of never)if(has.some(b=>b.includes(w)))odd.push(`${p}: a button「${w}」`)
      for(const w of [...RUNNING,...name==='vera'?['執行選股後','加入自選之後','加入之後','按「']:[]])if(text.includes(w)&&!has.some(b=>b.includes(w)))odd.push(`${p}: speaks of「${w}」, which is not there`)
      odd.push(...await who.looks(name+' '+p))}
    check(!odd.length,`${name}: finds only what ${name==='vera'?'somebody who looks on':'a member'} may do, on every research page`+odd.map(x=>'\n       '+x).join(''));await who.close()
  }
}catch(e){console.log(e);problems.push(e.message)}
await finish()
