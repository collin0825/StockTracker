"""Photos of made-up receipts for the browser tests, written to /shots: two electronic invoices of one shop, large as
from a phone, and one receipt without a code. Runs inside the backend image (scripts/test-ui.sh)."""
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import zxingcpp
from PIL import Image,ImageDraw,ImageFont

day=datetime.now(ZoneInfo('Asia/Taipei')).date()-timedelta(days=1);roc=f'{day.year-1911}{day:%m%d}'
font=ImageFont.truetype('app/assets/NotoSansTC.ttf',90)


def photo(name,lines,codes=(),turn=3):
    # Paper on a table with some grain, so that the file is as large as a real one.
    table=Image.effect_noise((4032,3024),40).convert('L');paper=Image.new('L',(2000,2700),240);pen=ImageDraw.Draw(paper);y=120
    for line in lines:pen.text((150,y),line,font=font,fill=30);y+=150
    x=150
    for code in codes:
        image=zxingcpp.create_barcode(code,zxingcpp.BarcodeFormat.QRCode,ec_level='L').to_image(scale=1);side=image.shape[0]
        paper.paste(Image.frombytes('L',(side,side),bytes(memoryview(image))).resize((side*14,)*2,Image.Resampling.NEAREST),(x,1400));x+=side*14+90
    table.paste(paper.rotate(turn,expand=True,fillcolor=110),(900,60));table.convert('RGB').save(f'/shots/{name}.jpg',quality=92)


def invoice(name,number,total,items):
    left=f'{number}{roc}9999{total:08x}{total:08x}0000000024536806'.encode()+b'ydXZt4LAN1UHN/j1juVcRA=='+f':**********:{len(items)}:{len(items)}:1:{items[0][0]}:{items[0][1]}:{items[0][2]}:'.encode()
    photo(name,['電子發票證明聯',f'{day.year-1911}年{day:%m-%d}',number,f'總計 {total}'],[left,b'**'+':'.join(f'{n}:{q}:{p}' for n,q,p in items[1:]).encode()])


invoice('receipt-first','AB12345678',340,[('乾電池',1,105),('口罩',1,210),('牛奶',1,25)])
invoice('receipt-second','CD12345678',90,[('無糖茶',3,30)])
photo('receipt-paper',['夜市小吃',f'{day:%Y/%m/%d} 19:40','蚵仔煎 80','木瓜牛奶 60','總計 150'])
