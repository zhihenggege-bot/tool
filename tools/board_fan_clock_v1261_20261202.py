"""Two normal prestart/stop cycles per316; formal fan timers, all DO recorded.

Loads remain isolated per existing bench authorization. Normal1300=0 throughout.
Only normal HMI parameters: heating target/mode,EEV arrival wait,compressor
enables and NTC offset within +/-10C for low-ambient two-fan heating demand.
No output/fault/clock RAM writes.
The120s EEV arrival wait allows fan timer tests before compressor startup.
"""
import json
import struct
import time
import traceback
import argparse
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from build_fan_clock_v1261_20261202 import R,OUT,DAY
from deploy_fan_clock_v1261_20261202 import gpio,BOARDS
from test_defrost_lifecycle_arm import Firmware

I=R/'.codex-tmp/optional_ntc_v1088_20261202/PRODUCTION/PSC330_V10.88_PRODUCTION.hex'
O=OUT/'PRODUCTION/PSC316_V12.61_PRODUCTION.hex'


class Bench:
    def __init__(self,resume_from=None):
        self.path=DAY/('板测_'+str(time.time_ns())+'.json')
        self.stream=self.path.with_suffix('.jsonl').open('x',encoding='utf8',buffering=1)
        self.q=dict(started=d.now(),scope=__doc__,writes=[],cases=[],edges=[],passed=False,restored=False)
        self.stack=ExitStack();self.changed={};self.last=None;self.phase='baseline';self.notice=0
        self.c=d.client();self.stack.callback(self.c.close);self.boards={}
        self.sy={b:d.symbols(p.with_suffix('.axf')) for b,p in [('330',I),('316',O)]}
        for name,uid,target in [('330','50FF73067289515145451367','stm32f407ze')]+BOARDS:
            ss=self.stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}))
            image=I if name=='330' else O
            self.q.setdefault('flash_before',{})[name]=d.verify(ss.target,image)
            self.boards[name]=ss.target
        self.fw=Firmware(I.with_suffix('.axf'))
        self.q['config_before']={str(a+i):v for a,n in [(0,125),(125,125),(250,125),(375,125)]
                                for i,v in enumerate(self.c.read_holding_registers(1,a,n))}
        self.q['before']=self.sample();self.save()
        assert self.q['before']['indoor']['p']['398']==self.q['before']['indoor']['p']['709']==0
        self.healthy(self.q['before'],ambient_setup=True)
        self.original_before=self.q['before']
        if resume_from:
            previous=json.loads(resume_from.read_text('utf8'))
            self.q['resume_from']=str(resume_from)
            self.q['config_before']=previous['config_before']
            self.original_before=previous['before']
            for e in previous['writes']:self.changed.setdefault(e['address'],e['before'])
            self.q['inherited_original_values']=self.changed.copy();self.save()

    def save(self):
        p=self.path.with_suffix('.tmp');p.write_text(json.dumps(self.q,ensure_ascii=False,indent=2),'utf8');p.replace(self.path)
    def rd(self,a):return self.c.read_holding_registers(1,a,1)[0]
    def write(self,a,v):
        assert a in {160,161,236,258,398,250,251,252,253,2534,2550},a
        old=self.rd(a);v&=65535
        if old==v:return
        if a>=2500:
            deadline=time.monotonic()+10
            while self.boards['330'].read8(self.sy['330']['PSC316WriteJob']):
                assert time.monotonic()<deadline,'existing gateway write still active'
                time.sleep(.1)
        self.changed.setdefault(a,old)
        e=dict(at=d.now(),t=time.monotonic(),address=a,before=old,value=v)
        self.q['writes'].append(e);self.save();self.c.write_single_register(1,a,v)
        if a<500:assert self.rd(a)==v,(a,v)
        e['sent']=True;self.save()
        if a>=2500:
            deadline=time.monotonic()+12
            unit=1+(a-2534)//16
            t=self.boards['外机'+str(unit)]
            while True:
                active=self.boards['330'].read8(self.sy['330']['PSC316WriteJob'])
                actual=t.read16(self.sy['316']['Parameter']+1586*2)
                if not active and actual==v:break
                assert time.monotonic()<deadline,('gateway write not applied',a,v,actual,active)
                time.sleep(.1)
            e['target_verified']=True;self.save()
    def sample(self):
        z=dict(at=d.now(),t=time.monotonic(),phase=self.phase,outdoor={})
        for name,t in self.boards.items():
            sy=self.sy['330' if name=='330' else '316']
            def block(a,n):return list(struct.unpack('<'+'H'*n,bytes(t.read_memory_block8(sy['Parameter']+a*2,n*2))))
            def var(n):
                width=8 if n=='Systick_1ms' else 1
                return int.from_bytes(bytes(t.read_memory_block8(sy[n],width)),'little')
            blocks=[(398,1),(709,2),(861,1),(1298,3),(738,2),(880,2),(258,1),(250,4),(594,34)] if name=='330' else [(165,17),(197,1),(600,28),(1400,14),(1420,26),(1586,1)]
            p={str(a+i):v for a,n in blocks for i,v in enumerate(block(a,n))}
            row=dict(at=d.now(),t=time.monotonic(),p=p,tick=var('Systick_1ms'))
            if name=='330':
                row['output']=list(t.read_memory_block8(sy['output'],24))
                size,fields=self.fw.structs['UNIT_STATUS_STRU_Write']
                row['requests']=[[t.read16(sy['UnitWriteStatus']+m*size+fields['CompControl']+c*2) for c in (0,1)] for m in (1,2)]
                row['eev_current']=block(1153,8);row['eev_ready']=list(t.read_memory_block8(sy['EEVPreopenReadyFlag'],8))
                z['indoor']=row
            else:
                row.update(gpio=gpio(t),AO=list(struct.unpack('<2H',bytes(t.read_memory_block8(sy['DA'],4)))),
                    ambient_lock=var('AmbientLockout'),ambient_wait=var('AmbientWaitActive'))
                row['ambient_permit_tick']=list(struct.unpack('<5Q',bytes(t.read_memory_block8(sy['AmbientPermitTick'],40))))
                row['ambient_permit_timing']=list(t.read_memory_block8(sy['AmbientPermitTiming'],5))
                row['work_mode']=block(1,1)[0]
                for n in ('OutdoorFanRunTick','OutdoorFanStopTick','OutdoorFanChangeTick'):
                    count=1 if n=='OutdoorFanChangeTick' else 2
                    row[n]=list(struct.unpack('<'+'Q'*count,bytes(t.read_memory_block8(sy[n],count*8))))
                for n in ('OutdoorFanRunTickValid','OutdoorFanStopTickValid','OutdoorFanChangeTickValid'):
                    count=1 if n=='OutdoorFanChangeTickValid' else 2
                    row[n]=list(t.read_memory_block8(sy[n],count))
                z['outdoor'][str(p['197'])]=row
                if self.last:
                    previous=self.last['outdoor'][str(p['197'])]
                    for ch,(old,new) in enumerate(zip(previous['gpio'],row['gpio'])):
                        if old!=new:
                            e=dict(at=row['at'],t=row['t'],previous_at=previous['at'],previous_t=previous['t'],
                                unit=p['197'],output=f'Y{ch:02}',channel=ch,before=old,after=new,phase=self.phase,
                                tick=row['tick'],run_stamps=row['OutdoorFanRunTick'],stop_stamps=row['OutdoorFanStopTick'])
                            self.q['edges'].append(e);self.save();print('DO EDGE',e['at'],e['unit'],e['output'],old,new,flush=True)
        self.stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n');self.last=z
        if time.monotonic()-self.notice>=25:
            print('TRACE',self.phase,z['at'],'step',z['indoor']['p']['709'],'N/target',[z['indoor']['p'][str(a)] for a in (880,881)],
                'outdoor',{u:(v['gpio'],v['p']['1422'],v['ambient_lock'],v['ambient_wait']) for u,v in z['outdoor'].items()},flush=True)
            self.notice=time.monotonic()
        return z
    def healthy(self,z,ambient_setup=False):
        p=z['indoor']['p'];assert p['1300']==p['1299']==p['710']==0,('indoor gate/fault',p)
        if not ambient_setup:assert p['861']==0,('aggregate alarm',z)
        if any(p[str(a)] for a in range(594,628)):
            # The probe can read between SensorErrAction's raw assignment and
            # BoardErrAction's function-use mask. Preserve and independently
            # confirm such a read; a confirmed alarm still fails the test.
            time.sleep(.05)
            confirm=self.sample()
            self.q.setdefault('fault_read_rechecks',[]).append(dict(first=z,confirm=confirm));self.save()
            p2=confirm['indoor']['p']
            assert not any(p2[str(a)] for a in range(594,628)) and p2['861']==0,('confirmed indoor fault',p2)
        for u,v in z['outdoor'].items():
            assert not any(v['p'][str(a)] for a in range(600,628)),('outdoor fault',u,v)
            assert not any(v['gpio'][0:2]+v['gpio'][4:6]),('unexpected compressor/fourway output',u,v)
    def wait(self,label,predicate,timeout,healthy=True):
        self.phase=label;end=time.monotonic()+timeout
        while True:
            z=self.sample()
            if healthy:self.healthy(z)
            if predicate(z):return z
            assert time.monotonic()<end,('timeout',label,z)
            time.sleep(.08)
    def hold(self,label,seconds):
        self.phase=label;end=time.monotonic()+seconds
        while time.monotonic()<end:self.healthy(self.sample());time.sleep(.08)
    @staticmethod
    def stopped(z):return z['indoor']['p']['709']==0 and all(not any(v['gpio'][:6]) for v in z['outdoor'].values())
    def run(self):
        self.write(258,120);self.write(161,150);self.write(236,1)
        for u in (1,2):
            before=self.q['before']['outdoor'][str(u)]
            ambient=before['p']['1422'];old=before['p']['1586'];old=old-65536 if old>=32768 else old
            offset=old+60-ambient
            assert -100<=offset<=100,(u,ambient,old,offset)
            self.write(2534+(u-1)*16,offset)
        self.wait('6C ambient via normal offset forwarding',lambda z:all(55<=v['p']['1422']<=65 for v in z['outdoor'].values()),40,healthy=False)
        self.wait('original300s heating condition counter completes',lambda z:all(v['ambient_permit_timing'][4] and
            v['tick']-v['ambient_permit_tick'][4]>=z['indoor']['p']['1298']*1000 for v in z['outdoor'].values()),340,healthy=False)
        self.write(398,1)
        self.wait('normal heating startup at zero demand',lambda z:z['indoor']['p']['709']==2 and z['indoor']['p']['881']==0,100,healthy=False)
        self.hold('normal heating no-demand baseline',3)
        for u in (1,2):
            for index in range(4):self.write(250+index,int(index//2+1==u))
            for repeat in (1,2):
                label=f'unit{u} repeat{repeat}'
                self.write(161,320)
                on=self.wait(label+' normal preparation two fans on',lambda z:z['outdoor'][str(u)]['gpio'][2:4]==[1,1],110,healthy=False)
                self.healthy(on)
                self.hold(label+' both fan outputs stable',1)
                self.write(161,150)
                off=self.wait(label+' withdrawn demand normal fan stop complete',lambda z:z['indoor']['p']['881']==0 and
                    all(not any(v['gpio'][:6]) for v in z['outdoor'].values()),100)
                self.q['cases'].append(dict(label=label,passed=True,on=on,off=off));self.save()
        self.q['sequence_completed']=True;self.save()
    def close(self):
        try:
            self.write(398,0)
            self.wait('cleanup normalstop',self.stopped,180,healthy=False)
            for a,old in reversed(list(self.changed.items())):
                if a!=398:self.write(a,old)
            self.phase='original physical signals and settings recovery'
            end=time.monotonic()+12
            while time.monotonic()<end:self.sample();time.sleep(.1)
            for u in (1,2):
                original=self.original_before['outdoor'][str(u)]['p']['1586']
                assert self.last['outdoor'][str(u)]['p']['1586']==original,(u,original,self.last)
            self.q['restoration_differences']={str(a):[old,self.rd(a)] for a,old in self.changed.items() if a!=398 and self.rd(a)!=old}
            self.q['after']=self.sample();self.q['restored']=not self.q['restoration_differences']
            assert self.q['restored'] and self.stopped(self.q['after'])
        except BaseException:self.q['cleanup_error']=traceback.format_exc();self.save();raise
        finally:self.q['finished']=d.now();self.save();self.stack.close();self.stream.close()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--resume-from',type=__import__('pathlib').Path)
    args=parser.parse_args();b=Bench(args.resume_from)
    try:b.run()
    except BaseException:b.q['error']=traceback.format_exc();b.save();raise
    finally:b.close()
    b.q['passed']=bool(b.q.get('sequence_completed') and b.q['restored']);b.save()
    print('FAN CLOCK BOARD PASS',b.path,flush=True)


if __name__=='__main__':main()
