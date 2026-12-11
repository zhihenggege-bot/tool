"""V10.86 board regression with physical room NTC and simulated316 raw pressure.

Three independent probe processes; input simulation is confined to316 ADC sample
and ADC filter buffers. No output/fault/demand/timer RAM writes. Normal1300=0,
formal timing. Power loads remain isolated per the existing bench authorization.
"""
import json
import time
import traceback
from contextlib import ExitStack
import board_pid_zero_v1086_20261201 as prior
import online_safety_outdoor_20261201 as s
from build_pid_zero_v1086_20261201 import R,OUT
from diagnose_manual_do_20261126 import BOARDS
from deploy_production_v1064_v1246_20261118 import now

DAY=R/'测试证据/PID零需求板测_V1086_20261202'
prior.DAY=DAY
s.IMAGE_NAMES={'330':'PSC330_V10.86_PRODUCTION','316':'PSC316_V12.60_PRODUCTION'}
OriginalBoard=s.Board


class CaptureBoard(OriginalBoard):
    def __init__(self,info,path):
        s.IMAGES=(OUT if info[0]=='330' else R/'.codex-tmp/s02_s04_v1084_v1260_20261201')/'PRODUCTION'
        super().__init__(info,path)

    def snapshot(self,gap):
        z=super().snapshot(gap)
        if self.indoor:
            size,fields=self.fw.structs['UNIT_STATUS_STRU_Write']
            z['requests']=[[self.t.read16(self.sy['UnitWriteStatus'][0]+m*size+fields['CompControl']+2*c)
                            for c in (0,1)] for m in (1,2)]
            for name in ('EEVPreopenReadyFlag','EEVPreopenTick','CompPrepareMask'):
                z['symbols'][name]=dict(bytes=list(self.var(name)))
        return z


s.Board=CaptureBoard


class Bench(prior.Bench):
    def __init__(self):
        self.path=DAY/('板上复测_'+str(time.time_ns())+'.json')
        self.raw=self.path.with_suffix('.jsonl').open('x',encoding='utf8',buffering=1)
        self.q=dict(started=now(),scope=__doc__,writes=[],cases=[],edges=[],errors=[],passed=False,restored=False)
        self.stack=ExitStack();self.changed={};self.last=None;self.notice=0;self.phase='initial';self.boards={}
        self.c=prior.d.client();self.stack.callback(self.c.close)
        for b in BOARDS:
            board=s.RemoteBoard(b,DAY/(self.path.stem+'_'+b[0]+'.jsonl'))
            self.boards[board.u]=board;self.stack.callback(board.close)
        self.q['original_config']={str(a+i):v for a,n in ((0,125),(125,125),(250,125),(375,125))
                                  for i,v in enumerate(self.c.read_holding_registers(1,a,n))}
        self.q['initial']=self.sample();self.save()
        p=self.q['initial']['indoor']['p']
        assert p['709']==p['1300']==p['1299']==0
        assert p['315']==p['125']==p['127']==p['332']==0
        assert self.rd(365)==1
        # Existing low pressure inputs are missing; use declared raw input
        # simulation. Keep fitted-sensor config and protection code intact.
        for u in (1,2):self.boards[u].adc=1800
        self.wait('simulated valid LP inputs clear610611',
                  lambda z:all(v['p']['610']==v['p']['611']==0 for v in z['outdoor'].values()),30,healthy=False)
        reset=self.rd(524)
        self.c.write_single_register(1,524,1-reset)
        self.q['normal_reset']=dict(at=now(),address=524,before=reset,value=1-reset)
        self.wait('normal stopped fault reset',lambda z:z['indoor']['p']['861']==0,30,healthy=False)
        self.hold('valid pressure and stopped baseline',4,self.no_start)

    def sample(self):
        z=dict(at=now(),t=time.monotonic(),phase=self.phase,outdoor={})
        deadline=time.monotonic()+12
        for u,b in self.boards.items():
            while b.last is None:
                assert not b.error,b.error
                assert time.monotonic()<deadline,'no probe sample'
                time.sleep(.05)
            assert not b.error,b.error
            raw=b.last
            assert time.monotonic()-raw['t']<8,('stale probe sample',u)
            v=dict(at=raw['at'],capture_t=raw['t'],p=raw['parameters'],output=raw['output'],symbols=raw['symbols'],
                   AI=raw['AI'],sensor_status=raw['sensor_status'],input_gap_s=raw['input_gap_s'])
            if u==0:v['requests']=raw['requests'];z['indoor']=v
            else:v['gpio']=raw['gpio'];z['outdoor'][str(u)]=v
        self.raw.write(json.dumps(z,separators=(',',':'))+'\n')
        for u,v in z['outdoor'].items():
            previous=self.last['outdoor'][u]['gpio'] if self.last else None
            if previous!=v['gpio']:
                event=dict(at=v['at'],t=v['capture_t'],unit=u,before=previous,after=v['gpio'],phase=self.phase,
                           previous_at=self.last['outdoor'][u]['at'] if self.last else None)
                self.q['edges'].append(event);self.save();print('DO EDGE',event,flush=True)
        self.raw.write(json.dumps(z,separators=(',',':'))+'\n')
        self.last=z
        if time.monotonic()-self.notice>25:
            p=z['indoor']['p']
            print('TRACE',self.phase,z['at'],'room/set',p['738'],p['739'],'N/target/actual',p['880'],p['881'],p['119'],
                  'requests',z['indoor']['requests'],'GPIO',{u:v['gpio'] for u,v in z['outdoor'].items()},flush=True)
            self.notice=time.monotonic()
        return z

    def write(self,a,v):
        # Today's physical room is about19C. Use30C for no cooling demand,
        # and legal16C for positive demand; never use an out-of-range8C.
        if a==160:v=300 if v==160 else 160 if v==80 else v
        return super().write(a,v)

    def close(self):
        try:
            self.write(398,0)
            self.wait('final normal stop before restoration',lambda z:z['indoor']['p']['709']==0 and self.count(z)==0,240,healthy=False)
            for a,old in self.changed.items():
                if a!=398:prior.Bench.write(self,a,old)
            self.q['restore_differences']={str(a):[old,self.rd(a)] for a,old in self.changed.items() if a!=398 and self.rd(a)!=old}
            self.q['restored']=not self.q['restore_differences']
            self.q['final_simulated_inputs']=self.sample()
            for u in (1,2):self.boards[u].adc=None
            self.phase='physical pressure input restored, original missing-input alarms expected'
            end=time.monotonic()+8
            while time.monotonic()<end:self.sample();time.sleep(.2)
            self.q['final']=self.sample()
        except BaseException:self.q['cleanup_error']=traceback.format_exc();raise
        finally:
            self.q['finished']=now();self.save();self.stack.close();self.raw.close()


def main():
    b=Bench()
    try:b.run()
    except BaseException:b.q['error']=traceback.format_exc();b.save();raise
    finally:b.close()
    b.q['passed']=bool(b.q.get('sequence_completed') and b.q['restored']);b.save()
    print('BOARD PID ZERO REGRESSION PASS',b.path,flush=True)


if __name__=='__main__':main()
