"""One PDF, opened in a process of its own (see pdf.py). Runs as a plain script: nothing of the application is imported.

Standard input: one line of JSON {passwords, render, side, pages}, then the file. Standard output: one JSON object.
Whoever wrote the file may want to break the parser: this process has no secrets in its environment, may not write a
single byte into a file, and ends when it takes too much time or memory.
"""
import base64
import io
import json
import resource
import sys

MAX_CHARS=20_000           # of one page


def limits():
    for name,value in (('RLIMIT_CPU',25),('RLIMIT_AS',1_000_000_000),('RLIMIT_FSIZE',0),('RLIMIT_CORE',0)):
        limit=getattr(resource,name);hard=resource.getrlimit(limit)[1];value=value if hard==resource.RLIM_INFINITY else min(value,hard);resource.setrlimit(limit,(value,value))


def opened(pdfium,data,passwords):
    """(document, number of the password that fits), or (None, None) when there is another one."""
    for n,password in enumerate([None,*passwords]):
        try:return pdfium.PdfDocument(data,password=password),n-1
        except pdfium.PdfiumError as exc:
            if getattr(exc,'err_code',None)!=pdfium.raw.FPDF_ERR_PASSWORD:raise
    return None,None


def letters(raw,page):
    """[x0, x1, base line, height, letter, whether a space follows] of a page the way its text runs, whichever way the page is turned."""
    import ctypes
    from collections import Counter
    from math import pi
    text=page.get_textpage();count=min(raw.FPDFText_CountChars(text),MAX_CHARS);found=[]
    x,y=ctypes.c_double(),ctypes.c_double();box=raw.FS_RECTF()
    turned=Counter(round(raw.FPDFText_GetCharAngle(text,i)/(pi/2))%4 for i in range(0,count,5) if raw.FPDFText_GetUnicode(text,i)>32).most_common(1);turned=turned[0][0] if turned else 0
    for i in range(count):
        code=raw.FPDFText_GetUnicode(text,i)
        if code in (32,0xA0,0x3000) and found and not raw.FPDFText_IsGenerated(text,i):found[-1]=(*found[-1][:5],True)
        if code<=32 or code in (0xA0,0x3000,0xFFFE,0xFFFF) or not raw.FPDFText_GetLooseCharBox(text,i,box) or not raw.FPDFText_GetCharOrigin(text,i,x,y):continue
        left,right,low,high=box.left,box.right,box.bottom,box.top
        x0,x1,base,size=((left,right,-y.value,high-low),(-high,-low,-x.value,right-left),(-right,-left,y.value,high-low),(low,high,x.value,right-left))[turned]
        found.append((x0,x1,base,abs(size) or 1,chr(code),False))
    return found


def wide(char):return char>='\u2e80'


def lines(found):
    """The letters as lines of [x0, x1, text], a new piece wherever there is a wide gap, as between columns."""
    rows=[]
    for letter in sorted(found,key=lambda c:c[2]):
        if rows and abs(letter[2]-rows[-1][0])<=.4*min(letter[3],rows[-1][1]):rows[-1][2].append(letter)
        else:rows.append([letter[2],letter[3],[letter]])
    out=[]
    for _,_,row in rows:
        pieces=[];space=False
        for x0,x1,_,size,char,then in sorted(row):
            if pieces and x0-pieces[-1][1]<=.9*size:
                if x1<=pieces[-1][1]+.01 and pieces[-1][2][-1:]==char:continue   # printed twice, to look bold
                gap=(x0-pieces[-1][1])/size;pieces[-1][2]+=(' ' if space or gap>(.5 if wide(char) and wide(pieces[-1][2][-1]) else .15) else '')+char;pieces[-1][1]=max(x1,pieces[-1][1])
            else:pieces.append([x0,x1,char])
            space=then
        out.append([[round(a,1),round(b,1),t] for a,b,t in pieces])
    return out


def main():
    limits();source=sys.stdin.buffer;asked=json.loads(source.readline());data=source.read()
    import pypdfium2 as pdfium
    raw=pdfium.raw
    try:document,fits=opened(pdfium,data,asked['passwords'])
    except pdfium.PdfiumError:return {'error':'broken'}
    if document is None:return {'error':'locked'}
    if len(document)>asked['pages']:return {'error':'long','pages':len(document)}
    if asked['render'] is None:return {'password':fits,'pages':[lines(letters(raw,document[i])) for i in range(len(document))]}
    pictures=[]
    for i in asked['render']:
        page=document[i];longest=max(page.get_size());out=io.BytesIO()
        page.render(scale=asked['side']/longest).to_pil().convert('L').save(out,'JPEG',quality=90);pictures.append(base64.b64encode(out.getvalue()).decode())
    return {'password':fits,'pictures':pictures}


if __name__=='__main__':
    try:answer=main()
    except MemoryError:answer={'error':'heavy'}
    except Exception as exc:answer={'error':'broken','kind':type(exc).__name__}
    json.dump(answer,sys.stdout)
