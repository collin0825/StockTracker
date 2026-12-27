"""A page as a model can read it. Whatever the size of a picture, the model gets about the same small number of
tokens for it: forty lines on one picture become too small, and dates slip into the line above. So a page is put
straight and cut into parts between its lines, more parts for more lines."""
import io
from PIL import Image,ImageChops,ImageFilter
from ..scan import pictures

SIDE=2200                  # pixels of the longer side
LINES=15                   # for one part
MAX_PARTS=4
_WIDE=700                  # for finding out where the lines are


def _ink(image):
    """White where something is printed, whatever the light on the paper."""
    small=image.resize((_WIDE,max(1,round(image.height*_WIDE/image.width))),Image.Resampling.BOX);around=small.filter(ImageFilter.BoxBlur(12))
    return ImageChops.subtract(around,small).point(lambda v:255 if v>14 else 0)


def _profile(ink):
    """How much is printed in each row of pixels, without the margins: a table or a finger lies there."""
    middle=ink.crop((ink.width//12,0,ink.width*11//12,ink.height));return list(middle.resize((1,ink.height),Image.Resampling.BOX).tobytes())


def _angle(ink):
    """The turn that makes the lines level: then rows with and without print alternate most sharply."""
    def sharp(angle):p=_profile(ink.rotate(angle));return sum((a-b)**2 for a,b in zip(p,p[1:]))
    best=max((x/2 for x in range(-12,13)),key=sharp);return max((best+x/8 for x in range(-3,4)),key=sharp)


def _bands(profile):
    """[(first, last)] of the rows of pixels each printed line takes."""
    edge=max(4,sum(profile)/len(profile)*.35);found=[];start=None
    for y,v in enumerate([*profile,0]):
        if v>edge and start is None:start=y
        elif v<=edge and start is not None:
            if y-start>=3:found.append((start,y))
            start=None
    return found


def _cuts(bands,height):
    """Where to cut, in the middle of the space between two lines, so that each part has about as many of them."""
    parts=min(MAX_PARTS,-(-len(bands)//LINES));cuts=[]
    for n in range(1,parts):
        about=round(n*len(bands)/parts);near=range(max(1,about-2),min(len(bands),about+3));i=max(near,key=lambda i:(bands[i][0]-bands[i-1][1],-abs(i-about)));cuts.append((bands[i][0]+bands[i-1][1])/2/height)
    return cuts


def parts(data):
    """The page as one or more JPEG, from top to bottom."""
    with pictures.one_at_a_time:
        page=pictures.opened(data,SIDE,mode='L')
        try:
            ink=_ink(page);angle=_angle(ink)
            if angle:
                rotated=page.rotate(angle,resample=Image.Resampling.BICUBIC,expand=True,fillcolor=255)
                page.close();page=rotated;ink=_ink(page)
            edges=[0,*_cuts(_bands(_profile(ink)),ink.height),1];out=[]
            for a,b in zip(edges,edges[1:]):
                picture=io.BytesIO();crop=page.crop((0,round(a*page.height),page.width,round(b*page.height)))
                try:crop.save(picture,'JPEG',quality=90)
                finally:crop.close()
                out.append(picture.getvalue())
            return out
        finally:page.close()
