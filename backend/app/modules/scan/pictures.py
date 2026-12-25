"""Pictures people send: opened within limits, made smaller, and searched for QR codes."""
import io
import threading
import warnings
from PIL import Image,ImageFilter,ImageOps

LONG_SIDE=1600             # what a model gets
CODE_SIDE=4000             # what QR codes are looked for in
MAX_PIXELS=50_000_000
MAX_BYTES=10_000_000
FORMATS={'image/jpeg','image/png','image/webp'}
one_at_a_time=threading.Lock()      # an unpacked picture takes up to 150 MB: one at a time


def opened(data,side):
    """The picture the right way up, on white, at most `side` pixels long, without anything a camera adds."""
    if len(data)>MAX_BYTES:raise ValueError(f'照片太大，請傳 {MAX_BYTES//1_000_000} MB 以內的照片。')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',Image.DecompressionBombWarning)   # checked below, before anything is unpacked
            image=Image.open(io.BytesIO(data),formats=('JPEG','PNG','WEBP'))
        if image.width*image.height>MAX_PIXELS:raise ValueError('照片的尺寸太大，請傳小一點的照片。')
        image.draft('RGB',(side,side));image=ImageOps.exif_transpose(image)
        if image.mode in ('RGBA','LA','P','PA'):
            image=image.convert('RGBA');paper=Image.new('RGB',image.size,'white');paper.paste(image,mask=image.getchannel('A'));image=paper
        image=image.convert('RGB');image.thumbnail((side,side));return image
    except (OSError,SyntaxError,Image.DecompressionBombError):raise ValueError('這個檔案不是可以讀的照片（支援 JPEG、PNG、WebP）。') from None


def shrink(data):
    """A smaller JPEG (place, time and device are gone)."""
    with one_at_a_time:out=io.BytesIO();opened(data,LONG_SIDE).save(out,'JPEG',quality=88);return out.getvalue()


def codes(data,enough=lambda found:bool(found)):
    """The contents of the QR codes as bytes: Chinese in them follows no single encoding. Tries harder until
    `enough` is satisfied: sharper, larger, both, and with one threshold for the whole picture."""
    with one_at_a_time:return _codes(data,enough)


def _codes(data,enough):
    import zxingcpp
    grey=opened(data,CODE_SIDE).convert('L');found=[]
    larger=lambda x:x.resize((x.width*2,x.height*2),Image.Resampling.LANCZOS) if max(x.size)<=CODE_SIDE*5//8 else x
    sharper=lambda x,radius:x.filter(ImageFilter.UnsharpMask(radius,300,0))   # a hand that moved, or a little out of focus
    for picture,threshold in ((lambda:grey,'LocalAverage'),(lambda:sharper(grey,2),'LocalAverage'),(lambda:larger(grey),'LocalAverage'),(lambda:sharper(larger(grey),5),'LocalAverage'),(lambda:ImageOps.autocontrast(sharper(grey,3),cutoff=2),'GlobalHistogram')):
        for code in zxingcpp.read_barcodes(picture(),formats=zxingcpp.BarcodeFormat.QRCode,binarizer=getattr(zxingcpp.Binarizer,threshold)):
            if code.valid and code.bytes and bytes(code.bytes) not in found:found.append(bytes(code.bytes))
        if enough(found):break
    return found
