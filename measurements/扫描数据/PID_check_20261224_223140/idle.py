import csv,time,struct,sys,serial,statistics as st,datetime as dt
from pathlib import Path
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parents[1]/'STM_Soft/PandaSTM-Windows'))
from protocol import Sample, Decoder, frame,FS
rx=Decoder()
def read():
    return rx.feed(port.read(max(1,port.in_waiting)))
def cmd(op,seq,p=b''):
    if op not in (1,5):raise ValueError()
    port.write(frame(op,seq,p));t=time.monotonic()
    while time.monotonic()-t<1:
        for e,i,d in read():
            if i==seq and e==(129 if op==1 else 128):
                if op==1:return struct.unpack('<BBBI',d)
                if d!=bytes([op,0]):raise RuntimeError(d)
                return
    raise TimeoutError()
def baseline():
    v=cmd(1,47);print(v,flush=True)
    if v[:3]!=(1,6,2):raise RuntimeError()
    a=[]
    try:
        cmd(5,48,struct.pack('<BH',2,100));t=time.monotonic()
        while time.monotonic()-t<12:
            for e,i,d in read():
                if e!=130:continue
                s=Sample.parse(d)
                if not a:print(s,flush=True)
                a.append(s)
                if not s.valid or s.state!=0 or s.dac!=a[0].dac or s.pos!=a[0].pos or s.group!=a[0].group:raise RuntimeError(s)
    finally:
        cmd(5,49,struct.pack('<BH',0,100))
    print('final',a[-1],'n',len(a),'crc',rx.crc,'max gap ms',max(b.ms-c.ms for c,b in zip(a,a[1:])))
    f=here/dt.datetime.now().strftime('idle_%H%M%S.csv')
    with f.open('x',newline='') as out:
        w=csv.writer(out); w.writerow('ms x y z sample pos flags state raw measured raw_pA current_pA'.split())
        for s in a:w.writerow([s.ms,*s.dac,s.pos,s.flags,s.state,s.raw,s.measured,(32768-s.raw)*FS[s.group]*10000/32768,-s.v*10000])
    for field in ['raw','measured']:
        y=[(32768-getattr(s,field))*FS[s.group]*10000/32768 for s in a[10:]]
        print(field,st.mean(y),st.median(y),st.stdev(y),min(y),max(y))
if __name__=='__main__':
    with serial.Serial('COM4',115200,timeout=0.008,write_timeout=0.3) as port: baseline()
