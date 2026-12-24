"""Checks the built track and drives the app in a fake game. Needs: pip install lupa numpy"""
import struct, math, sys
from pathlib import Path
import numpy as np
import lupa.luajit21 as lupa
R=Path(__file__).resolve().parent.parent; B=R/'build'
d=(B/'content/tracks/corner_lab/corner_lab.kn5').read_bytes(); o=0
def take(n):
    global o; v=d[o:o+n]; assert len(v)==n; o+=n; return v
def n(f='I'): 
    v=struct.unpack('<'+f,take(struct.calcsize('<'+f))); return v[0] if len(v)==1 else v
def t(): return take(n()).decode()
assert take(6)==b'sc6969' and n()==5
tex=[]
for _ in range(n()): assert n()==1; tex.append(t()); assert take(n())[:4]==b'\x89PNG'
for _ in range(n()):
    t();t();n('B?I')
    for _ in range(n()): t(); n('10f')
    for _ in range(n()): t(); n(); assert t() in tex
meshes={}; empt={}
def node():
    k,name,ch,_=n(),t(),n(),n('?')
    if k==1:
        m=np.array(n('16f')).reshape(4,4); empt[name]=m
        for _ in range(ch): node()
    else:
        n('???'); v=np.frombuffer(take(n()*44),'<f4').reshape(-1,11); i=np.frombuffer(take(n()*2),'<u2').reshape(-1,3)
        n('II2f'); n('4f'); n('?'); meshes[name]=(v,i)
node(); assert o==len(d)
for name,(v,i) in meshes.items():
    p=v[:,:3]; c=np.cross(p[i[:,1]]-p[i[:,0]],p[i[:,2]]-p[i[:,0]])
    assert (np.linalg.norm(c,axis=1)>1e-9).all(),name
    assert (np.einsum('ij,ij->i',c,v[i[:,0],3:6])>0).all(),('winding',name)
    if name[0]=='1': assert (c[:,1]>0).all(),name
def ground(x,z):
    best=(-9,None)
    for name,(v,i) in meshes.items():
        if name[0]!='1': continue
        p=v[:,:3]; a,b,c=p[i[:,0]],p[i[:,1]],p[i[:,2]]
        den=(b[:,2]-c[:,2])*(a[:,0]-c[:,0])+(c[:,0]-b[:,0])*(a[:,2]-c[:,2])
        u=((b[:,2]-c[:,2])*(x-c[:,0])+(c[:,0]-b[:,0])*(z-c[:,2]))/den
        w=((c[:,2]-a[:,2])*(x-c[:,0])+(a[:,0]-c[:,0])*(z-c[:,2]))/den
        h=(u>=-1e-4)&(w>=-1e-4)&(u+w<=1.0001)
        if h.any():
            y=(u*a[:,1]+w*b[:,1]+(1-u-w)*c[:,1])[h].max()
            if y>best[0]: best=(y,name)
    return best
L=lupa.LuaRuntime()
data=L.execute((B/'apps/lua/CornerLab/corners.lua').read_text())
print('kn5 ok:',len(meshes),'meshes', sum(len(i) for _,i in meshes.values()),'triangles')
for c in data.corners.values():
    P=[list(p.values()) for p in c.pts.values()]
    for s,x,z,h in P[::7]:
        for lat in (-4.5,0,4.5): 
            y,nm=ground(x+math.cos(h)*lat,z-math.sin(h)*lat); assert nm.startswith('1ROAD') and abs(y)<1e-3,(c.id,s,lat,nm)
        for lat in (-7,7): 
            y,nm=ground(x+math.cos(h)*lat,z-math.sin(h)*lat); assert nm.startswith('1GRASS') and y>-.2,(c.id,s,lat,nm,y)
print('road and grass under every corner ok')
m=empt['AC_PIT_0']; c=data.corners[1]; h=c.pts[1][4]
assert np.allclose(m[2,:3],[math.sin(h),0,math.cos(h)],atol=1e-4) and ground(*m[3,[0,2]])[1].startswith('1ROAD'); print('spawn ok')

L.execute(r'''
unpack=unpack or table.unpack
function vec3(x,y,z) return {x=x,y=y,z=z} end
function vec2(x,y) return {x=x,y=y} end
function rgbm() return {} end
T={clicked=nil,texts={},lag=0,queue={},calls={}}
CAR={position=vec3(0,0,0),look=vec3(0,0,1),speedKmh=0,gear=1,gearCount=6,fuel=20,gas=1,brake=0,steer=0,clutch=1,wheels={[0]={slipAngle=6,slipRatio=0},{slipAngle=6,slipRatio=0},{slipAngle=5,slipRatio=0},{slipAngle=5,slipRatio=0}}}
SIM={isPaused=false,isInMainMenu=false,isReplayActive=false}
local store={}
ac={getSim=function() return SIM end,getCar=function() return CAR end,getCarID=function() return 'ks_mazda_mx5_cup' end,
 getTrackID=function() return 'corner_lab' end,ControlButton=function() return {pressed=function() local r=T.restart T.restart=false return r end,control=function() end} end}
ac.storage=setmetatable({},{__index=function(_,k) return store[k] end,__newindex=function(_,k,v) assert(type(v)=='string') store[k]=v end,
 __call=function(_,t) return t end})
physics={setCarPosition=function(_,p,b) T.pending={T.lag,function() CAR.position=vec3(p.x,p.y,p.z) CAR.look=vec3(-b.x,-b.y,-b.z) CAR.gear=0 end} T.respawned=true end,
 setCarVelocity=function(_,v) T.v=math.sqrt(v.x^2+v.z^2) end,engageGear=function(_,g) T.gear=g CAR.gear=g end,
 setTyresTemperature=function(_,i,t,f) assert(t==80) end,setCarFuel=function(_,f) assert(f==20) end}
ui=setmetatable({Font={},button=function(l) return T.clicked and l:find('##'..T.clicked,1,true)~=nil or (T.clicked=='Stop' and l=='Stop') end,
 text=function(s) table.insert(T.texts,s) end,textColored=function(s,c) assert(c) table.insert(T.texts,s) end,textWrapped=function(s) table.insert(T.texts,s) end,
 slider=function(_,v) return v end},{__index=function() return function() end end})
script={}
''')
app=(B/'apps/lua/CornerLab/CornerLab.lua').read_text()
g=L.globals(); g.package.loaded['corners']=data; g.package.loaded['technique']=L.execute((B/'apps/lua/CornerLab/technique.lua').read_text())
L.execute(app)
T,CAR=g.T,g.CAR
def win(click=None):
    T.clicked=click; T.texts=L.table(); g.script.windowMain(); T.clicked=None; r=list(T.texts.values())
    g.script.windowSettings(); return r
def go(cid,speed,secs,dt=1/60,lat=0.0,spin=False,lag=0,jitter=0):
    """Car drives the centreline at constant speed after release; returns finish times seen."""
    rng=np.random.default_rng(0); T.lag=lag
    c=next(c for c in data.corners.values() if c.id==cid); P=np.array([list(p.values()) for p in c.pts.values()])
    win(cid); s=c.spawn; out=[]; tm=0; last=None; moving=False
    while tm<secs:
        h=dt*(1+jitter*rng.random()); tm+=h
        if T.pending:
            a=T.pending
            if a[1]<=0: a[2](); T.pending=None; s=c.spawn; CAR.speedKmh=0
            else: a[1]-=1
        elif T.v and T.v>0:
            s+=speed*h; x,z,hd=(np.interp(s,P[:,0],P[:,i]) for i in (1,2,3))
            CAR.position.x=float(x+math.cos(hd)*lat); CAR.position.z=float(z-math.sin(hd)*lat)
            hh=hd+(3 if spin and s>c.start+50 else 0); CAR.look.x=math.sin(hh); CAR.look.z=math.cos(hh); CAR.speedKmh=speed*3.6
        g.script.update(h)
        w=win()
        if w[0]!=last: last=w[0]; out.append(w)
    return out
for c in data.corners.values():
    exp=(c.finish-c.start)/22
    for kw in ({},{'dt':1/30,'jitter':1.5},{'lag':4}):
        r=go(c.id,22.0,60,**kw); w=win(); shown=float(w[0]); assert abs(shown-exp)<.02,(c.id,kw,shown,exp,w)
    print(f'{c.name:13} loops, times exact ({shown:.2f}s)', w[2])
w=go('hairpin',22,25,lat=6.5)[-1]; w=win(); assert 'Off the road' in w,w
w=go('hairpin',22,25,lat=5.7); assert 'Off the road' not in win()
go('medium',22,25,spin=True); assert 'Spun' in win()
go('medium',1.5,45); assert 'Stopped' in win(); print('off-road, spin, stopped ok')

def pedal(m):  # human who lifts, then presses, when asked
    CAR.gas=0 if 'Lift off the gas' in m else 1
_win=win
def win(click=None):
    r=_win(click); pedal(r); return r
def slip(f,r):
    for i,v in enumerate((f,f,r,r)): CAR.wheels[i].slipAngle=v
def verdict(cid='medium',secs=20,**kw): go(cid,22,secs,**kw); return win()
def has(w,x): assert any(x in q for q in w),(x,w)
has(verdict(),'Clean'); slip(12,5); has(verdict(),'front tires sliding'); slip(5,13); has(verdict(),'rear tires sliding')
slip(14,14); has(verdict(),'whole car'); slip(2,2); has(verdict(),'grip to spare'); slip(6,5)
CAR.brake=1; CAR.wheels[0].slipRatio=-.6; has(verdict(),'brakes locked'); CAR.brake=0; CAR.wheels[0].slipRatio=0
slip(12,5); w=verdict(lat=6.5); has(w,'Off the road'); slip(6,5); print('verdicts ok')
# hands and throttle, straight into the judge
t=g.package.loaded['technique']
def hands(steers,gas,bends,clutch=1):
    q=t.new()
    for a,b in zip(steers,gas): CAR.steer,CAR.gas,CAR.clutch=float(a),float(b),clutch; t.sample(q,CAR,'corner',1/60)
    CAR.steer,CAR.gas,CAR.clutch=0,1,1; return t.judge(q,bends)[1]
x=np.linspace(0,1,240); on=np.clip(x*2-.8,0,1); smooth=90*np.sin(np.pi*x)
assert hands(smooth,on,1)=='Clean' and hands(90*np.sin(2*np.pi*x),on,2)=='Clean'
assert 'corrections' in hands(smooth+25*np.sin(2*np.pi*8*x),on,1)
lift=on.copy(); lift[180:210]=.2; assert 'lift' in hands(smooth,lift,1) and hands(smooth,lift,1,0)=='Clean'; print('hands and throttle ok')
# launch gate: nothing moves until lifted, straight, and on the gas
win=_win; win('hairpin'); CAR.gas=1; CAR.steer=0; T.pending=None
def step(k=60):
    T.v=0
    for _ in range(k):
        T.pending=None; g.script.update(1/60)
        if T.v>0: return True
    return False
CAR.gas=0; assert not step(); has(win(),'Press the gas'); CAR.gas=1; CAR.steer=90; assert not step(); has(win(),'Straighten')
CAR.steer=5; assert step(); T.restart=True; assert not step(); has(win(),'Lift off'); CAR.gas=0; step(2); CAR.gas=1; assert step()
print('launch gate ok')
win('Stop'); T.respawned=False; g.script.update(.016); assert not T.respawned; print('stop ok')
# best times: only clean runs count, and they are filed under the settings the run launched with
cfg={'speed':0}
g.ui.slider=lambda label,v,*_: cfg['speed'] if label=='##speed' else v
def best(speed): v=g.ac.storage['best_chicane_ks_mazda_mx5_cup_%d_0'%speed]; return float(v) if v else None
def once(slips,speed): slip(*slips); CAR.gas,CAR.steer=1,0; go('chicane',speed,420/speed); win('Stop')
for v in (0,20): g.ac.storage['best_chicane_ks_mazda_mx5_cup_%d_0'%v]=''
once((14,14),30); assert best(0) is None,'messy run set a best'
once((6,5),22); clean=best(0); assert clean
once((14,14),30); assert best(0)==clean,'messy run beat a clean best'
# move the slider while the car is waiting, then launch
slip(6,5); CAR.gas=0; T.v=0; win('chicane'); T.pending=None; g.script.update(1/60); cfg['speed']=20; win(); CAR.gas=1
c=next(c for c in data.corners.values() if c.id=='chicane'); P=np.array([list(p.values()) for p in c.pts.values()]); s=c.spawn
for _ in range(1200):
    T.pending=None
    if T.v>0:
        s+=.5; x,z,hd=(float(np.interp(s,P[:,0],P[:,i])) for i in (1,2,3))
        CAR.position.x,CAR.position.z,CAR.look.x,CAR.look.z,CAR.speedKmh=x,z,math.sin(hd),math.cos(hd),108
    g.script.update(1/60)
    if best(20) or best(0)!=clean: break
assert best(20) and best(0)==clean,('slider',best(0),best(20),clean); win('Stop'); print('best times ok')
