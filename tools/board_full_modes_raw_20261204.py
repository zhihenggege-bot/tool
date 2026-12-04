"""Lean single-owner SWD acquisition; only raw sensor buffers are stimulated."""
import json
import math
import struct
import threading
import time
import traceback
import types
import ctypes
from ctypes import wintypes
from pathlib import Path
import deploy_production_v1064_v1246_20261118 as d

def s16(v):return v-65536 if v>=32768 else v

class Capture:
    def __init__(self,b,name):
        self.b=b;self.name=name;self.t=b.boards[name];self.sy=b.f316.symbols
        self.lock=threading.RLock();self.stop=threading.Event();self.release=False;self.error=None
        self.rows=[];self.last=None;self.maxgap=0;self.previous_feed=None;self.feed_count=0
        self.original=list(struct.unpack('<8H',self.mem('NTC_AD')))
        self.values=list(self.original);self.requested={}
        self.cal=[self.p(493-i) for i in range(8)]
        self.table=struct.unpack('<201f',self.mem('NTCtable',804))
        self.gpio_config={k:self.t.read32(a) for k,a in
            [('PB_CRL',0x40010c00),('PC_CRL',0x40011000),('PD_CRL',0x40011400),('PD_CRH',0x40011404)]}
        for key,pin in [('PC_CRL',7),('PC_CRL',6),('PD_CRH',7),('PD_CRH',6),
                        ('PB_CRL',4),('PD_CRL',4),('PD_CRL',1),('PD_CRL',0)]:
            assert self.gpio_config[key]>>(4*pin)&3,('EEV pin not configured as output',key,pin)
        self.path=b.path.with_name(b.path.stem+'_'+name+'_'+str(time.time_ns())+'_raw.jsonl')
        self.coil_path=self.path.with_suffix('.bin')
        self.stream=self.path.open('x',encoding='utf8',buffering=1)
        self.coil=self.coil_path.open('xb',buffering=65536)
        assert self.sy['ADbuffer'][0]+16==self.sy['NTC_Val_Filter'][0]
        assert self.sy['NTC_Val_Filter'][0]+320==self.sy['NTC_AD'][0]
        self.t.session.probe.set_clock(1000000)
        self.thread=threading.Thread(target=self.worker,daemon=True);self.thread.start()

    def mem(self,name,n=None):
        a,w=self.sy[name];return self.b.mem(self.t,a,w if n is None else n)
    def p(self,a,n=1):
        v=list(struct.unpack('<'+'h'*n,self.b.mem(self.t,self.sy['Parameter'][0]+2*a,2*n)))
        return v[0] if n==1 else v
    def temp(self,ch,value):
        with self.lock:
            if value=='invalid_raw0':raw=0
            else:
                value0=(value-self.cal[ch])/10;j=math.floor(value0)+50
                assert 0<=j<200
                resistance=self.table[j]+(value0-(j-50))*(self.table[j+1]-self.table[j])
                raw=round(2.048*resistance/(5.1+resistance)/.0000625)
            self.values[ch]=raw;self.requested[ch]=value

    def feed(self):
        if self.release:return
        now=time.monotonic()
        if self.previous_feed is not None:self.maxgap=max(self.maxgap,now-self.previous_feed)
        self.previous_feed=now
        payload=struct.pack('<176H',*(self.values+[v for v in self.values for _ in range(20)]+self.values))
        self.t.write_memory_block32(self.sy['ADbuffer'][0],list(struct.unpack('<88I',payload)))
        self.t.flush();self.feed_count+=1

    def read(self,fn):
        self.feed();result=fn();self.feed();return result

    def sample(self):
        row=dict(at=d.now(),t=time.monotonic(),phase=self.b.phase,requested=dict(self.requested),
                 raw_written=list(self.values),name=self.name,gpio_config=self.gpio_config)
        row['parameters']={}
        for a,n in ((600,28),(805,6),(1400,7),(1431,18),(1497,5)):
            values=self.read(lambda a=a,n=n:self.p(a,n))
            row['parameters'].update({str(a+i):v for i,v in enumerate(values)})
        row['ntc']=list(struct.unpack('<8h',self.read(lambda:self.mem('NTC'))))
        row['raw_observed']=list(struct.unpack('<8H',self.read(lambda:self.mem('NTC_AD'))))
        row['sensor_status']=list(self.read(lambda:self.mem('SensorStatus')))
        row['unit_latch']=self.read(lambda:self.mem('OutdoorAllCompFaultLatched',1))[0]
        row['unit_fault_initial']=self.read(lambda:self.mem('UnitLevelFault',1))[0]
        row['unit_fault']=row['unit_fault_initial']
        if row['unit_latch'] and not row['unit_fault']:
            row['unit_fault_rereads']=[]
            for _ in range(4):
                v=self.read(lambda:self.mem('UnitLevelFault',1))[0];row['unit_fault_rereads'].append(v)
                if v:row['unit_fault']=v;break
        row['gpio']=self.read(lambda:__import__('board_fan_clock_v1261_20261202').gpio(self.t))
        row['other_gpio']={}
        for name,t in self.b.boards.items():
            if name in ('330',self.name):continue
            row['other_gpio'][name]=self.read(lambda t=t:__import__('board_fan_clock_v1261_20261202').gpio(t))
        ti=self.b.boards['330'];pi=self.b.sy['330']['Parameter']
        row['indoor']={}
        for a,n in ((398,1),(709,2),(861,1),(1299,2),(2598,4)):
            values=self.read(lambda a=a,n=n:self.b.words(ti,pi+2*a,n))
            row['indoor'].update({str(a+i):v for i,v in enumerate(values)})
        row['indoor_output']=list(self.read(lambda:self.b.mem(ti,self.b.sy['330']['output'],24)))
        row['max_feed_gap_s']=self.maxgap;self.maxgap=0
        row['feed_count']=self.feed_count;row['finished_t']=time.monotonic()
        return row

    def worker(self):
        try:
            kernel=ctypes.windll.kernel32
            kernel.GetCurrentThread.restype=wintypes.HANDLE
            kernel.SetThreadPriority.argtypes=[wintypes.HANDLE,ctypes.c_int]
            assert kernel.SetThreadPriority(kernel.GetCurrentThread(),2)
            sample_at=0
            while not self.stop.is_set():
                with self.lock:
                    self.feed()
                    now=time.monotonic()
                    pb=self.t.read32(0x40010c0c);pc=self.t.read32(0x4001100c);pd=self.t.read32(0x4001140c)
                    self.coil.write(struct.pack('<dIII',now,pb,pc,pd))
                    self.feed()
                    if now>=sample_at:
                        row=self.sample();self.rows.append(row);self.last=row
                        self.stream.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
                        sample_at=time.monotonic()+.25
                self.stop.wait(.003)
        except BaseException:self.error=traceback.format_exc()

    def close(self):
        self.stop.set();self.thread.join(15)
        assert not self.thread.is_alive()
        self.stream.close();self.coil.close();self.t.session.probe.set_clock(200000)

def hold(b,label,seconds,check=None):
    b.phase=label;b.q['phase']=label;b.save();start=time.monotonic();end=start+seconds
    while True:
        assert not b.active.error,b.active.error
        row=b.active.last
        if row:
            assert time.monotonic()-row['finished_t']<3,('stale acquisition',label)
            if row['t']>=end:break
        time.sleep(.05)
    rows=[r for r in b.active.rows if start<=r['t']<=row['t']]
    tail=[r for r in rows if r['t']>=end-min(2,seconds/2)]
    assert rows and tail
    checks=check(rows,tail) if check else {}
    checks.update(production=all(r['indoor']['1299']==r['indoor']['1300']==0 for r in rows),
                  refresh_gap_under50ms=max(r['max_feed_gap_s'] for r in rows)<.05)
    q=dict(label=label,seconds=seconds,first=rows[0],last=rows[-1],count=len(rows),checks=checks,
           passed=all(checks.values()),trace=b.active.path.name,coil_trace=b.active.coil_path.name)
    b.q['raw_cases'].append(q);b.save()
    print('RAW STAGE',label,'PASS' if q['passed'] else 'FAIL',checks,flush=True)
    assert q['passed'],('raw stage failed',label,checks)
    return rows

def release(b):
    if b.active:
        b.active.release=True
        try:
            hold(b,'release raw stimulus to physical acquisition',5)
        finally:b.active.close();b.active=None;b.save()

def healthy(z):
    return z['indoor']['p']['861']==0 and all(not any(v['p'][str(a)] for a in range(600,628))
        and not v['unit_latch'] and not(v['p']['1501']&16) for v in z['outdoor'].values())

def prepare(b,label):
    b.allow_fault=False
    return b.wait(label+' all four compressors and fourways reloaded',lambda z:healthy(z) and all(
        v['gpio'][:2]==v['gpio'][4:6]==[1,1] for v in z['outdoor'].values()),650)

def probe_case(b,name):
    prepare(b,name+' dual probe lockout')
    b.allow_fault=True;b.active=Capture(b,name)
    label=name+' dual exhaust probe lockout '
    def check(alarms,locked,single=False):
        def fn(rows,tail):
            result=dict(probe_alarms=all([r['parameters']['615'],r['parameters']['616']]==alarms for r in tail),
                lockout=all(r['unit_latch']==r['unit_fault']==int(locked) and bool(r['parameters']['1501']&16)==locked for r in tail),
                other_outdoor_held=all(all(g[:2]+g[4:6]) for r in rows for g in r['other_gpio'].values()))
            if locked:result['all_six_DO_off']=all(not any(r['gpio'][:6]) for r in tail)
            if single:
                result['comp1_fourway1_kept']=all(r['gpio'][0]==r['gpio'][4]==1 for r in rows)
                result['comp2_fourway2_off']=all(r['gpio'][1]==r['gpio'][5]==0 for r in tail)
            return result
        return fn
    try:
        hold(b,label+'healthy input baseline',3,check([0,0],False))
        b.active.temp(4,'invalid_raw0');hold(b,label+'single2 fault partner1 running',12,check([0,1],False,True))
        b.active.temp(3,'invalid_raw0');hold(b,label+'both faulty unit locked',12,check([1,1],True))
        b.reset();hold(b,label+'both faulty reset rejected',15,check([1,1],True))
        with b.active.lock:b.active.values[3]=b.active.original[3]
        hold(b,label+'one repaired unit held',8,check([0,1],True))
        b.reset();hold(b,label+'partial repair reset rejected',15,check([0,1],True))
        with b.active.lock:b.active.values[4]=b.active.original[4]
        hold(b,label+'both repaired individual alarms clear',8,check([0,0],True))
        rows=hold(b,label+'125s repaired WITHOUT reset no restart',125,check([0,0],True))
        assert all(r['indoor']['861']==1 and r['indoor_output'][5]==1 and
            r['indoor'][str(2597+int(name[-1]))]&16 for r in rows)
        assert all(r['parameters'][str(a)]==0 for r in rows for a in (805,806,809,810)),('locked EEV not closed',name)
        public={'at':d.now(),'status':b.c.read_holding_registers(1,2598,4),'alarm':b.rd(861)}
        b.q.setdefault('probe_hmi_reads',[]).append(public);b.save()
        assert public['alarm']==1 and public['status'][int(name[-1])-1]&16
        b.reset();hold(b,label+'fresh valid reset clears latch',15,check([0,0],False))
    finally:release(b)
    b.wait(label+'physical inputs healthy',healthy,45,healthy=False)
    prepare(b,label+'production restart gates')
    b.q.setdefault('probe_completed',[]).append(name);b.save()

def install_gateway(b):
    original=b.write
    def write(self,a,v):
        if not 2680<=a<2778:return original(a,v)
        unit=(a-2680)//49;offset=(a-2680)%49
        assert offset in (32,44),('only LP engineering offset stimulus',a)
        old=self.rd(a);v&=65535
        if old==v:return
        end=time.monotonic()+15
        while self.boards['330'].read8(self.sy['330']['PSC316WriteJob']):
            assert time.monotonic()<end;time.sleep(.05)
        self.changed.setdefault(a,old)
        row=dict(at=d.now(),address=a,before=old,value=v,target=302+offset)
        self.q['writes'].append(row);self.save();self.c.write_single_register(1,a,v)
        t=self.boards['外机'+str(unit+1)];end=time.monotonic()+15
        while True:
            actual=t.read16(self.sy['316']['Parameter']+2*(302+offset))
            active=self.boards['330'].read8(self.sy['330']['PSC316WriteJob'])
            if actual==v and not active:break
            assert time.monotonic()<end,('gateway not applied',a,v,actual);time.sleep(.1)
        row['target_verified']=True;self.save()
    b.write=types.MethodType(write,b)

def gpio_case(b,name):
    prepare(b,name+' EEV actual GPIO')
    u=int(name[-1]);offsets=[2680+(u-1)*49+32,2680+(u-1)*49+44]
    old={a:b.rd(a) for a in offsets}
    # Lower both valid pressure inputs through their NORMAL calibration gateway.
    # Negative100kPa puts evaporation below10C so the existing high-evap clamp
    # does not prohibit positive PID adjustment. No pressure/fault/output forcing.
    for a in offsets:b.write(a,-100)
    z=b.wait(name+' valid evaporation below10C',lambda z:all(0<=z['outdoor'][str(u)]['p'][str(a)]<100
        for a in (1447,1448)),30)
    evap=[z['outdoor'][str(u)]['p'][str(a)] for a in (1447,1448)]
    b.active=Capture(b,name)
    def stable(rows,tail):
        return dict(four_compressors_fourways_on=all(all(r['gpio'][:2]+r['gpio'][4:6]) and
            all(all(g[:2]+g[4:6]) for g in r['other_gpio'].values()) for r in rows),
            no_faults=all(not any(r['parameters'][str(a)] for a in range(600,628)) for r in rows))
    try:
        hold(b,name+' EEV GPIO physical baseline',4,stable)
        for c in (0,1):b.active.temp(5+c,evap[c]+120)
        opens=hold(b,name+' EEV GPIO highSH opening',40,stable)
        for c in (0,1):b.active.temp(5+c,evap[c]+20)
        closes=hold(b,name+' EEV GPIO lowSH closing',40,stable)
        for c in (0,1):
            assert max(r['parameters'][str(805+c)] for r in opens)>opens[0]['parameters'][str(805+c)],('no PID opening',name,c)
            assert closes[-1]['parameters'][str(805+c)]<max(r['parameters'][str(805+c)] for r in closes),('no PID closing',name,c)
        b.q.setdefault('eev_completed',[]).append(dict(name=name,trace=b.active.path.name,
            coil_trace=b.active.coil_path.name,evap=evap));b.save()
    finally:
        release(b)
        for a,v in old.items():b.write(a,v)
    b.wait(name+' EEV physical sensors recovered',healthy,40)

def run_supplement(b):
    kernel=ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype=wintypes.HANDLE
    kernel.SetPriorityClass.argtypes=[wintypes.HANDLE,wintypes.DWORD]
    assert kernel.SetPriorityClass(kernel.GetCurrentProcess(),0x8000)
    # IndoorY03 is the SUPPLY FAN, so ventilation must retain it. Check the
    # actual heater/humidifier outputs and corresponding AOs instead.
    original_hold=b.hold
    def checked_hold(label,seconds,check=None):
        if label.startswith('ventilation120s'):
            def check(z):
                b.no_load(z)
                assert all(not any(v['gpio'][:6]) for v in z['outdoor'].values())
                assert all(z['indoor']['output'][i]==0 for i in (0,1,2,11,13,14,15))
                assert z['indoor']['output'][3]==1
                assert all(z['indoor']['AO'][i]==0 for i in (0,1,2,9))
        return original_hold(label,seconds,check)
    b.hold=checked_hold
    install_gateway(b)
    for name in ('外机1','外机2'):
        for fn in (gpio_case,probe_case):
            try:fn(b,name)
            except Exception:
                failure={'at':d.now(),'case':fn.__name__,'name':name,'error':traceback.format_exc()}
                b.q['raw_failures'].append(failure);b.save();print('SUPPLEMENT FAILED',failure,flush=True)
                if b.active:release(b)
                b.allow_fault=True;b.reset()
                b.wait('restore after supplemental acquisition failure',healthy,50,healthy=False)
                prepare(b,'resume after preserved failure')
    b.allow_fault=False
