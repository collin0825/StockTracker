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


def opened(data,side,mode='RGB'):
    """The picture the right way up, on white, at most `side` pixels long, without anything a camera adds."""
    if len(data)>MAX_BYTES:raise ValueError(f'照片太大，請傳 {MAX_BYTES//1_000_000} MB 以內的照片。')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',Image.DecompressionBombWarning)   # checked below, before anything is unpacked
            image=Image.open(io.BytesIO(data),formats=('JPEG','PNG','WEBP'))
        if image.width*image.height>MAX_PIXELS:raise ValueError('照片的尺寸太大，請傳小一點的照片。')
        if image.mode not in ('RGBA','LA','P','PA'):image.draft(mode,(side,side))
        ImageOps.exif_transpose(image,in_place=True)
        if image.mode in ('RGBA','LA','P','PA'):
            rgba=image.convert('RGBA');paper=Image.new('RGB',rgba.size,'white');paper.paste(rgba,mask=rgba.getchannel('A'));rgba.close();image.close();image=paper
        if image.mode!=mode:
            converted=image.convert(mode);image.close();image=converted
        image.thumbnail((side,side));return image
    except (OSError,SyntaxError,Image.DecompressionBombError):raise ValueError('這個檔案不是可以讀的照片（支援 JPEG、PNG、WebP）。') from None


def shrink(data):
    """A smaller JPEG (place, time and device are gone)."""
    with one_at_a_time:
        out=io.BytesIO();img=opened(data,LONG_SIDE)
        try:img.save(out,'JPEG',quality=88);return out.getvalue()
        finally:img.close()


def codes(data,enough=lambda found:bool(found)):
    """The contents of the QR codes as bytes: Chinese in them follows no single encoding. Tries harder until
    `enough` is satisfied: sharper, larger, both, and with one threshold for the whole picture."""
    with one_at_a_time:return _codes(data,enough)


def _codes(data,enough):
    import zxingcpp
    grey=opened(data,CODE_SIDE,mode='L');found=[]
    larger=lambda x:x.resize((x.width*2,x.height*2),Image.Resampling.LANCZOS) if max(x.size)<=CODE_SIDE*5//8 else x
    sharper=lambda x,radius:x.filter(ImageFilter.UnsharpMask(radius,300,0))   # a hand that moved, or a little out of focus
    def sharp_large(x):
        big=larger(x)
        try:return sharper(big,5)
        finally:
            if big is not x:big.close()
    def contrast_sharp(x):
        s=sharper(x,3)
        try:return ImageOps.autocontrast(s,cutoff=2)
        finally:s.close()
    try:
        for make,threshold in ((lambda:grey,'LocalAverage'),(lambda:sharper(grey,2),'LocalAverage'),(lambda:larger(grey),'LocalAverage'),(lambda:sharp_large(grey),'LocalAverage'),(lambda:contrast_sharp(grey),'GlobalHistogram')):
            pic=make()
            try:
                for code in zxingcpp.read_barcodes(pic,formats=zxingcpp.BarcodeFormat.QRCode,binarizer=getattr(zxingcpp.Binarizer,threshold)):
                    if code.valid and code.bytes and bytes(code.bytes) not in found:found.append(bytes(code.bytes))
            finally:
                if pic is not grey:pic.close()
            if enough(found):break
    finally:grey.close()
    return found
