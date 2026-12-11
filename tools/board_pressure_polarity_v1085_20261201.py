"""Normal1300=0 pressure-protection bench: HMI polarity reversal, read-only SWD.

Physical DI remains connected. Only normal Modbus configuration/start/reset writes;
never writes raw inputs, fault bits, outputs, lifecycle state or timing variables.
"""
import json
import struct
import sys
import time
import traceback
from contextlib import ExitStack

import deploy_pressure_polarity_v1085_20261201 as deploy
import deploy_production_v1064_v1246_20261118 as d
from diagnose_manual_do_20261126 import BOARDS

ROOT=deploy.ROOT;DAY=deploy.DAY;IMAGE=deploy.NEW


class Bench:
    def __init__(self, indoor_only=False):
        self.path=DAY/('在线极性验证_'+str(time.time_ns())+'.json')
        self.stream=self.path.with_suffix('.jsonl').open('x',encoding='utf-8',buffering=1)
        self.q=dict(started=d.now(),scope=__doc__,cases=[],writes=[],marks=[],restored=False,passed=False)
        self.changed={};self.stack=ExitStack();self.c=None;self.probes=[];self.last=None;self.progress=0
        self.q['outdoor_capture']='Modbus software feedback' if indoor_only else 'live316GPIO'
        self.c=d.client();self.stack.callback(self.c.close)
        self.sy=d.symbols(IMAGE.with_suffix('.axf'))
        assert self.rd(398)==self.rd(709)==self.rd(1300)==0
        self.t=self.attach(BOARDS[0])
        self.q['verified_flash_bytes']=d.verify(self.t,IMAGE)
        self.q['initial_main_parameters']=list(struct.unpack('<499H',self.mem(self.t,self.sy['Parameter']+2,998)))
        for b in (() if indoor_only else BOARDS[1:]):
            t=self.attach(b)
            self.probes.append((b[0],t))
        self.q['before']=self.sample()
        self.save()

    def attach(self,info):
        ss=d.ConnectHelper.session_with_chosen_probe(unique_id=info[1],target_override=info[2],
            options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000})
        ss.open();self.stack.callback(ss.close);return ss.target

    @staticmethod
    def mem(t,a,n):
        base=a&~3;count=(a-base+n+3)//4
        raw=struct.pack('<'+'I'*count,*t.read_memory_block32(base,count))
        return raw[a-base:a-base+n]

    def save(self):
        temp=self.path.with_suffix('.tmp');temp.write_text(json.dumps(self.q,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(self.path)

    def rd(self,a):return self.c.read_holding_registers(1,a,1)[0]

    def write(self,a,v):
        old=self.rd(a)
        if old==v:return
        self.changed.setdefault(a,old)
        row=dict(at=d.now(),address=a,before=old,value=v);self.q['writes'].append(row);self.save()
        self.c.write_single_register(1,a,v);assert self.rd(a)==v,(a,v)
        row['readback_verified']=True;self.save()

    def sample(self):
        t=self.t;sy=self.sy
        z=dict(at=d.now(),t=time.monotonic(),parameters={},timers={})
        for a,n in ((386,14),(594,54),(700,15),(819,1),(861,1),(888,8),(909,5),(1362,2)):
            z['parameters'].update({str(a+i):v for i,v in enumerate(struct.unpack('<'+'h'*n,self.mem(t,sy['Parameter']+2*a,2*n)))})
        z['input']=list(self.mem(t,sy['input'],14));z['output']=list(self.mem(t,sy['output'],16))
        z['X14']=t.read8(sy['X_14']);z['X15']=t.read8(sy['X_15'])
        for name in ('supply','returning'):
            raw=self.mem(t,sy[name],32);values=struct.unpack('<3Q',raw[:24])
            z['timers'][name]=dict(activeAt=values[0],normalAt=values[1],badAt=values[2],
                                   active=raw[24],normal=raw[25],bad=raw[26])
        z['tick']=int.from_bytes(self.mem(t,sy['Systick_1ms'],8),'little')
        z['outdoor_gpio']={}
        for name,target in self.probes:
            pb=target.read32(0x40010c0c);pd=target.read32(0x4001140c)
            z['outdoor_gpio'][name]=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]
        z['outdoor_feedback']={}
        if not self.probes:
            for unit,address in ((1,1600),(2,1670)):
                value=self.rd(address)
                z['outdoor_feedback'][str(unit)]=[(value>>(8+i))&1 for i in range(8)]
        z['finished_at']=d.now();z['capture_seconds']=time.monotonic()-z['t']
        self.stream.write(json.dumps(z,separators=(',',':'))+'\n');self.last=z
        assert z['parameters']['1300']==0 if '1300' in z['parameters'] else self.rd(1300)==0
        outside=z['outdoor_gpio'] or z['outdoor_feedback']
        assert outside and all(not any(g[i] for i in (0,1,2,3,4,5,7)) for g in outside.values()),'unexpected outdoor run in ventilation'
        return z

    def hold(self,label,seconds,validator=None):
        deadline=time.monotonic()+seconds;row=None
        while True:
            row=self.sample()
            if validator:assert validator(row),(label,row)
            if time.monotonic()>=deadline:break
            if time.monotonic()-self.progress>25:
                print('PRESSURE',label,row['at'],'step',row['parameters']['709'],'X14/15',row['X14'],row['X15'],
                      '912/913',row['parameters']['912'],row['parameters']['913'],flush=True);self.progress=time.monotonic()
            time.sleep(.15)
        self.q['marks'].append(dict(label=label,last=row));self.save();return row

    def wait(self,label,predicate,timeout):
        deadline=time.monotonic()+timeout
        while True:
            z=self.sample()
            if predicate(z):
                self.q['marks'].append(dict(label=label,last=z));self.save();return z
            assert time.monotonic()<deadline,(label,'timeout',z)
            if time.monotonic()-self.progress>25:
                print('WAIT',label,z['at'],'step',z['parameters']['709'],'alarm',z['parameters']['912'],z['parameters']['913'],flush=True);self.progress=time.monotonic()
            time.sleep(.15)

    def normal_reset(self):
        self.write(524,1-self.rd(524))
        return self.wait('normal fault reset clears aggregate and pressure',
            lambda z:z['parameters']['861']==z['parameters']['912']==z['parameters']['913']==0,20)

    def setup(self):
        assert self.rd(398)==self.rd(709)==0
        for a,v in {163:0,165:0,236:2,132:0,328:0,329:1,330:1,331:0,335:0,336:0,337:0,338:0,
                    395:0,396:0,397:0,386:2}.items():self.write(a,v)
        z=self.hold('polarity0 on physical raw1 gives healthy inputs',4)
        assert z['input'][12:14]==[1,1],('physical inputs changed',z)
        assert z['X14']==z['X15']==0
        self.normal_reset()

    def run_case(self,ch,repeat):
        reg=396 if ch==14 else 397;alarm=913 if ch==14 else 912;timer='returning' if ch==14 else 'supply'
        self.write(398,0)
        self.wait('stopped before pressure case',lambda z:z['parameters']['709']==0 and not any(z['output'][i] for i in (3,6)),90)
        for a,v in {396:0,397:0,386:3 if ch==14 else 2}.items():self.write(a,v)
        self.normal_reset()
        self.write(398,1)
        on=self.wait('fan actual output ON',lambda z:z['output'][3 if ch==15 else 6]==1 and z['timers'][timer]['active'],35)
        origin=on['timers'][timer]['activeAt']
        row=dict(channel=ch,repeat=repeat,fan_on=on,active_origin_tick=origin,checks={})
        self.q['cases'].append(row);self.save()
        # A brief triggered input inside the initial60s window must not trip.
        self.write(reg,1)
        early=self.hold(f'X{ch} early fault before60s',3,lambda z:z['parameters'][str(alarm)]==0)
        assert early['X'+str(ch)]==1 and early['input'][12:14]==[1,1]
        self.write(reg,0)
        ready=self.wait('normal continuous10s startup qualification',lambda z:z['parameters']['709']==2,25)
        row['early_trigger']=early;row['normal_ready']=ready
        row['checks']['reverse1_triggers_reverse0_normal']=early['X'+str(ch)]==1 and ready['X'+str(ch)]==0
        row['checks']['initial60s_inhibits_alarm']=early['tick']-origin<60000 and early['parameters'][str(alarm)]==0
        self.write(reg,1)
        if repeat==1:
            # Keep bad through60s but remove before completing10s after that gate.
            before=self.wait('bad almost10s after60s gate',lambda z:z['tick']-origin>=68000,80)
            assert before['parameters'][str(alarm)]==0
            self.write(reg,0)
            recovered=self.hold('normal interruption resets bad timer',1.2,lambda z:z['parameters'][str(alarm)]==0)
            assert not recovered['timers'][timer]['bad']
            self.write(reg,1)
            bad=self.wait('fault confirmation timer active',lambda z:z['timers'][timer]['bad'],3)
            short=self.wait('running fault under10s',lambda z:z['tick']-z['timers'][timer]['badAt']>=8000,12)
            assert short['parameters'][str(alarm)]==0
            self.write(reg,0)
            reset_timer=self.hold('short fault restored without alarm',1.2,lambda z:z['parameters'][str(alarm)]==0)
            assert not reset_timer['timers'][timer]['bad']
            row['short_fault']=short;row['interruption']=reset_timer
            row['checks']['under10s_no_alarm_and_restarts']=True
            self.write(reg,1)
        trip=self.wait('continuous10s confirmed pressure alarm',lambda z:z['parameters'][str(alarm)]==1,90)
        row['trip']=trip
        tm=trip['timers'][timer]
        row['elapsed_fan_to_trip_ms']=trip['tick']-origin
        row['elapsed_bad_to_trip_ms']=trip['tick']-tm['badAt']
        row['checks']['full60s_before_detection']=row['elapsed_fan_to_trip_ms']>=70000
        row['checks']['full10s_fault_confirmation']=row['elapsed_bad_to_trip_ms']>=10000
        row['checks']['correct_fault_address']=trip['parameters'][str(alarm)]==1 and trip['parameters'][str(912 if ch==14 else 913)]==0
        stopped=self.wait('alarm Y05 and indoor fans OFF',lambda z:z['output'][5]==1 and
            not any(z['output'][i] for i in (3,6)) and z['parameters']['709']==0,15)
        row['stopped']=stopped
        row['checks']['alarm_and_indoor_stop']=stopped['output'][5]==1 and stopped['parameters']['861']==1
        row['checks']['outdoor_outputs_remain_off']=all(not any(g[i] for i in (0,1,2,3,4,5,7))
            for g in (stopped['outdoor_gpio'] or stopped['outdoor_feedback']).values())
        row['outdoor_capture']=self.q['outdoor_capture']
        self.write(398,0);self.write(reg,0)
        latched=self.hold('physical input normal without reset remains latched',4)
        assert latched['X'+str(ch)]==0 and latched['parameters'][str(alarm)]==1
        row['healthy_latched']=latched;row['checks']['signal_recovery_does_not_clear_latch']=True
        reset=self.normal_reset();row['reset']=reset;row['checks']['normal_reset_clears_alarm']=reset['parameters'][str(alarm)]==0
        row['passed']=all(row['checks'].values());self.save();assert row['passed'],row['checks']
        print('CASE PASS',ch,repeat,'fan-to-trip',row['elapsed_fan_to_trip_ms'],'bad-to-trip',row['elapsed_bad_to_trip_ms'],flush=True)

    def close(self):
        try:
            if self.c:
                self.write(398,0)
                self.wait('final normal stop',lambda z:z['parameters']['709']==0 and not any(z['output'][i] for i in (3,6)),100)
                for a,old in reversed(list(self.changed.items())):
                    if a not in (398,524):self.write(a,old)
                self.normal_reset()
                self.q['restore_differences']={str(a):[v,self.rd(a)] for a,v in self.changed.items()
                                              if a not in (398,524) and self.rd(a)!=v}
                self.q['restored']=not self.q['restore_differences']
                self.q['final']=self.hold('final restored stopped snapshot',3)
                deadline=time.monotonic()+45
                while True:
                    state=self.t.read8(self.sy['IndoorParameterSaveState'])
                    # sys.c's global Old_Parameter is the500-word save shadow.
                    current=self.mem(self.t,self.sy['Parameter']+2,998)
                    shadow=self.mem(self.t,self.sy['Old_Parameter']+2,998)
                    if not state and current==shadow:break
                    assert time.monotonic()<deadline,('parameter save pending',state)
                    self.sample();time.sleep(.2)
                self.q['save_task_idle_shadow_matches']=True
                self.q['final_flash_verified_bytes']=d.verify(self.t,IMAGE)
        except BaseException:
            self.q['cleanup_error']=traceback.format_exc();raise
        finally:
            self.q['finished']=d.now();self.save();self.stack.close();self.stream.close()


def main():
    assert json.loads((DAY/'烧录记录.json').read_text(encoding='utf-8'))['passed']
    followup='--complete-return2' in sys.argv
    b=Bench(indoor_only=followup)
    try:
        b.setup()
        if followup:
            b.run_case(14,2)
        else:
            for ch in (15,14):
                for repeat in (1,2):b.run_case(ch,repeat)
        b.q['sequence_completed']=True
    except BaseException:
        b.q['error']=traceback.format_exc();b.save();raise
    finally:b.close()
    b.q['passed']=b.q['sequence_completed'] and b.q['restored'] and all(c['passed'] for c in b.q['cases']);b.save()
    m=json.loads((deploy.OUT/'manifest.json').read_text(encoding='utf-8'))
    m['hardware_tested']=True;m['hardware_test_scope']='X14/X15 two repetitions each, normal HMI polarity simulation, real60s+10s, ventilation isolated relay loads'
    (deploy.OUT/'manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2),encoding='utf-8')
    print('REQUESTED PRESSURE POLARITY BOARD CASES PASS; restored',b.path,flush=True)


if __name__=='__main__':main()
