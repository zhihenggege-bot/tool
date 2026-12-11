"""S04 live330 input tests: real ARM main loop, raw ADC stimulus, HMI settings.

No flash, reset, output/fault/timer/state forcing. Normal mode1300=0.
Power loads confirmed disconnected by user2026-12-01.
"""
import json,struct,threading,time,traceback
from pathlib import Path
import deploy_production_v1064_v1246_20261118 as d
from test_defrost_lifecycle_arm import Firmware
from diagnose_manual_do_20261126 import BOARDS

ROOT=Path(__file__).resolve().parents[1]
DAY=ROOT/'测试证据/安全问题在线验证_20261201'
IMAGE=ROOT/'.codex-tmp/defrost_clock_v1259_20261130/PRODUCTION/PSC330_V10.83_PRODUCTION.hex'

class Bench:
    def __init__(self):
        DAY.mkdir(exist_ok=True);self.path=DAY/('330_S04_'+str(time.time_ns())+'.json')
        self.stream=self.path.with_suffix('.jsonl').open('x',encoding='utf8',buffering=1)
        self.q=dict(started=d.now(),scope=__doc__,writes=[],marks=[],cases=[],restored=False)
        self.changed={};self.lock=threading.RLock();self.stop=threading.Event();self.raw=None;self.error=None
        self.c=d.client();self.ss=d.ConnectHelper.session_with_chosen_probe(unique_id=BOARDS[0][1],target_override=BOARDS[0][2],options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000})
        self.ss.open();self.t=self.ss.target;fw=Firmware(IMAGE.with_suffix('.axf'));self.sy=fw.symbols
        self.q['verified_flash_bytes']=d.verify(self.t,IMAGE)
        assert self.rd(398)==self.rd(709)==self.rd(1300)==0
        self.q['before']={str(a):self.rd(a,n) for a,n in ((0,125),(125,125),(250,125),(375,125),(1229,60),(594,54))}
        self.save();self.thread=threading.Thread(target=self.worker,daemon=True);self.thread.start()

    def save(self):
        tmp=self.path.with_suffix('.tmp');tmp.write_text(json.dumps(self.q,ensure_ascii=False,indent=2),'utf8');tmp.replace(self.path)
    def rd(self,a,n=1):
        v=self.c.read_holding_registers(1,a,n);return v[0] if n==1 else v
    def p(self,a,n=1):
        with self.lock:v=struct.unpack('<'+'h'*n,bytes(self.t.read_memory_block8(self.sy['Parameter'][0]+2*a,n*2)))
        return v[0] if n==1 else list(v)
    def write(self,a,v):
        old=self.rd(a);v&=65535
        if old==v:return
        self.changed.setdefault(a,old);e=dict(at=d.now(),address=a,before=old,value=v);self.q['writes'].append(e);self.save()
        self.c.write_single_register(1,a,v);assert self.rd(a)==v;e['verified']=True;self.save()
    def worker(self):
        try:
            last=time.monotonic();maxgap=0;next_read=0
            while not self.stop.is_set():
                with self.lock:
                    if self.raw is not None:
                        raw=[self.raw]*8
                        self.t.write_memory_block8(self.sy['ADC_Val'][0],list(struct.pack('<8H',*raw)))
                        self.t.write_memory_block8(self.sy['ADC_Val_Filter'][0],list(struct.pack('<80H',*([self.raw]*80))))
                        self.t.flush()
                    now=time.monotonic();maxgap=max(maxgap,now-last);last=now
                    if now>=next_read:
                        def var(n):
                            a,size=self.sy[n];return list(self.t.read_memory_block8(a,size))
                        z=dict(at=d.now(),t=now,requested_raw=self.raw,input_gap_s=maxgap,
                            AI=list(struct.unpack('<18h',bytes(self.t.read_memory_block8(self.sy['AI'][0],36)))),
                            sensor_status=var('SensorStatus'),faults=self.p(594,54),display={str(a):self.p(a) for a in (501,1125,1126,700,709,710,940)},
                            output=var('output'),AO=self.p(914,10),cfg=self.p(1229,60),
                            partial_stop=var('IndoorSensorPartialStopFlag'),tick=var('Systick_1ms'))
                        self.last=z;self.stream.write(json.dumps(z,separators=(',',':'))+'\n');next_read=now+.2;maxgap=0
                self.stop.wait(.004)
        except BaseException:self.error=traceback.format_exc()
    def hold(self,label,seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if self.error:raise RuntimeError(self.error)
            assert self.rd(398)==self.rd(709)==self.rd(1300)==0
            time.sleep(.2)
        with self.lock:z=self.last.copy()
        self.q['marks'].append(dict(label=label,sample=z));self.save()
        print(label,z['at'],'AI',z['AI'][:5],'status',z['sensor_status'][:5],
              '617/619',[z['faults'][23],z['faults'][25]],'partial',z['partial_stop'],flush=True)
        return z
    def run(self):
        # Both channels must actually be required to judge missing protection.
        for a,v in {125:1,248:1,334:1,329:3,336:1}.items():self.write(a,v)
        for ch in (1,3):
            cfg=1229+12*ch
            for i,v in {0:1,1:0,2:0,3:100,4:0,5:1000,8:0,9:0}.items():self.write(cfg+i,v)
        with self.lock:self.raw=1676
        self.hold('S04 valid raw input established before normal reset',6)
        self.write(524,0 if self.rd(524) else 1)
        healthy=self.hold('S04 healthy4.5V after normal HMI reset transmission',13)
        assert healthy['sensor_status'][1]==healthy['sensor_status'][3]==0
        assert healthy['faults'][23]==healthy['faults'][25]==0,('baseline faults not cleared',healthy)
        for ch,alarm in ((1,619),(3,617)):
            cfg=1229+12*ch
            self.write(cfg+9,50)
            bad=self.hold('S04 channel'+str(ch)+' below5V threshold',9)
            self.write(cfg+9,0)
            restored=self.hold('S04 channel'+str(ch)+' threshold restored',7)
            self.q['cases'].append(dict(channel=ch,alarm_address=alarm,healthy=healthy,invalid=bad,recovery=restored,
                validity='Assess actual stable raw input and SensorStatus before confirming finding; stopped outputs do not prove live compressor stop'))
            case=self.q['cases'][-1]
            actual=bad['AI'][ch]
            case['custom_invalid_confirmed']=actual<500 and bad['sensor_status'][ch]==0
            case['missing_alarm_reproduced']=case['custom_invalid_confirmed'] and bad['faults'][alarm-594]==0
            case['engineering_value_on_invalid']=bad['display'][str(501 if ch==1 else 1126)]
            self.save()
        self.q['sequence_completed']=True;self.save()
    def close(self):
        try:
            for a,v in reversed(list(self.changed.items())):
                self.c.write_single_register(1,a,v);assert self.rd(a)==v
            with self.lock:self.raw=None
            self.hold('original settings and physical raw input restored',9)
            self.q['restoration_differences']={str(a):[v,self.rd(a)] for a,v in self.changed.items() if self.rd(a)!=v}
            self.q['restored']=not self.q['restoration_differences']
        except BaseException:self.q['restore_error']=traceback.format_exc();raise
        finally:
            self.stop.set();self.thread.join(10);self.ss.close();self.c.close();self.stream.close()
            self.q['finished']=d.now();self.save()

def main():
    b=Bench()
    try:b.run()
    except BaseException:b.q['error']=traceback.format_exc();b.save();raise
    finally:b.close()
    print('EVIDENCE',b.path,flush=True)

if __name__=='__main__':main()
