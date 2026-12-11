import random, sys, io
import numpy as np, pymupdf
from PIL import Image, ImageDraw, ImageFont
random.seed(1)
W,H = 1650, 2400  # ~200dpi digest page
font = ImageFont.load_default(size=22)
words = "the ship drifted past the red moon while captain vance stared at the dials".split()
def textblock(d, x0, y0, x1, y1):
    y=y0
    while y < y1-26:
        x=x0
        while True:
            w=random.choice(words); tw=d.textlength(w+" ",font=font)
            if x+tw> x1: break
            d.text((x,y),w,fill=(30,25,20),font=font); x+=tw
        y+=30
def textblock_wrap(d, x0, y0, x1, y1, indent_until=0, indent_x=0):
    y=y0
    while y < y1-26:
        x = indent_x if y < indent_until else x0
        while True:
            w=random.choice(words); tw=d.textlength(w+" ",font=font)
            if x+tw> x1: break
            d.text((x,y),w,fill=(30,25,20),font=font); x+=tw
        y+=30
def divider(d, cx, cy):
    d.line([cx-180, cy, cx+180, cy], fill=(20,20,20), width=5)
    d.ellipse([cx-28, cy-28, cx+28, cy+28], outline=(20,20,20), width=6)
    for sx in (-1, 1):
        d.arc([cx+sx*120-40, cy-30, cx+sx*120+40, cy+30], 0, 360, fill=(20,20,20), width=4)
def page(kind):
    if kind=="ornate":
        im = Image.new("RGB",(W,H),(236,226,200)); d=ImageDraw.Draw(im)
        big = ImageFont.load_default(size=70); cap = ImageFont.load_default(size=130)
        d.text((110,110),"THE RED MOON",fill=(20,20,20),font=big)          # headline: should be ignored
        d.text((100,250),"T",fill=(20,20,20),font=cap)                     # drop cap col 1
        textblock_wrap(d,100,250,780,1200, indent_until=250+4*30, indent_x=200)
        textblock(d,100,1290,780,2300)
        textblock(d,870,120,1550,1000)
        divider(d, 1210, 1060)                                              # divider col 2
        d.text((870,1120),"W",fill=(20,20,20),font=cap)                    # drop cap col 2
        textblock_wrap(d,870,1120,1550,1700, indent_until=1120+4*30, indent_x=1010)
        d.rectangle([1000,1780,1420,2000], outline=(20,20,20), width=5)    # small spot art
        d.polygon([(1030,1980),(1210,1800),(1390,1980)], outline=(20,20,20), width=5)
        d.ellipse([1300,1810,1360,1870], fill=(20,20,20))
        textblock(d,870,2040,1550,2300)
        return im
    if kind=="divider":
        im = Image.new("RGB",(W,H),(236,226,200)); d=ImageDraw.Draw(im)
        textblock(d,100,120,780,2300); textblock(d,870,120,1550,1000); divider(d,1210,1060); textblock(d,870,1120,1550,2300)
        return im
    im = Image.new("RGB",(W,H),(236,226,200)); d=ImageDraw.Draw(im)
    if kind=="cover":
        d.rectangle([0,0,W,H],fill=(40,60,120)); d.ellipse([300,500,1300,1500],fill=(200,80,40))
        return im
    textblock(d,100,120,780,2300); textblock(d,870,120,1550,2300)
    if kind=="lineart":
        d.rectangle([860,300,1560,1100],fill=(236,226,200))
        for i in range(60):
            d.line([random.randint(880,1540),random.randint(320,1080),random.randint(880,1540),random.randint(320,1080)],fill=(20,20,20),width=3)
        d.ellipse([1000,450,1400,850],outline=(10,10,10),width=8)
    if kind=="halftone":
        d.rectangle([90,1300,1560,2000],fill=(236,226,200))
        for y in range(1300,2000,8):
            for x in range(90,1560,8):
                r = 3.5*(0.5+0.5*np.sin(x/90)*np.cos(y/70))
                if r>0.6: d.ellipse([x-r,y-r,x+r,y+r],fill=(20,20,20))
    return im
doc = pymupdf.open()
for k in ["cover","lineart","text","halftone","ornate","divider"]:
    im = page(k); buf=io.BytesIO(); im.save(buf,"JPEG",quality=85)
    p = doc.new_page(width=W*72/200, height=H*72/200); p.insert_image(p.rect, stream=buf.getvalue())
doc.save(sys.argv[1])
