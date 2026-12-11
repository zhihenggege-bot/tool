"""Normal Modbus type/polarity stimuli; read-only SWD captures, no RAM forcing."""
import json
import struct
import threading
import time
import traceback
from contextlib import ExitStack
from deploy_pressure_by_type_20261125 import DAY,OUT,R,BOARDS,EXPECTED,d,dump,idle
DEPLOY_DAY=DAY


class Bench:
    def __init__(self):
        self.path=DAY/'board_pressure.json';assert not self.path.exists()
        assert json.loads((DEPLOY_DAY/'deployment_final_audit.json').read_text('utf8'))['passed']
        self.c=d.client();self.stack=ExitStack();self.ts=[];self.sy=[]
        self.original=d.config(self.c);self.previous=None;self.notice=0
        assert idle(d.snap(self.c))
        for bd in BOARDS:
            image=OUT/f"PRODUCTION/PSC{'330_V10.77' if bd[0]=='330' else '316_V12.57'}_PRODUCTION.hex"
            ss=self.stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=bd[1],target_override=bd[2],options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            d.verify(ss.target,image);self.ts.append(ss.target);self.sy.append(d.symbols(image.with_suffix('.axf')))
        self.lock=threading.RLock();self.end=threading.Event();self.injecting=False;self.worker_error=None;self.max_gap=0;self.last_inject=0
        self.worker=threading.Thread(target=self.inject,daemon=True);self.worker.start()
        self.log=dict(started=d.now(),passed=False,checks=[],writes=[],events=[],original=self.original,
            target_memory_writes=True,physical_contacts_switched=False,scope='Stopped unit;normal Modbus type/polarity/reset;ADC acquisition buffers only for disconnected-probe stimulus;never writes faults,outputs,timers orSensorStatus')
        self.stream=(DAY/'board_pressure_samples.jsonl').open('x',encoding='utf8',buffering=1);self.save()

    def save(self):dump(self.path,self.log)
    def inject(self):
        try:
            while not self.end.is_set():
                with self.lock:
                    if self.injecting:
                        for t,sy in zip(self.ts[:2],self.sy[:2]):
                            t.write_memory_block8(sy['ADC_Val_Filter'],[0]*80)
                            t.write_memory_block8(sy['AD_Val'],[0]*8)
                            t.flush()
                        now=time.monotonic()
                        if self.last_inject:self.max_gap=max(self.max_gap,now-self.last_inject)
                        self.last_inject=now
                self.end.wait(.004)
        except BaseException:self.worker_error=traceback.format_exc()

    def acquisition_fault(self,enabled):
        with self.lock:self.injecting=enabled
        self.log.setdefault('ADC_stimuli',[]).append(dict(at=d.now(),t=time.monotonic(),four_pressure_inputs_invalid=enabled));self.save()
    def rd(self,a,n=1):return self.c.read_holding_registers(1,a,n)
    def wr(self,a,v):
        assert a in (2,4,524,1319,1343,1344,1830,1831,1878,1879,398)
        self.log['writes'].append(dict(at=d.now(),t=time.monotonic(),address=a,value=v));self.save()
        self.c.write_single_register(1,a,v)

    def sample(self,label):
        start=time.monotonic();out=[]
        assert not self.worker_error,self.worker_error
        for t,sy in zip(self.ts[:2],self.sy[:2]):
            p=sy['Parameter']
            def rd(a,n):return list(struct.unpack('<'+'H'*n,bytes(t.read_memory_block8(p+a*2,n*2))))
            pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
            with self.lock:out.append(dict(mode107=rd(107,1)[0],type_fan=rd(165,2),faults=rd(600,24),requests=rd(1400,12),
                GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],
                raw_input=list(t.read_memory_block8(sy['input'],8)),adjusted_HP=[t.read8(sy['X_00']),t.read8(sy['X_02'])],
                polarity=rd(2,4),pressure_values=rd(1443,4),sensor_status=list(t.read_memory_block8(sy['SensorStatus'],4)),
                ADC_filtered=list(struct.unpack('<4H',bytes(t.read_memory_block8(sy['AD_Val'],8))))))
        # Compact serial snapshots include all pressure-fault mirrors and Y05.
        master={str(a):self.rd(a,n) for a,n in ((107,1),(709,2),(819,1),(861,1),(1343,2),(1830,2),(1878,2),(2022,12),(2150,12))}
        z=dict(at=d.now(),t=start,label=label,outdoor=out,master=master,ADC_injection=self.injecting,max_inject_gap_s=self.max_gap,ended=time.monotonic())
        self.stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
        if self.previous is None or any(z['outdoor'][i]['GPIO']!=self.previous['outdoor'][i]['GPIO'] for i in (0,1)):
            self.log['events'].append(z);self.save()
        self.previous=z
        assert master['709'][0]==0,('Unexpected start',z)
        assert not any(v for o in out for v in o['GPIO']),('Unexpected outdoor DO',z)
        if start-self.notice>20:
            print('TRACE',label,'type/107',[(o['type_fan'],o['mode107']) for o in out],
                'pressurefaults',[o['faults'][8:12] for o in out],'Y05',master['819'],flush=True);self.notice=start
        return z

    def wait(self,label,predicate,timeout=35,hold=1):
        began=time.monotonic();since=None
        while True:
            z=self.sample(label)
            if predicate(z):
                if since is None:since=z['t']
                if z['t']-since>=hold:
                    self.log['checks'].append(dict(name=label,passed=True,elapsed=time.monotonic()-began,last=z));self.save();return z
            else:since=None
            assert time.monotonic()-began<timeout,('timeout',label,z)
            time.sleep(.12)

    def type(self,kind,fan):
        self.wr(1343,kind);self.wr(1344,fan)
        return self.wait(f'both type{kind}/fan{fan}/107 auto',lambda z:all(o['type_fan']==[kind,fan]
            and o['mode107']==(2 if kind==0 else 1) for o in z['outdoor']) and z['master']['107']==[2 if kind==0 else 1])

    def reset(self):
        # Same normal reset edge as the HMI. Real missing LP probes remain faulted.
        self.wr(524,1 if self.rd(524)==[0] else 0)

    def check_pressure_faults(self,kind):
        expected=[0,0,1,1] if kind==0 else [1,1,1,1]
        return self.wait(f'type{kind} physical missing pressure probes match installed set',lambda z:
            all(o['faults'][8:12]==expected for o in z['outdoor'])
            and z['master']['2022'][8:12]==expected and z['master']['2150'][8:12]==expected,hold=2)

    def readonly(self):
        for multi in (False,True):
            before=self.rd(106,2);error=None
            try:
                if multi:self.c.write_multiple_registers(1,106,[1-before[0],1])
                else:self.c.write_single_register(1,107,1)
            except Exception as e:error=str(e)
            after=self.rd(106,2)
            row=dict(name='107 FC16 atomic reject' if multi else '107 FC06 reject',passed=before==after,
                before=before,after=after,rejection_response=error)
            self.log['checks'].append(row);self.save();assert row['passed'],row

    def high_switch(self,circuit):
        reg=2+2*circuit
        z=self.sample('before HP polarity stimulus')
        values=[o['raw_input'][2*circuit] for o in z['outdoor']]
        assert len(set(values))==1,('Different physical raw inputs;cannot use common polarity stimulus',values)
        original=self.rd(reg)[0];active=values[0];normal=1-active
        assert original==normal,('Baseline HP already active',z)
        self.wr(reg,active)
        self.wait(f'HP switch{circuit+1} via polarity alarms606/607 on both boards',lambda z:
            all(o['adjusted_HP'][circuit]==1 and o['faults'][6+circuit]==1
                and o['faults'][6+1-circuit]==0 for o in z['outdoor'])
            and all(z['master'][str(a)][6+circuit]==1 for a in (2022,2150)),timeout=25)
        self.wr(reg,original)
        self.wait(f'HP switch{circuit+1} input restored before reset',lambda z:all(o['adjusted_HP'][circuit]==0 for o in z['outdoor']))
        self.reset()
        self.wait(f'HP switch{circuit+1} healthy reset clears HP alarm',lambda z:
            all(o['faults'][6:12]==[0]*6 for o in z['outdoor']),timeout=30)

    def finish(self):
        try:
            self.acquisition_fault(False)
            self.wr(398,0)
            for a in (2,4):self.wr(a,self.original[str(a)])
            self.wr(1319,1);self.type(self.original['1343'],self.original['1344'])
            self.wr(1319,self.original['1319']);self.reset()
            self.wait('baseline typeI;physical pressure inputs restored;faults clear',lambda z:
                all(o['type_fan']==[0,1] and o['mode107']==2 and o['faults'][6:10]==[0,0,0,0]
                    and o['faults'][10:12]==[0,0] for o in z['outdoor']),timeout=40,hold=3)
            actual=d.config(self.c)
            ignore={1,107,115,118,119,167,373,259,1875,1923,1971,2019,1876,1924,1972,2020}
            mismatch={a:[v,actual[a]] for a,v in self.original.items() if int(a) not in ignore and v!=actual[a]}
            self.log['configuration_mismatches']=mismatch;assert not mismatch,mismatch
            self.log['restored']=True;self.log['final_snapshot']=d.snap(self.c)
        except BaseException:self.log['cleanup_error']=traceback.format_exc();raise
        finally:
            self.end.set();self.worker.join(10);self.stream.close();self.stack.close();self.c.close();self.log['finished']=d.now();self.log['worker_error']=self.worker_error;self.save()


def main():
    global DAY
    DAY=DEPLOY_DAY/'attempt2_ADC_acquisition';DAY.mkdir(exist_ok=True)
    b=Bench()
    try:
        b.wr(1319,1);b.type(0,1)
        b.wait('physical pressure inputs healthy baseline',lambda z:all(o['sensor_status']==[0]*4 and o['faults'][8:12]==[0]*4 for o in z['outdoor']))
        b.acquisition_fault(True);b.check_pressure_faults(0);b.readonly()
        for kind in (1,2,0):b.type(kind,1 if kind==0 else 2);b.check_pressure_faults(kind)
        b.acquisition_fault(False)
        b.wait('real ADC input restored;all pressure faults auto clear',lambda z:all(o['sensor_status']==[0]*4 and o['faults'][8:12]==[0]*4 for o in z['outdoor']))
        # Independent unit types prove the former global107 broadcast cannot
        # erase the different installed-probe sets.
        b.wr(1319,0);b.wr(1878,2)
        b.wait('unit2 individual type2 gateway accepted',lambda z:z['outdoor'][1]['type_fan'][0]==2)
        b.wr(1879,2)
        b.wait('mixed I/III independent107 remains2/1',lambda z:
            [o['type_fan'] for o in z['outdoor']]==[[0,1],[2,2]]
            and [o['mode107'] for o in z['outdoor']]==[2,1] and z['master']['107']==[2],hold=8)
        b.wr(1319,1);b.type(0,1)
        for circuit in (0,1):b.high_switch(circuit)
        b.log['sequence_completed']=True
    except BaseException:b.log['error']=traceback.format_exc();b.save();raise
    finally:b.finish()
    b.log['passed']=b.log['sequence_completed'] and b.log['restored'];b.save()
    print('BOARD PRESSURE TEST PASS',len(b.log['checks']),'checks;normal settings and real ADC restored',flush=True)


if __name__=='__main__':main()
