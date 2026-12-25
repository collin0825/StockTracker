"""Small PDFs for tests: text at given places, in Chinese, with or without a password."""
import hashlib
import io


def rc4(key,data):
    s=list(range(256));j=0;out=bytearray()
    for i in range(256):j=(j+s[i]+key[i%len(key)])%256;s[i],s[j]=s[j],s[i]
    i=j=0
    for byte in data:i=(i+1)%256;j=(j+s[i])%256;s[i],s[j]=s[j],s[i];out.append(byte^s[(s[i]+s[j])%256])
    return bytes(out)


PAD=bytes.fromhex('28BF4E5E4E758A4164004E56FFFA01082E2E00B6D0683E802F0CA9FE6453697A')
ID=b'0123456789abcdef'


class Lock:
    """The standard security handler with 128-bit keys, which is what most banks use."""
    def __init__(self,password):
        padded=(password.encode()+PAD)[:32];key=hashlib.md5(padded).digest()
        for _ in range(50):key=hashlib.md5(key).digest()
        owner=padded
        for i in range(20):owner=rc4(bytes(b^i for b in key),owner)
        key=hashlib.md5(padded+owner+(-4&0xFFFFFFFF).to_bytes(4,'little')+ID).digest()
        for _ in range(50):key=hashlib.md5(key).digest()
        user=hashlib.md5(PAD+ID).digest()
        for i in range(20):user=rc4(bytes(b^i for b in key),user)
        self.key=key;self.entry=b'<</Filter/Standard/V 2/R 3/Length 128/P -4/O<'+owner.hex().encode()+b'>/U<'+(user+bytes(16)).hex().encode()+b'>>>'

    def __call__(self,number,data):return rc4(hashlib.md5(self.key+number.to_bytes(3,'little')+b'\0\0').digest(),data)


def pdf(pages,password=None,size=(595,842),turn=0,padding=0):
    """`pages`: lists of (x, y from the top, text[, size of the letters]). `turn`: stored sideways, shown upright."""
    wide,high=size;turned={0:'',90:f'0 1 -1 0 {high} 0 cm ',180:f'-1 0 0 -1 {wide} {high} cm ',270:f'0 -1 1 0 0 {wide} cm '}[turn].encode()
    lock=Lock(password) if password else None;hidden=lock or (lambda number,data:data);objects={}
    text=lambda number,value:b'<'+hidden(number,value).hex().encode()+b'>'
    objects[1]=b'<</Type/Catalog/Pages 2 0 R>>'
    objects[2]=b'<</Type/Pages/Count %d/Kids[%s]>>'%(len(pages),b' '.join(b'%d 0 R'%(5+2*i) for i in range(len(pages))))
    objects[3]=b'<</Type/Font/Subtype/Type0/BaseFont/MSung-Light/Encoding/UniCNS-UCS2-H/DescendantFonts[4 0 R]>>'
    objects[4]=b'<</Type/Font/Subtype/CIDFontType0/BaseFont/MSung-Light/DW 1000/W[1 95 500]/CIDSystemInfo<</Registry'+text(4,b'Adobe')+b'/Ordering'+text(4,b'CNS1')+b'/Supplement 0>>/FontDescriptor<</Type/FontDescriptor/FontName/MSung-Light/Flags 6/FontBBox[0 -200 1000 900]/ItalicAngle 0/Ascent 880/Descent -120/CapHeight 700/StemV 80>>>>'
    for i,page in enumerate(pages):
        number=5+2*i;content=turned+b''.join(b'BT /F %g Tf %g %g Td <%s> Tj ET\n'%((x[3] if len(x)>3 else 9),x[0],size[1]-x[1],x[2].encode('utf-16-be').hex().encode()) for x in page);content=hidden(number+1,content)
        objects[number]=b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 %d %d]/Rotate %d/Resources<</Font<</F 3 0 R>>>>/Contents %d 0 R>>'%(*(size if turn%180==0 else size[::-1]),turn,number+1)
        objects[number+1]=b'<</Length %d>>stream\n'%len(content)+content+b'\nendstream'
    if lock:objects[max(objects)+1]=lock.entry
    out=io.BytesIO();out.write(b'%PDF-1.6\n'+(b'%'+b'x'*padding+b'\n' if padding else b''));places=[]
    for number,body in sorted(objects.items()):places.append(out.tell());out.write(b'%d 0 obj'%number+body+b'endobj\n')
    start=out.tell();out.write(b'xref\n0 %d\n0000000000 65535 f \n'%(len(places)+1)+b''.join(b'%010d 00000 n \n'%p for p in places))
    out.write(b'trailer<</Size %d/Root 1 0 R/ID[<%s><%s>]%s>>\nstartxref\n%d\n%%%%EOF'%(len(places)+1,ID.hex().encode(),ID.hex().encode(),b'/Encrypt %d 0 R'%max(objects) if lock else b'',start));return out.getvalue()
