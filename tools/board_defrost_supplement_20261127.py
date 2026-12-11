"""Current PRODUCTION defrost tests. Only HMI settings/commands and raw NTC inputs.

No writes to output/state/counters/faults/PID internals, no reset or flash.
Legacy manual-defrost command words are not Modbus writable; simulate only those
HMI input words, leaving DispAction, arbitration, transport and protections live.
"""
import json
import argparse
import math
import multiprocessing as mp
import queue
import struct
import time
import traceback
from pathlib import Path

import deploy_production_v1064_v1246_20261118 as d
from build_normal_poll_v1082_20261126 import OUT, inventory
from diagnose_manual_do_20261126 import BOARDS, read_params
from test_defrost_lifecycle_arm import Firmware

ROOT=Path(__file__).resolve().parents[1]
DAY=ROOT/'测试证据/化霜参数补测_V1082_V1258_20261127'
TIMED_ONLY=False


def worker(board, sy, controls, stop, messages, dest):
    ss=None
    try:
        ss=d.ConnectHelper.session_with_chosen_probe(unique_id=board[1],target_override=board[2],
            options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000})
        ss.open();t=ss.target;p=sy['Parameter'][0]
        station=t.read16(p+394)
        table=struct.unpack('<201f',bytes(t.read_memory_block8(sy['NTCtable'][0],804)))
        cal=[struct.unpack('<h',bytes(t.read_memory_block8(p+2*(493-i),2)))[0] for i in range(8)]
        messages.put(('ready',dict(station=station,table=table,cal=cal)))
        previous=time.monotonic();gap=0;next_read=0;began=previous
        with Path(dest).open('x',encoding='utf8',buffering=1) as stream:
            while not stop.is_set():
                assert time.monotonic()-began<13500,'input fixture absolute duration limit'
                with controls.get_lock():active={i:v for i,v in enumerate(controls[:]) if v>=0}
                for ch,v in active.items():
                    t.write16(sy['ADbuffer'][0]+ch*2,v)
                    t.write_memory_block8(sy['NTC_Val_Filter'][0]+40*ch,list(struct.pack('<20H',*([v]*20))))
                    t.write16(sy['NTC_AD'][0]+ch*2,v)
                t.flush();now=time.monotonic();gap=max(gap,now-previous);previous=now
                if now>=next_read:
                    pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                    z=dict(at=d.now(),t=now,station=station,input_gap_s=gap,
                        tick=int.from_bytes(bytes(t.read_memory_block8(sy['Systick_1ms'][0],8)),'little'),
                        gpio=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],
                        output=list(t.read_memory_block8(sy['output'][0],8)),
                        AO=list(struct.unpack('<2H',bytes(t.read_memory_block8(sy['DA'][0],4)))),
                        settings=read_params(t,{k:v[0] for k,v in sy.items()},165,42),
                        published=read_params(t,{k:v[0] for k,v in sy.items()},1420,82),
                        requests=read_params(t,{k:v[0] for k,v in sy.items()},1400,14),
                        faults=read_params(t,{k:v[0] for k,v in sy.items()},600,28),
                        EEV=read_params(t,{k:v[0] for k,v in sy.items()},805,8),symbols={})
                    for name in ('PSC316DefrostState','PSC316DefrostStateTime','PSC316DefrostRecoveryTick',
                        'PSC316DefrostRecoveryTiming','PSC316DefrostRunTime','PSC316DefrostFirstStartAt',
                        'PSC316DefrostTimedMode','PSC316DefrostEligible','PSC316DefrostEnded','PSC316DefrostStarted',
                        'CompRunTime','CompStopTime','DefGapCount','NormalEnvLowCount','FinLowCount',
                        'TimerDefrostMode','EnableCheckLow','AmbientLockout','AmbientWaitActive','SensorStatus'):
                        if name not in sy:continue
                        a,n=sy[name];raw=bytes(t.read_memory_block8(a,n))
                        if name=='PSC316DefrostRecoveryTick':v=int.from_bytes(raw,'little')
                        elif n%4==0 and name not in ('SensorStatus',):v=list(struct.unpack('<'+'I'*(n//4),raw))
                        else:v=list(raw)
                        z['symbols'][name]=v
                    stream.write(json.dumps(z,separators=(',',':'))+'\n');messages.put(('sample',z))
                    next_read=now+.12;gap=0
                stop.wait(.003)
    except BaseException:messages.put(('error',traceback.format_exc()))
    finally:
        if ss:ss.close()


class Bench:
    def __init__(self):
        DAY.mkdir(exist_ok=True);self.path=DAY/'补测结果.json'
        assert not self.path.exists(),'preserve previous run; never overwrite evidence'
        self.log=dict(started=d.now(),profile='PRODUCTION',passed=False,writes=[],input_events=[],
            marks=[],checks=[],cases=[],scope='330V10.82/316V12.58, real stations1/4, raw NTC simulation; GPIO latches and software AO/EEV, not physical terminal measurements',
            no_counter_or_output_writes=True,unresolved_spec_boundaries=['exactly0C positive/negative selection','4..6C timed duration inheritance'])
        self.changed={};self.workers={};self.last={};self.notice=0;self.c=None;self.ss=None
        self.stream=(DAY/'330同步采样.jsonl').open('x',encoding='utf8',buffering=1)

    def save(self):
        p=self.path.with_suffix('.tmp');p.write_text(json.dumps(self.log,ensure_ascii=False,indent=2),'utf8')
        for attempt in range(60):
            try:p.replace(self.path);return
            except PermissionError:
                if attempt==59:raise
                time.sleep(.025)

    def setup(self):
        self.c=d.client();self.log['source_before']=inventory()
        self.log['parameters_before']={str(a+i):v for a,n in ((0,125),(125,125),(250,125),(375,125),(1319,81),(1830,125),(1955,67))
            for i,v in enumerate(self.c.read_holding_registers(1,a,n))}
        assert self.rd(398)==0 and self.rd(709)==0 and self.rd(1300)==0 and self.rd(388)==4
        self.ss=d.ConnectHelper.session_with_chosen_probe(unique_id=BOARDS[0][1],target_override=BOARDS[0][2],
            options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000});self.ss.open()
        image=OUT/'PRODUCTION/PSC330_V10.82_PRODUCTION.hex'
        self.log['330_flash_verified']=d.verify(self.ss.target,image);fw=Firmware(image.with_suffix('.axf'))
        self.sy={n:v[0] for n,v in fw.symbols.items()};self.fw=fw
        self.log['legacy_manual_inputs_before']={str(a):read_params(self.ss.target,self.sy,a,1)[0] for a in (540,570,572,573)}
        assert self.log['legacy_manual_inputs_before']['572']==self.log['legacy_manual_inputs_before']['573']==0
        ctx=mp.get_context('spawn')
        for board in BOARDS[1:]:
            image=OUT/'PRODUCTION/PSC316_V12.58_PRODUCTION.hex';fw=Firmware(image.with_suffix('.axf'))
            with d.ConnectHelper.session_with_chosen_probe(unique_id=board[1],target_override=board[2],
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}) as ss:
                d.verify(ss.target,image)
            values=ctx.Array('i',[-1]*8);stop=ctx.Event();messages=ctx.Queue()
            proc=ctx.Process(target=worker,args=(board,fw.symbols,values,stop,messages,str(DAY/(board[0]+'_原始采样.jsonl'))))
            proc.start();kind,ready=messages.get(timeout=25);assert kind=='ready',(kind,ready)
            u=ready['station'];assert u in (1,4) and u not in self.workers
            self.workers[u]=dict(proc=proc,stop=stop,messages=messages,values=values,ready=ready,board=board,fw=fw)
        self.log['baseline']=self.sample('baseline');self.save()
        assert all(not any(v['faults']) and not any(v['gpio']) for v in self.last.values())
        self.temp(1,{0:80,1:100,2:100});self.temp(4,{0:80,1:100,2:100})
        # Real room sensor and PID scans remain live. Configure demand only via HMI.
        for a,v in {125:0,126:0,127:0,128:1,129:1,248:0,332:1,333:0,334:0,
            329:2,330:0,336:1,327:0,161:300,412:1,426:100,427:1,428:0,
            1392:5,1393:65516,1394:100,1395:15,1396:16,1397:300,1398:2,1399:3,236:1}.items():self.wr(a,v)
        self.wait('heat settings propagated',lambda z:all(v['settings'][20:28]==[5,-20,100,15,16,300,2,3] for v in self.last.values()),60)
        self.wr(398,1)

    def rd(self,a):return self.c.read_holding_registers(1,a,1)[0]

    def wr(self,a,v):
        v&=65535;old=self.rd(a)
        if old==v:return
        self.changed.setdefault(a,old)
        e=dict(at=d.now(),t=time.monotonic(),address=a,value=v,before=old);self.log['writes'].append(e);self.save()
        self.c.write_single_register(1,a,v);e['readback']=self.rd(a);assert e['readback']==v,e;self.save()

    def temp(self,u,changes):
        w=self.workers[u];raw={}
        for ch,temp in changes.items():
            if temp is None:raw[ch]=-1;continue
            if temp=='fault':raw[ch]=0;continue
            value=temp-w['ready']['cal'][ch];i=math.floor(value/10)+50;f=value/10-(i-50)
            table=w['ready']['table'];r=table[i]+f*(table[i+1]-table[i])
            raw[ch]=round(2.048*r/(5.1+r)/.0000625)
        with w['values'].get_lock():
            for ch,v in raw.items():w['values'][ch]=v
        e=dict(at=d.now(),t=time.monotonic(),station=u,requested_temperature10=changes,raw=raw)
        self.log['input_events'].append(e);self.save();return e['t']

    def sample(self,label):
        for u,w in self.workers.items():
            while True:
                try:kind,z=w['messages'].get_nowait()
                except queue.Empty:break
                if kind=='error':raise RuntimeError(z)
                if kind=='sample':self.last[u]=z
            if u not in self.last:
                kind,z=w['messages'].get(timeout=10);assert kind=='sample',(kind,z);self.last[u]=z
            assert w['proc'].is_alive() and time.monotonic()-self.last[u]['t']<3,('stale acquisition',u)
        t=self.ss.target;sy=self.sy
        z=dict(at=d.now(),t=time.monotonic(),label=label,state=read_params(t,sy,700,11),
            request=read_params(t,sy,398,1)[0],mode=read_params(t,sy,236,1)[0],gate=read_params(t,sy,1300,1)[0],
            owner=t.read8(sy['PSC316DefrostOwner']),comm=read_params(t,sy,594,4),faults=read_params(t,sy,594,54),
            EEV_target=read_params(t,sy,1145,8),EEV_current=read_params(t,sy,1153,8),
            PID=read_params(t,sy,872,10),output=list(t.read_memory_block8(sy['output'],16)),AO=read_params(t,sy,914,10),
            unit_mirrors={str(u):read_params(t,sy,1550+70*(u-1),7) for u in (1,4)},
            outdoor={str(u):dict(t=v['t'],tick=v['tick'],gpio=v['gpio'],published=v['published'][:2]) for u,v in self.last.items()})
        assert z['gate']==0,'factory IO gate unexpectedly enabled'
        assert all(v['settings'][32]==u for u,v in self.last.items()),'station changed'
        assert sum(v['symbols']['PSC316DefrostState'][0] in (1,2) for v in self.last.values())<=1,('simultaneous defrost/recovery',z)
        self.stream.write(json.dumps(z,separators=(',',':'))+'\n')
        if z['t']-self.notice>25:
            print('DEFROST',label,z['at'],'owner',z['owner'],'step',z['state'][9],
                [(u,v['gpio'],v['published'][:3],v['symbols']['DefGapCount'][:2]) for u,v in self.last.items()],flush=True)
            self.notice=z['t'];self.log['progress']=dict(label=label,at=z['at']);self.save()
        return z

    def wait(self,label,pred,seconds=60):
        end=time.monotonic()+seconds
        while True:
            z=self.sample(label)
            if pred(z):self.mark(label,z);return z
            assert time.monotonic()<end,('timeout',label)
            time.sleep(.09)

    def hold(self,label,seconds,check=None):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            z=self.sample(label)
            if check:assert check(z),('hold condition failed',label)
            time.sleep(.09)
        self.mark(label,z)

    def mark(self,label,z=None):
        e=dict(label=label,at=d.now(),t=time.monotonic(),indoor=z,outdoor={str(k):v for k,v in self.last.items()})
        self.log['marks'].append(e);self.save();print('MARK',label,flush=True);return e

    def state(self,u):return self.last[u]['symbols']['PSC316DefrostState'][0]

    def both(self,u):return self.last[u]['gpio'][:2]==[1,1]

    def manual(self,u,comp,enter):
        self.wait('330 confirmed selected circuit '+('heat' if enter else 'defrost')+' feedback',
            lambda z:z['unit_mirrors'][str(u)][4+comp]==(3 if enter else 4),20)
        self.wr(540,u)
        a=572 if enter else 573;t=self.ss.target;p=self.sy['Parameter']
        assert t.read16(p+2*a)==0
        e=dict(at=d.now(),t=time.monotonic(),station=u,comp=comp,enter=enter,
            method='legacy HMI input simulation, not normal Modbus writable',input_words={570:comp,a:1})
        self.log.setdefault('manual_commands',[]).append(e);self.save()
        t.write16(p+1140,comp);t.write16(p+2*a,1);t.flush()
        self.wait('manual command consumed',lambda z:t.read16(p+2*a)==0,8)
        e['consumed']=d.now();self.save()

    def recover(self,u,label):
        self.wait(label+' recovery entered',lambda z:self.state(u)==2,35)
        self.wait(label+' full60s recovery ended',lambda z:self.state(u)==0,85)
        self.wait(label+' owner released',lambda z:z['owner']!=u,15)

    def load(self,label='four compressors reloaded'):
        self.wait(label,lambda z:all(self.both(u) and self.state(u)==0 for u in (1,4)),550)

    def run(self):
        self.setup()
        if TIMED_ONLY:
            self.load('timed continuation four compressors loaded')
            self.timed()
            self.log['sequence_completed']=True;self.save();return
        # Manual: start while only one circuit is loaded, capture partner30s.
        self.wait('unit1 first heat compressor',lambda z:any(self.last[1]['gpio'][:2]),550)
        comp=1 if self.last[1]['gpio'][0] else 2
        self.mark('manual partner initial outputs');self.manual(1,comp,True)
        self.wait('manual unit1 active',lambda z:self.state(1)==1 and z['owner']==1,25)
        self.wait('manual unit1 both compressors',lambda z:self.state(1)==1 and self.both(1),50)
        self.hold('manual active outputs stable',8,lambda z:self.state(1)==1 and self.both(1))
        for comp in (1,2):
            self.wait('manual exit feedback circuit'+str(comp),lambda z:self.last[1]['published'][5+comp-1]==4,20)
            self.manual(1,comp,False)
            self.wait('manual circuit'+str(comp)+' GPIO off',lambda z:not self.last[1]['gpio'][comp-1],20)
        self.recover(1,'manual unit1');self.load()
        # Two different end temperatures in one cycle, independently per circuit.
        self.wr(1397,300);self.manual(4,1,True)
        self.wait('manual unit4 temperature trial active',lambda z:self.state(4)==1 and self.both(4),30)
        self.temp(4,{1:299,2:100});self.hold('end30C below threshold',8,lambda z:self.both(4))
        self.temp(4,{1:300});self.wait('end30C first circuit off only',lambda z:self.last[4]['gpio'][:2]==[0,1],20)
        self.wr(1397,600)
        self.wait('end60C setting reached316',lambda z:self.last[4]['settings'][25]==600,35)
        self.temp(4,{2:599});self.hold('end60C below threshold',8,lambda z:self.last[4]['gpio'][1]==1)
        self.temp(4,{2:600});self.recover(4,'end60C')
        self.temp(4,{1:100,2:100});self.wr(1397,400);self.load()
        # Two automatic rounds, different intervals, start thresholds, deltas and durations.
        for round_no,positive,negative,start,diff,gap_pos,gap_neg in ((1,2,3,-20,100,15,16),(2,4,2,-40,150,16,15)):
            for a,v in {1393:start&65535,1394:diff,1395:gap_pos,1396:gap_neg,1398:positive,1399:negative}.items():self.wr(a,v)
            self.temp(1,{0:100,1:100,2:100});self.temp(4,{0:100,1:100,2:100})
            self.wait('auto round'+str(round_no)+' actual intervals qualified',lambda z:
                max(self.last[1]['symbols']['DefGapCount'][:2])>=gap_pos*60 and
                max(self.last[4]['symbols']['DefGapCount'][:2])>=gap_neg*60 and
                all(max(v['symbols']['CompRunTime'][:2])>=300 for v in self.last.values()),1350)
            if round_no==1:
                # Isolate fin30s after ambient60s qualification. No state/counter writes.
                self.temp(1,{0:90,1:-20,2:100});self.hold('auto ambient60s while fin equals start',66,lambda z:self.state(1)==0)
                self.temp(1,{1:-21});self.hold('auto fin less than30s',27,lambda z:self.state(1)==0)
                self.temp(1,{1:-20});self.wait('auto fin hold resets at equality',lambda z:self.last[1]['symbols']['FinLowCount'][0]==0,8)
            # Both request; record cross-machine arbitration and naturally timed exits.
            self.temp(1,{0:90,1:-80,2:-80});self.temp(4,{0:-10,1:-180,2:-180})
            entered=set();finished=set();end=time.monotonic()+positive*60+negative*60+270
            while len(finished)<2:
                z=self.sample('auto round'+str(round_no)+' natural entry/timeouts')
                for u in (1,4):
                    st=self.state(u)
                    if st==1 and u not in entered:
                        entered.add(u);self.mark('auto'+str(round_no)+' unit'+str(u)+' entered',z)
                    if u in entered and st==2 and u not in finished:
                        finished.add(u);self.mark('auto'+str(round_no)+' unit'+str(u)+' timeout exit',z)
                        self.temp(u,{0:100,1:100,2:100})
                assert time.monotonic()<end,('automatic round incomplete',round_no,entered,finished)
                time.sleep(.09)
            self.wait('auto round'+str(round_no)+' both recovery clear',lambda z:all(self.state(u)==0 for u in (1,4)),100)
            self.load('auto round'+str(round_no)+' heat reload')
        self.timed()
        self.log['sequence_completed']=True;self.save()

    def timed(self):
        # Fault fallback: healthy circuit stays available; keep ordinary protection.
        for index,ambient,configured,threshold in ((1,120,2,150),(2,30,3,50)):
            for a,v in {1389:threshold,1390:20,1391:configured}.items():self.wr(a,v)
            self.temp(1,{0:threshold,1:100,2:100,5:'fault'})
            self.temp(4,{0:100,1:100,2:100})
            self.wait('timed'+str(index)+' sensor fault protected only circuit1',lambda z:self.last[1]['faults'][17]==1 and self.last[1]['gpio'][:2]==[0,1],60)
            self.wait('timed'+str(index)+' real20minute interval',lambda z:self.last[1]['symbols']['DefGapCount'][1]>=1200,1350)
            self.hold('timed'+str(index)+' threshold equality inhibits',10,lambda z:self.state(1)==0)
            self.temp(1,{0:threshold+1});self.hold('timed'+str(index)+' above threshold inhibits',8,lambda z:self.state(1)==0)
            self.temp(1,{0:ambient});self.wait('timed'+str(index)+' natural active',lambda z:self.state(1)==1,35)
            self.wait('timed'+str(index)+' natural duration exit',lambda z:self.state(1)==2,configured*60+35)
            self.temp(1,{0:100,5:None});self.recover(1,'timed'+str(index));self.load('timed'+str(index)+' healthy reload')

    def finish(self):
        try:
            if self.c and self.ss and self.workers:
                self.wr(398,0)
                # Keep simulated inputs healthy until normal outputs have stopped.
                for u in self.workers:self.temp(u,{0:80,1:100,2:100,5:None})
                self.wait('cleanup normalstop all outputs off',lambda z:z['state'][9]==0 and all(not any(v['gpio']) and not any(v['AO']) for v in self.last.values()),650)
                # Restore only settings written by this test; command remains stopped.
                for a,v in reversed(list(self.changed.items())):
                    if a==398:continue
                    e=dict(at=d.now(),address=a,value=v,restore=True);self.log['writes'].append(e)
                    self.c.write_single_register(1,a,v);e['readback']=self.rd(a);assert e['readback']==v,e
                for a in (570,572,573):self.ss.target.write16(self.sy['Parameter']+a*2,self.log['legacy_manual_inputs_before'][str(a)])
                self.ss.target.flush()
                for w in self.workers.values():
                    with w['values'].get_lock():w['values'][:]=[-1]*8
                self.hold('real inputs restored stopped',12)
                self.log['restoration_differences']={str(a):[v,self.rd(a)] for a,v in self.changed.items() if a!=398 and self.rd(a)!=v}
                assert not self.log['restoration_differences']
                assert inventory()==self.log['source_before'];self.log['restored']=True
        except BaseException:self.log['cleanup_error']=traceback.format_exc();self.save();raise
        finally:
            for w in self.workers.values():w['stop'].set()
            for w in self.workers.values():
                w['proc'].join(10)
                if w['proc'].is_alive():w['proc'].terminate();w['proc'].join(3)
            if self.ss:self.ss.close()
            if self.c:self.c.close()
            self.stream.close();self.log['finished']=d.now();self.save()


def main():
    global DAY,TIMED_ONLY
    ap=argparse.ArgumentParser();ap.add_argument('--attempt',default='1');ap.add_argument('--timed-only',action='store_true');args=ap.parse_args()
    TIMED_ONLY=args.timed_only
    if args.attempt!='1':DAY=DAY.with_name(DAY.name+'_第'+args.attempt+'轮')
    b=Bench()
    try:b.run()
    except BaseException:b.log['error']=traceback.format_exc();b.save();raise
    finally:b.finish()
    print('SEQUENCE COMPLETED; independent output/timing acceptance still required',flush=True)


if __name__=='__main__':main()
