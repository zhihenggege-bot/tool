"""Production relay bench:2cool+2heat, all DO, cumulative seconds and HMI mirrors.

Only normal HMI parameters/NTC offsets provide stimuli. No output, demand,
fault, clock or cumulative counter RAM forcing. Original settings restored.
"""
import json
import struct
import time
import traceback
from pathlib import Path
import board_current_cool_heat_20261202 as previous
from deploy_three_findings_20261203 import DAY, IMAGES

base = previous.base
base.I = IMAGES['330']
base.O = IMAGES['316']
base.DAY = previous.DAY = DAY


class Bench(previous.Bench):
    def __init__(self):
        self.runtime_stream = None
        self.last_modbus = 0
        super().__init__()
        self.q.update(scope=__doc__,versions={'330':'10.89','316':'12.62'},
                      flashed_record='烧录记录.json',acceptance_status='running_not_yet_accepted')
        self.save()

    def sample(self):
        z = super().sample()
        diag = dict(at=base.d.now(),t=time.monotonic(),phase=self.phase,outdoor={})
        if self.runtime_stream is None:
            self.runtime_stream=self.path.with_name(self.path.stem+'_累计及显示.jsonl').open('x',encoding='utf8',buffering=1)
        for name,t in self.boards.items():
            if name=='330':continue
            sy=self.sy['316'];fw=self.f316
            item=dict(at=base.d.now(),t=time.monotonic(),gpio=base.gpio(t))
            for n in ('CompTotalRunSeconds','OutdoorFanTotalRun','OutdoorTotalRunSeconds',
                      'RuntimeWriteState','RuntimeSaveRequested','RuntimeLatestSequence',
                      'RuntimeUnsavedSeconds','FourActualStartTick','FourActualStartValid',
                      'OutdoorFanHandoverHold','OutdoorTypeIEnvHighCount','OutdoorTypeIHighStage'):
                if n not in fw.symbols:continue
                addr,size=fw.symbols[n];raw=self.mem(t,addr,size)
                if n in ('CompTotalRunSeconds','OutdoorFanTotalRun'):
                    item[n]=list(struct.unpack('<2I',raw))
                elif n=='FourActualStartTick':item[n]=list(struct.unpack('<2Q',raw))
                else:item[n]=list(raw) if n=='FourActualStartValid' else int.from_bytes(raw,'little')
            item['tick']=int.from_bytes(self.mem(t,sy['Systick_1ms'],8),'little')
            item['published_comp']=self.words(t,sy['Parameter']+1522*2,6)
            item['published_fan']=self.words(t,sy['Parameter']+1602*2,4)
            diag['outdoor'][name[-1]]=item
        if time.monotonic()-self.last_modbus>=10:
            # Read through the same Modbus client/code used by the monitor.
            # Comparing settled points separately avoids mistaking normal bus
            # refresh latency for a counting failure.
            diag['modbus_at']=base.d.now()
            diag['modbus']={str(a):self.c.read_holding_registers(1,a,n) for a,n in
                            [(119,1),(2602,8),(2670,4),(2876,8)]}
            self.last_modbus=time.monotonic()
        self.runtime_stream.write(json.dumps(diag,ensure_ascii=False,separators=(',',':'))+'\n')
        z['runtime']=diag
        return z

    def write(self,a,v):
        if a in (41,1345):
            assert (20<=v<=120) if a==41 else (0<=v<=120)
            old=self.rd(a)
            if old==v:return
            self.changed.setdefault(a,old)
            e=dict(at=base.d.now(),t=time.monotonic(),address=a,before=old,value=v)
            self.q['writes'].append(e);self.save()
            self.c.write_single_register(1,a,v)
            assert self.rd(a)==v
            e['readback_verified']=True;self.save()
        else:super().write(a,v)

    def runtime_mark(self,label):
        z=self.sample()
        self.q.setdefault('runtime_marks',[]).append(dict(label=label,at=z['at'],
                                                        runtime=z['runtime']))
        self.save()

    def run(self):
        self.hold('stopped cumulative baseline',20,self.no_load)
        self.runtime_mark('stopped baseline end')
        self.ambient_target(265)
        self.write(495,100)
        self.write(160,160)
        self.write(398,1)
        self.wait('cooling1 indoor start sequence',lambda z:z['indoor']['p']['709']==2,130)
        self.load_four('cooling1 high ambient handover',0)
        self.hold('cooling1 actual4 count119 stable and cumulative increasing',35,self.loaded)
        self.runtime_mark('cooling1 full loaded')
        self.demand_off('cooling1',0)
        self.wait('cooling1 fans finish normal stop',lambda z:all(not any(v['gpio'][:6]) for v in z['outdoor'].values()),120)
        self.hold('cooling1 stopped cumulative unchanged',20,self.no_load)
        self.runtime_mark('cooling1 stopped')
        self.write(160,160);self.write(495,100)
        self.load_four('cooling2 high ambient handover repeated',0)
        self.runtime_mark('cooling2 full loaded')
        self.normal_stop('cooling2')
        self.hold('cooling2 fully stopped cumulative retained',20,self.no_load)
        self.runtime_mark('cooling2 stopped')
        self.write(236,1);self.write(495,-100);self.write(161,310)
        self.ambient_target(165)
        self.wait('heating original300s ambient qualification',
                  lambda z:all(v['symbols']['AmbientPermitTiming'][4] and
                    v['tick']-int.from_bytes(bytes(v['symbols']['AmbientPermitTick'][32:40]),'little')>=300000
                    for v in z['outdoor'].values()),340,healthy=False)
        self.write(398,1)
        self.wait('heating1 indoor start sequence',lambda z:z['indoor']['p']['709']==2,130)
        self.load_four('heating1 full30s fourway delay',1)
        self.runtime_mark('heating1 full loaded')
        self.demand_off('heating1',1)
        self.wait('heating1 all outdoor outputs stopped',lambda z:all(not any(v['gpio'][:6]) for v in z['outdoor'].values()),120)
        self.hold('heating1 stopped cumulative retained',20,self.no_load)
        self.runtime_mark('heating1 stopped')
        # A different valid delay and normal-stop hold exercise the independent
        # timers; compressor minimum protections remain120/180/30.
        self.normal_stop('heating1 before changing stopped-only1345')
        self.write(41,60);self.write(1345,30)
        self.write(161,310);self.write(495,-100)
        self.write(398,1)
        self.wait('heating2 indoor start sequence',lambda z:z['indoor']['p']['709']==2,130)
        self.load_four('heating2 full60s fourway delay hold30',1)
        self.runtime_mark('heating2 full loaded')
        self.normal_stop('heating2')
        self.hold('heating2 fully stopped cumulative retained',20,self.no_load)
        self.runtime_mark('heating2 stopped')
        self.q['sequence_completed']=True
        self.save()

    def close(self):
        try:super().close()
        finally:
            if self.runtime_stream is not None:self.runtime_stream.close()


def main():
    b=None
    try:
        b=Bench();b.run()
    except BaseException:
        if b is not None:b.q['error']=traceback.format_exc();b.save()
        raise
    finally:
        if b is not None:b.close()
    b.q['execution_completed']=bool(b.q.get('sequence_completed') and b.q.get('restored'))
    b.q['passed']=False
    b.q['acceptance_status']='execution_completed_pending_independent_analysis'
    b.save()
    print('BOARD SEQUENCES FINISHED; INDEPENDENT ACCEPTANCE PENDING',b.path,flush=True)


if __name__=='__main__':main()
