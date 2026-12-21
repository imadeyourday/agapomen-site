"""Put light in the Agapomen doorway: change only the door and its anti-aliased rim; every other pixel stays."""
import sys
from PIL import Image
from collections import deque
src,dst=sys.argv[1],sys.argv[2]
im=Image.open(src).convert('RGB'); W,H=im.size; px=im.load()
cream=px[20,20]; terra=(192,89,46)
d=lambda a,b: sum((x-y)**2 for x,y in zip(a,b))**0.5
base=max(y for y in range(H) if d(px[400,y],terra)<40)
row=base-20; xs=[x for x in range(300,950) if d(px[x,row],cream)<12]; cx=(min(xs)+max(xs))//2
door=set(); q=deque([(cx,row)])
while q:
    x,y=q.popleft()
    if (x,y) in door or y>base or d(px[x,y],cream)>=12: continue
    door.add((x,y)); q.extend([(x+1,y),(x-1,y),(x,y+1),(x,y-1)])
top=min(y for _,y in door)
g1,g2=(0xfb,0xe3,0xa0),(0xf2,0xb8,0x4a)
gold=lambda y: tuple(a+(b-a)*max(0,min(1,(y-top)/(base-top))) for a,b in zip(g1,g2))
out=im.copy(); o=out.load()
for (x,y) in door: o[x,y]=tuple(round(v) for v in gold(y))
rim=set()
for (x,y) in door:
    for dx in range(-2,3):
        for dy in range(-2,1):
            p=(x+dx,y+dy)
            if p not in door and p[1]<=base: rim.add(p)
for (x,y) in rim:
    c=px[x,y]
    # the pure colour beside this pixel: the neighbour farthest from cream
    edge=max((px[x+i,y+j] for i in range(-3,4) for j in range(-3,4) if 0<=x+i<W and 0<=y+j<H and (x+i,y+j) not in door), key=lambda e:d(e,cream))
    v=[a-b for a,b in zip(cream,edge)]; vv=sum(t*t for t in v)
    if vv<100: continue
    w=max(0,min(1,sum((a-b)*t for a,b,t in zip(c,edge,v))/vv))   # cream fraction of this pixel
    if w<0.01: continue
    g=gold(y); o[x,y]=tuple(round(ci+(gi-cr)*w) for ci,gi,cr in zip(c,g,cream))
out.save(dst)
changed=sum(1 for y in range(H) for x in range(W) if o[x,y]!=px[x,y] and (x,y) not in door and (x,y) not in rim)
print(f'{dst}: door {len(door)} px, rim {len(rim)} px, changed elsewhere {changed}')
