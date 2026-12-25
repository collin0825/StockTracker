// People who make their own account, in a real browser: from a sign-up link to a shared ledger, through Tailscale,
// and out again. The Tailscale headers are added here as Tailscale Serve would; nginx and the API are the real ones.
// Started by scripts/test-ui.sh against an empty copy of the application.
import {SHOTS,check,finish,person,problems} from './person.js'

const PASSWORD='browser-test-Own-1'
const tick=(who,words,scope='main')=>who.until(()=>who.page.evaluate((w,s)=>{const l=[...document.querySelectorAll(s+' label')].find(x=>x.innerText.includes(w));l?.querySelector('input').click();return !!l},words,scope))
const screens=[];const look=async(who,where)=>{screens.push(where);for(const x of await who.looks(where))problems.push(`${who.name} ${x}`);if(process.env.SEE)await who.page.screenshot({path:`${SHOTS}/see-${who.name}-${screens.length}.png`,fullPage:true})}
const register=async(who,name,shown)=>{
  await who.fill('input[name=new-username]',name);await who.fill('input[name=display-name]',shown);await who.fill('input[name=new-password]',PASSWORD);await who.fill('input[name=new-password-again]',PASSWORD)
  await who.press('建立帳號','.login');await who.until(()=>who.page.$('.app-shell'))
}
const link=async who=>{await who.page.waitForSelector('dialog code');const found=await who.text('dialog code');await who.press('關閉','dialog');return found}
const through=(who,login,name,ip)=>who.page.setExtraHTTPHeaders({'Tailscale-User-Login':login,'Tailscale-User-Name':name,'X-Forwarded-For':ip})

try{
  // ---------- closed at first; the administrator lets people in with a link ----------
  const boss=await person('boss',1280),nina=await person('nina',360);await nina.never('建立新帳號','nobody can register at first','.login')
  await boss.api('/auth/login','POST',{username:'helper',password:process.env.INITIAL_ADMIN_PASSWORD});await boss.reload();await boss.open('settings/admin/users');await boss.press('註冊與登入方式','main')
  await tick(boss,'有註冊連結才能註冊');await boss.press('保存設定','main');await boss.fill('main input[placeholder="例如 家人"]','家人');await boss.fill('main .three input[type=number]','1');await boss.press('產生連結','main')
  const signup=await link(boss);await boss.sees(['家人','可以使用','0／1 人'],'made a sign-up link');await look(boss,'sign-up settings')

  // ---------- one person with that link ----------
  await nina.page.goto('about:blank');await nina.visit(signup);await nina.sees('建立你的帳號','the link opens the form','.login');check(!nina.page.url().includes('reg_'),'nina: the secret left the address bar');await look(nina,'register')
  await register(nina,'nina','妮娜');await nina.sees(['總資產總覽','還沒有帳戶','新增帳戶'],'is in at once, with an empty ledger of one’s own')
  await nina.open('settings/admin/users');await nina.never('註冊與登入方式','a member and nothing more')
  await nina.open('ledger/family');await nina.fill('main input[placeholder="例如 我們家"]','我們家');await nina.press('建立','main');await nina.sees('1 位成員 · 你是擁有者','made a household')
  await nina.press('邀請','main');await nina.sees('可以用這個連結直接建立一個','the invitation is enough for a new account','dialog');await nina.press('產生連結','dialog');const invitation=await link(nina)

  // ---------- the other with the invitation ----------
  const leo=await person('leo',1280);await leo.page.goto('about:blank');await leo.visit(invitation);await leo.sees(['收到共用帳本的邀請','可以建立一個'],'told what the link is','.login');await look(leo,'invited')
  await leo.press('建立新帳號','.login');await register(leo,'leo','里歐');await leo.sees(['我們家','記帳者'],'goes on to the invitation','dialog');await leo.press('加入','dialog');await leo.sees('你是記帳者','joined','.space-bar')
  await nina.reload();await nina.open('ledger/family');await nina.sees(['2 位成員','里歐'],'sees the new member')

  // ---------- the link is used up ----------
  const late=await person('late',360);await late.page.goto('about:blank');await late.visit(signup);await late.sees('額滿','is told that the link does not work','.login');await late.never('建立新帳號','and gets no form','.login');await late.close();await leo.close()
  await boss.press('全部登入紀錄','main');await boss.sees(['自己註冊','註冊連結','家庭邀請'],'the record says how they came')

  // ---------- Tailscale: nothing until it is switched on ----------
  const kai=await person('kai',360);await through(kai,'Kai.Lin@example.com','=?utf-8?q?=E6=9E=97=E5=87=B1?=','100.101.102.103');await kai.reload();await kai.never('Tailscale','a header alone means nothing','.login')
  await boss.press('註冊與登入方式','main');await tick(boss,'開啟 Tailscale 登入');await boss.sees('冒充別人','says what has to be true first');check(await boss.page.evaluate(()=>[...document.querySelectorAll('main button')].find(b=>b.innerText==='保存設定').disabled),'boss: cannot be saved without confirming it')
  await tick(boss,'我確認這個網站只透過');await tick(boss,'第一次使用時可以自動註冊');await look(boss,'switching Tailscale on');await boss.press('保存設定','main');await boss.sees('你現在的連線','saved')
  await kai.reload();await kai.sees(['以 林凱 建立帳號並繼續','kai.lin@example.com'],'recognised','.login');await look(kai,'Tailscale, first time');await kai.press('以 林凱 建立帳號並繼續','.login');await kai.until(()=>kai.page.$('.app-shell'))
  await kai.open('settings/account');await kai.sees(['用 Tailscale 登入','已綁定','設定密碼'],'has an account without a password');await look(kai,'account without a password')

  // ---------- signed out means signed out ----------
  await kai.leave();await kai.sees('以 林凱 繼續','is offered to come back, not brought back','.login');await look(kai,'Tailscale, known')
  await kai.press('以 林凱 繼續','.login');await kai.until(()=>kai.page.$('.app-shell'));await kai.open('settings/account')
  await kai.fill('input[autocomplete=new-password]',PASSWORD);await kai.fill('input[autocomplete=new-password]',PASSWORD,1);await kai.press('設定密碼','main');await kai.sees('變更密碼','set a password');await kai.press('解除','main')
  await kai.sees('輸入密碼確認是你','unlinked');await kai.fill('main section input[autocomplete=current-password]',PASSWORD,1);await kai.press('綁定','main');await kai.sees('已綁定','and linked again')

  // ---------- leaving ----------
  await kai.press('刪除我的帳號','main');await kai.sees(['永久刪除','個人帳本'],'sees what goes','dialog');await kai.fill('dialog input','kai.lin');await kai.fill('dialog input[type=password]',PASSWORD);await look(kai,'deleting an account');await kai.press('永久刪除','dialog')
  await kai.sees('以 林凱 建立帳號並繼續','the account is gone','.login')
  await nina.open('settings/account');await nina.press('刪除我的帳號','main');await nina.sees(['還不能刪除','我們家','唯一擁有者'],'a shared ledger is not left without an owner','dialog')
  await boss.press('帳號','main');await boss.sees(['nina','leo'],'the others are still there');await boss.never('kai.lin','and the one who left is not')
  check(screens.length===8,`${screens.length} screens in both looks can be read and fit`)
}catch(e){problems.push(e.message)}
await finish()
