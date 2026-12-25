"""Made-up statements for the browser tests, written to /shots: a card statement as PDF with a password, a photographed
page of one, an electricity bill, and a CSV file. Runs inside the backend image (scripts/test-ui.sh)."""
import sys
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from PIL import Image,ImageDraw,ImageFont
sys.path.insert(0,'tests')
from pdfs import pdf

today=datetime.now(ZoneInfo('Asia/Taipei')).date();day=lambda n:today+timedelta(days=n);roc=lambda d:f'{d.year-1911}/{d:%m/%d}'
line=lambda y,*cells:[(x,y,c) for x,c in zip((40,90,150,360,440),cells) if c]
rows=[(f'{day(-25):%m/%d}','感謝您辦理本行自動轉帳繳款','-12,000',''),(f'{day(-20):%m/%d}','統一超商 台北車站','150','5678'),(f'{day(-15):%m/%d}','全聯福利中心','2,360','5678'),(f'{day(-9):%m/%d}','台灣高鐵','1,490','5678')]
page=[(40,50,'國泰世華銀行信用卡帳單',14),(40,75,'卡號 5433-XXXX-XXXX-5678'),(40,95,f'帳單結帳日 {roc(day(-4))}'),(40,111,f'繳款截止日 {roc(day(11))}'),(40,127,'本期新增款項 4,000'),(40,143,'本期應繳總額 4,000'),(40,159,'本期最低應繳金額 1,000'),
    *line(190,'消費日','入帳日','消費明細','新臺幣金額','末四碼')]+[x for n,(d,name,amount,card) in enumerate(rows) for x in line(208+16*n,d,d,name,amount,card)]
save=lambda name,data:open('/shots/'+name,'wb').write(data)
save('statement-locked.pdf',pdf([page],password='A123456789',padding=3_000_000))   # as large as one with pictures in it
save('statement-power.pdf',pdf([[(40,50,'台灣電力公司 繳費通知單'),(40,70,'用電地址 台北市中正區某某路一段 1 號'),(40,100,f'繳費期限 {roc(day(9))}'),(40,120,'應繳總金額 2,346 元')]]))
save('statement.csv',('\ufeff消費日,說明,新臺幣金額\n'+f'{day(-15)},全聯福利中心,2360\n{day(-3)},路易莎咖啡,95\n').encode())
font=ImageFont.truetype('app/assets/NotoSansTC.ttf',44);paper=Image.effect_noise((2400,3200),8).convert('L');sheet=Image.new('L',(2100,1500),240);pen=ImageDraw.Draw(sheet)
for n,(d,name,amount,_) in enumerate(rows):pen.text((120,150+90*n),f'{d}    {name}    {amount}',font=font,fill=30)
paper.paste(sheet.rotate(2,expand=True,fillcolor=110),(120,300));paper.convert('RGB').save('/shots/statement-page.jpg',quality=92)
