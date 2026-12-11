"""Room PID compressor capacity load/unload/reload, production timing.

Stimulates raw room NTC acquisition only; normal Modbus setpoint/config.
Never forces demand, faults, timers, compressors or other actuator state.
"""
import json
import math
import struct
import threading
import time
import traceback
from contextlib import ExitStack
import deploy_di_faults_v1076_20261124 as deploy

dep=deploy.configure();d=dep.d
DAY=dep.R/'测试证据/室温PID压机加减载_V1076_20261124'


def signed(v):return v-65536 if v>=32768 else v


class Bench:
    def __init__(self):
        DAY.mkdir(exist_ok=True);self.path=DAY/'board.json';assert not self.path.exists()
        self.c=d.client();self.stack=ExitStack();self.targets=[];self.sy=[];self.touched=set()
        self.original=d.config(self.c);self.initial=d.snap(self.c)
        assert self.initial['2622']==dep.EXPECTED and self.initial['700'][9]==2
        assert self.original['315']==0 and self.original['236']==0 and self.original['163']==0
        assert not any(self.initial['594'])
        self.log=dict(started=d.now(),passed=False,original=self.original,initial=self.initial,
            writes=[],phases=[],events=[],checks=[],raw_inputs=[],
            scope='Room NTC0 raw acquisition simulation;PID room mode;production timers unchanged',
            firmware_modified=False,physical_terminal_measured=False)
        for bd in dep.BOARDS:
            image=dep.NEW if bd[0]=='330' else bd[6]
            ss=self.stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=bd[1],target_override=bd[2],
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            d.verify(ss.target,image);self.targets.append(ss.target);self.sy.append(d.symbols(image.with_suffix('.axf')))
        self.t=self.targets[2];self.sym=self.sy[2];self.lock=threading.RLock()
        self.table=struct.unpack('<201f',bytes(self.t.read_memory_block8(self.sym['NTCtable'],804)))
        self.raw=None;self.requested=None;self.error=None;self.end=threading.Event();self.last_write=0;self.max_gap=0
        self.samples=(DAY/'samples.jsonl').open('x',encoding='utf8',buffering=1)
        self.worker=threading.Thread(target=self.inject,daemon=True);self.worker.start()
        self.prev=None;self.notice=0;self.save()

    def save(self):dep.dump(self.path,self.log)
    def rd(self,a,n=1):return self.c.read_holding_registers(1,a,n)
    def wr(self,a,v):
        assert a in (125,127,160,248,332,333,334),'Only scoped normal PID/auxiliary configuration'
        self.touched.add(a);self.log['writes'].append(dict(at=d.now(),t=time.monotonic(),address=a,value=v));self.save()
        self.c.write_single_register(1,a,v);assert self.rd(a)==[v]

    def temperature(self,temp10):
        cal=signed(self.rd(495)[0]);degrees=(temp10-cal)/10;i=math.floor(degrees)+50;f=degrees-(i-50)
        res=self.table[i]+f*(self.table[i+1]-self.table[i]);raw=round(2.048*res/(5.1+res)/.0000625)
        with self.lock:self.raw=raw;self.requested=temp10
        event=dict(at=d.now(),t=time.monotonic(),room10=temp10,raw=raw,calibration=cal)
        self.log['raw_inputs'].append(event);self.save();return event

    def inject(self):
        try:
            while not self.end.is_set():
                with self.lock:
                    if self.raw is not None:
                        self.t.write16(self.sym['ADbuffer'],self.raw)
                        self.t.write_memory_block8(self.sym['NTC_Val_Filter'],list(struct.pack('<20H',*([self.raw]*20))))
                        self.t.write16(self.sym['NTC_AD'],self.raw);self.t.flush()
                        nt=time.monotonic()
                        if self.last_write:self.max_gap=max(self.max_gap,nt-self.last_write)
                        self.last_write=nt
                self.end.wait(.004)
        except BaseException:self.error=traceback.format_exc()

    @staticmethod
    def words(t,a,n):return list(struct.unpack('<'+'H'*n,bytes(t.read_memory_block8(a,2*n))))

    def sample(self,label,healthy=True):
        assert not self.error,self.error
        began=time.monotonic()
        with self.lock:
            p=self.sym['Parameter'];v={}
            for a,n in ((118,3),(160,3),(594,33),(700,15),(738,2),(872,22),(909,16),(956,13)):
                v.update({a+i:x for i,x in enumerate(self.words(self.t,p+2*a,n))})
            z=dict(at=d.now(),t=began,label=label,values=v,requested_room10=self.requested,
                room10=signed(v[738]),setpoint10=signed(v[739]),target=v[881],actual=v[119],
                pid_N=v[880],pid_E=signed(v[874]),pid_Z=signed(v[879]),
                room_acquired=self.t.read16(self.sym['ADbuffer']),room_consumed=self.t.read16(self.sym['NTC_AD']),
                expected_raw=self.raw,input_write_age_s=time.monotonic()-self.last_write if self.last_write else None,
                input_max_write_gap_s=self.max_gap,
                indoor_output=list(self.t.read_memory_block8(self.sym['output'],16)),
                indoor_DA=self.words(self.t,self.sym['DA'],10),
                minrun=list(struct.unpack('<10I',bytes(self.t.read_memory_block8(self.sym['CompMinRunCount'],40)))),
                minstop=list(struct.unpack('<10I',bytes(self.t.read_memory_block8(self.sym['CompMinStopCount'],40)))))
        outdoor=[]
        for t,sy in zip(self.targets[:2],self.sy[:2]):
            p=sy['Parameter'];pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
            outdoor.append(dict(gpio=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],
                faults=self.words(t,p+2*594,30),requests=[t.read16(p+2*1400),t.read16(p+2*1403)],
                eev_target=self.words(t,p+2*805,2),eev_position=self.words(t,p+2*809,2),
                eev_ready=list(t.read_memory_block8(sy['EEVPreopenReadyFlag'],2)),
                ambient10=signed(t.read16(p+2*1422)),defrost=self.words(t,p+2*1420,2)))
        z['outdoor']=outdoor;z['read_ended']=time.monotonic()
        self.samples.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
        output=[x for o in outdoor for x in o['gpio']]
        old=self.prev
        changes={str(a):v[a] for a in (118,119,707,709,710,874,879,880,881)
            if old is None or old['values'][a]!=v[a]}
        if changes or old is None or [o['gpio'] for o in old['outdoor']]!=[o['gpio'] for o in outdoor]:
            self.log['events'].append(dict(at=z['at'],t=began,label=label,changes=changes,
                room10=z['room10'],setpoint10=z['setpoint10'],outputs=[o['gpio'] for o in outdoor]));self.save()
        self.prev=z
        if healthy:
            assert not any(v[a] for a in range(594,627)),('Indoor fault',z)
            assert not any(x for o in outdoor for x in o['faults']),('Outdoor fault',z)
            assert v[710]==0,('Protective stop',z)
        if began-self.notice>20:
            print('TRACE',label,'room',z['room10']/10,'set',z['setpoint10']/10,'N',z['pid_N'],
                'target/actual',z['target'],z['actual'],'DO',[o['gpio'] for o in outdoor],flush=True)
            self.notice=began
        return z

    def wait(self,label,predicate,timeout=600,hold=5,quality=True):
        row=dict(name=label,started=d.now(),passed=False);self.log['phases'].append(row);self.save()
        began=time.monotonic();first=None
        while True:
            z=self.sample(label)
            input_ok=not quality or abs(z['room10']-self.requested)<=1
            if predicate(z) and input_ok:
                if first is None:first=z
                if z['t']-first['t']>=hold:
                    row.update(passed=True,first=first,last=z,elapsed_s=time.monotonic()-began,finished=d.now());self.save()
                    print('PASS',label,'target/actual',z['target'],z['actual'],'N',z['pid_N'],flush=True)
                    return first
            else:first=None
            assert time.monotonic()-began<timeout,('Timeout',label,z)
            time.sleep(.12)

    def finish(self):
        try:
            # Restore settings first while room acquisition is still controlled,
            # then relinquish NTC0 to the physical sensor, retaining user's run.
            for a in sorted(self.touched):
                self.c.write_single_register(1,a,self.original[str(a)])
            self.end.set();self.worker.join(10);assert not self.worker.is_alive() and not self.error
            with self.lock:self.raw=None;self.requested=None
            began=time.monotonic()
            while time.monotonic()-began<8:self.sample('physical room input restored');time.sleep(.2)
            actual=d.config(self.c)
            mismatch={a:[v,actual[a]] for a,v in self.original.items()
                if int(a) not in (1,115,118,119,167,373,1875,1923,1971,2019) and actual[a]!=v}
            self.log['configuration_mismatches']=mismatch;assert not mismatch,mismatch
            self.log['final_snapshot']=d.snap(self.c)
            assert self.log['final_snapshot']['398']==self.initial['398']
            self.log['restored']=True
        except BaseException:self.log['cleanup_error']=traceback.format_exc();raise
        finally:
            self.end.set();self.worker.join(10);self.stack.close();self.c.close();self.samples.close()
            self.log['finished']=d.now();self.save()


def main():
    b=Bench()
    try:
        # Isolate room-temperature compressor demand from reheat/dehumidification
        # and auxiliary output, preserving PID gains and production timing.
        for a,v in {125:0,127:0,248:0,332:0,333:0,334:0,160:240}.items():
            if b.rd(a)!=[v]:b.wr(a,v)
        b.temperature(280)
        b.wait('room28 set24 load all4',lambda z:z['target']==4 and z['actual']==4
            and all(o['gpio'][:2]==[1,1] for o in z['outdoor']),timeout=700,hold=10)
        b.temperature(200)
        b.wait('room20 set24 PID unload all4',lambda z:z['target']==0 and z['actual']==0
            and all(o['gpio'][:2]==[0,0] for o in z['outdoor']),timeout=700,hold=8)
        b.temperature(280)
        b.wait('room28 set24 reload all4 after minimum stop',lambda z:z['target']==4 and z['actual']==4
            and all(o['gpio'][:2]==[1,1] for o in z['outdoor']),timeout=700,hold=10)
        b.log['sequence_completed']=True
    except BaseException:b.log['error']=traceback.format_exc();b.save();raise
    finally:b.finish()
    b.log['passed']=b.log.get('sequence_completed',False) and b.log.get('restored',False)
    b.save();assert b.log['passed']
    print('ROOM PID BOARD PASS load/unload/reload;user parameters and physical room acquisition restored',flush=True)


if __name__=='__main__':main()
