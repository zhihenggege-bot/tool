"""Normal-mode board regression: physical room input, ordinary setpoints only.

No raw input/output/demand/timer/fault RAM writes. All outdoor DO GPIO captured.
Power loads remain disconnected per today's user confirmation. Terminal voltage
and contact operation are outside this software/GPIO acceptance.
"""
import json
import struct
import time
import traceback
from contextlib import ExitStack

import deploy_production_v1064_v1246_20261118 as d
from diagnose_manual_do_20261126 import BOARDS
from test_defrost_lifecycle_arm import Firmware
from build_pid_zero_v1086_20261201 import R,OUT,DAY

IMAGE=OUT/'PRODUCTION/PSC330_V10.86_PRODUCTION.axf'
OIMAGE=R/'.codex-tmp/s02_s04_v1084_v1260_20261201/PRODUCTION/PSC316_V12.60_PRODUCTION.axf'


class Bench:
    def __init__(self):
        self.path=DAY/('板上复测_'+str(time.time_ns())+'.json')
        self.raw=self.path.with_suffix('.jsonl').open('x',encoding='utf8',buffering=1)
        self.q=dict(started=d.now(),scope=__doc__,writes=[],cases=[],edges=[],errors=[],passed=False,restored=False)
        self.stack=ExitStack();self.changed={};self.last=None;self.notice=0;self.phase='initial'
        self.c=d.client();self.stack.callback(self.c.close)
        self.sy={kind:Firmware(img).symbols for kind,img in [('330',IMAGE),('316',OIMAGE)]}
        self.targets=[]
        for b in BOARDS:
            s=self.stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=b[1],target_override=b[2],
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':100000}))
            kind='330' if b[0]=='330' else '316'
            d.verify(s.target,IMAGE.with_suffix('.hex') if kind=='330' else OIMAGE.with_suffix('.hex'))
            self.targets.append((b[0],kind,s.target))
        self.q['original_config']={str(a+i):v for a,n in ((0,125),(125,125),(250,125),(375,125))
                                 for i,v in enumerate(self.c.read_holding_registers(1,a,n))}
        self.q['initial']=self.sample();self.save()
        z=self.q['initial']['indoor']['p']
        assert z['709']==z['1300']==z['1299']==0
        assert z['315']==z['125']==z['127']==z['332']==0
        assert self.rd(365)==1,'EEV preopening gate required'

    def save(self):
        p=self.path.with_suffix('.tmp');p.write_text(json.dumps(self.q,ensure_ascii=False,indent=2),'utf8');p.replace(self.path)

    @staticmethod
    def mem(t,a,n):
        base=a&~3;count=(a-base+n+3)//4
        v=struct.pack('<'+'I'*count,*t.read_memory_block32(base,count))
        return v[a-base:a-base+n]

    def rd(self,a):return self.c.read_holding_registers(1,a,1)[0]

    def write(self,a,v):
        assert a in (160,258,398),('Unscoped write',a)
        old=self.rd(a)
        if old==v:return
        self.changed.setdefault(a,old)
        e=dict(at=d.now(),address=a,before=old,value=v);self.q['writes'].append(e);self.save()
        self.c.write_single_register(1,a,v)
        assert self.rd(a)==v,(a,v)
        e['readback_verified']=True;self.save()

    def sample(self):
        z=dict(at=d.now(),t=time.monotonic(),phase=self.phase,outdoor={})
        for label,kind,t in self.targets:
            sy=self.sy[kind]
            blocks=((42,2),(118,3),(125,4),(160,1),(258,1),(315,1),(332,1),(398,1),
                    (594,54),(700,15),(738,2),(861,1),(872,10),(914,10),(1153,8),(1299,2)) if kind=='330' else ((179,3),(197,1),(600,28),(800,2),(1400,56))
            p={}
            for a,n in blocks:
                p.update({str(a+i):v for i,v in enumerate(struct.unpack('<'+'h'*n,self.mem(t,sy['Parameter'][0]+2*a,2*n)))})
            v=dict(at=d.now(),p=p,output=list(self.mem(t,*sy['output'])),symbols={})
            names=('EEVPreopenReadyFlag','EEVPreopenTiming','EEVPreopenTick','CompPrepareMask','UnitCommErr') if kind=='330' else ('CompRunTime','CompStopTime','AmbientLockout','PSC316DefrostState')
            for name in names:
                if name in sy:v['symbols'][name]=list(self.mem(t,*sy[name]))
            if kind=='330':
                size,fields=FirmwareStructs['UNIT_STATUS_STRU_Write']
                v['requests']=[[int.from_bytes(self.mem(t,sy['UnitWriteStatus'][0]+m*size+fields['CompControl']+2*c,2),'little')
                                  for c in (0,1)] for m in (1,2)]
                z['indoor']=v
            else:
                pb=t.read32(0x40010c0c);pd=t.read32(0x4001140c)
                v['gpio']=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]
                z['outdoor'][str(p['197'])]=v
        self.raw.write(json.dumps(z,separators=(',',':'))+'\n')
        for u,v in z['outdoor'].items():
            previous=self.last['outdoor'][u]['gpio'] if self.last else None
            if previous!=v['gpio']:
                e=dict(at=v['at'],t=z['t'],unit=u,before=previous,after=v['gpio'],phase=self.phase,
                       previous_at=self.last['outdoor'][u]['at'] if self.last else None)
                self.q['edges'].append(e);self.save();print('DO EDGE',e,flush=True)
        self.last=z
        if time.monotonic()-self.notice>25:
            p=z['indoor']['p']
            print('TRACE',self.phase,z['at'],'room/set',p['738'],p['739'],'N/target/actual',p['880'],p['881'],p['119'],
                  'requests',z['indoor']['requests'],'GPIO',{u:v['gpio'] for u,v in z['outdoor'].items()},flush=True)
            self.notice=time.monotonic()
        return z

    @staticmethod
    def count(z):return sum(sum(v['gpio'][:2]) for v in z['outdoor'].values())

    @staticmethod
    def requested(z):return sum(sum(x) for x in z['indoor']['requests'])

    def healthy(self,z):
        p=z['indoor']['p']
        assert p['1300']==0 and p['1299']==0 and p['710']==0,('Normal mode/protective stop',p)
        assert not any(p[str(a)] for a in range(594,627)),('indoor sensor/protection',p)
        assert not p['861'],('aggregate alarm',p)
        for u,v in z['outdoor'].items():
            assert not any(v['p'][str(a)] for a in range(600,628)),('outdoor fault',u,v)

    def hold(self,label,seconds,check=None):
        self.phase=label;end=time.monotonic()+seconds;first=None
        while True:
            z=self.sample();self.healthy(z)
            if first is None:first=z
            if check:check(z)
            if time.monotonic()>=end:break
            time.sleep(.15)
        row=dict(label=label,first=first,last=z,seconds=z['t']-first['t'],passed=True)
        self.q['cases'].append(row);self.save();return row

    def wait(self,label,predicate,timeout,healthy=True):
        self.phase=label;end=time.monotonic()+timeout
        while True:
            z=self.sample()
            if healthy:self.healthy(z)
            if predicate(z):return z
            assert time.monotonic()<end,('timeout',label,z)
            time.sleep(.15)

    def no_start(self,z):
        assert self.count(z)==0 and self.requested(z)==0,('Unexpected start/request',z)

    def run(self):
        self.write(160,160);self.write(398,1)
        self.wait('normal startup reaches running control step',lambda z:z['indoor']['p']['709']==2,90)
        self.hold('low room/no cooling demand repetition1',90,self.no_start)
        for repeat in (1,2):
            self.write(258,120)
            self.write(160,80)
            req=self.wait(f'repetition{repeat} true demand creates pending start',lambda z:self.requested(z)>0,45)
            assert self.count(req)==0,req
            self.hold(f'repetition{repeat} EEV preparation waiting',8,lambda z:self._check_preparing(z))
            self.write(160,300)
            zero=self.wait(f'repetition{repeat} withdrawn demand cancels pending',
                           lambda z:z['indoor']['p']['881']==0 and self.requested(z)==0,20)
            self.no_start(zero)
            self.hold(f'repetition{repeat} cancelled start stays off',35,self.no_start)
            self.q['cases'].append(dict(label=f'repetition{repeat} pending cancellation',request=req,cancelled=zero,passed=True));self.save()
            self.write(160,160)
            self.hold(f'repetition{repeat} original setpoint no demand',15,self.no_start)
        self.write(258,self.q['original_config']['258'])
        self.write(160,80)
        started=self.wait('true cooling demand starts a real compressor GPIO',lambda z:self.count(z)>0,150)
        assert self.count(started)==1,started
        unit,channel=next((u,c) for u,v in started['outdoor'].items() for c in (0,1) if v['gpio'][c])
        self.write(160,160)
        # New decision must be0; one running compressor must retain its run
        # request until its ordinary minimum-run qualification permits unload.
        zero=self.wait('running compressor target unloads to0',lambda z:z['indoor']['p']['881']==0,40)
        assert self.count(zero)==1,zero
        stopped=self.wait('normal minimum-run unloading completes',lambda z:self.count(z)==0,240)
        elapsed=stopped['t']-started['t']
        assert elapsed>=178,('too-short observed minimum run',elapsed)
        starts=[e for e in self.q['edges'] if e['before'] is not None and any(b==0 and a==1 for b,a in zip(e['before'][:2],e['after'][:2]))]
        assert len(starts)==1,('unwanted extra compressor startup',starts)
        self.q['cases'].append(dict(label='positive load plus minimum-run unload',unit=unit,channel=channel+1,
                                   start=started,zero_target=zero,stop=stopped,observed_seconds=elapsed,passed=True));self.save()
        self.hold('low room/no cooling demand repetition2',90,self.no_start)
        self.q['sequence_completed']=True;self.save()

    def _check_preparing(self,z):
        assert self.count(z)==0,('EEV wait bypassed',z)
        assert self.requested(z)>0,('Demand did not persist in preparation',z)

    def close(self):
        try:
            self.write(398,0)
            self.wait('final normal stop before restoration',lambda z:z['indoor']['p']['709']==0 and self.count(z)==0,240,healthy=False)
            for a,old in self.changed.items():
                if a!=398:self.write(a,old)
            self.q['restore_differences']={str(a):[old,self.rd(a)] for a,old in self.changed.items() if a!=398 and self.rd(a)!=old}
            self.q['restored']=not self.q['restore_differences']
            self.q['final']=self.sample()
        except BaseException:self.q['cleanup_error']=traceback.format_exc();raise
        finally:
            self.q['finished']=d.now();self.save();self.stack.close();self.raw.close()


FirmwareStructs=Firmware(IMAGE).structs


def main():
    b=Bench()
    try:b.run()
    except BaseException:b.q['error']=traceback.format_exc();b.save();raise
    finally:b.close()
    b.q['passed']=bool(b.q.get('sequence_completed') and b.q['restored']);b.save()
    print('BOARD PID ZERO REGRESSION PASS',b.path,flush=True)


if __name__=='__main__':main()
