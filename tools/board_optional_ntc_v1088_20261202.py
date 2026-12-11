"""Stopped board test, physical missing NTC2/3, ordinary configuration only.

No raw injection, no fault/output/timer writes, no fault reset,1300 remains0.
Record GPIO for both outdoor units throughout; restore all modified settings.
"""
import json
import struct
import time
import traceback
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from build_optional_ntc_v1088_20261202 import OUT, DAY

IMAGE=OUT/'PRODUCTION/PSC330_V10.88_PRODUCTION.hex'


class Bench:
    def __init__(self):
        self.path=DAY/('板上验证_'+str(time.time_ns())+'.json')
        self.stream=self.path.with_suffix('.jsonl').open('x',encoding='utf8',buffering=1)
        self.q=dict(started=d.now(),scope=__doc__,cases=[],writes=[],passed=False,restored=False)
        self.changed={};self.stack=ExitStack();self.c=d.client();self.stack.callback(self.c.close)
        self.probes={}
        for name,uid,target in [('330','50FF73067289515145451367','stm32f407ze'),
                ('外机1','30FF71064E4B323247481843','stm32f103rc'),
                ('外机2','56FF6E065067545548562587','stm32f103rc')]:
            ss=self.stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':100000}))
            self.probes[name]=ss.target
        self.sy=d.symbols(IMAGE.with_suffix('.axf'))
        self.outsy=d.symbols(d.R/'.codex-tmp/s02_s04_v1084_v1260_20261201/PRODUCTION/PSC316_V12.60_PRODUCTION.axf')
        self.q['flash_verified_bytes']=d.verify(self.probes['330'],IMAGE)
        assert self.rd(398)==self.rd(709)==self.rd(1300)==0
        self.q['before']=self.sample('before');self.save()

    def save(self):self.path.write_text(json.dumps(self.q,ensure_ascii=False,indent=2),'utf8')
    def rd(self,a,n=1):
        v=self.c.read_holding_registers(1,a,n);return v[0] if n==1 else v
    def write(self,a,v):
        old=self.rd(a)
        if old==v:return
        self.changed.setdefault(a,old)
        self.q['writes'].append(dict(at=d.now(),address=a,before=old,value=v));self.save()
        self.c.write_single_register(1,a,v);assert self.rd(a)==v,(a,v)
    def sample(self,label):
        t=self.probes['330'];a=self.sy['Parameter']
        def regs(start,n):return list(struct.unpack('<'+'H'*n,bytes(t.read_memory_block8(a+2*start,2*n))))
        gpio={};outdoor_faults={}
        for name,p in self.probes.items():
            if name=='330':continue
            pb=p.read32(0x40010c0c);pd=p.read32(0x4001140c)
            gpio[name]=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]
            outdoor_faults[name]=list(struct.unpack('<28H',bytes(p.read_memory_block8(self.outsy['Parameter']+1200,56))))
        z=dict(at=d.now(),t=time.monotonic(),label=label,alarms=regs(594,34),
            aggregate=regs(861,1)[0],temperature=regs(512,2),
            sensor_status=list(t.read_memory_block8(self.sy['SensorStatus'],17)),
            sensor_err=list(t.read_memory_block8(self.sy['SensorErr'],17)),
            partial_stop=t.read8(self.sy['IndoorSensorPartialStopFlag']),
            cfg={str(i):regs(i,1)[0] for i in (236,315,333,335,338,346,374,377,381,138,139)},
            stopped=regs(709,2),manual=regs(1300,1)[0],
            indoor_output=list(t.read_memory_block8(self.sy['output'],24)),outdoor_gpio=gpio,outdoor_faults=outdoor_faults)
        self.stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
        assert z['stopped']==[0,0] and z['manual']==0,z
        assert all(not any(g[:6]) for g in gpio.values()),gpio
        return z
    def hold(self,label,seconds):
        end=time.monotonic()+seconds;last=None
        while time.monotonic()<end:
            last=self.sample(label);time.sleep(.25)
        return last
    def expect(self,label,want,seconds=7):
        z=self.hold(label,seconds)
        got=[z['alarms'][6],z['alarms'][5]]
        checks=dict(correct_faults=got==want,correct_aggregate=z['aggregate']==int(any(want) or self.q['before']['aggregate']),
            correct_partial_stop=z['partial_stop']==int(any(want) and z['cfg']['236']!=2))
        row=dict(label=label,expected=want,actual=got,checks=checks,passed=all(checks.values()),sample=z)
        self.q['cases'].append(row);self.save()
        print(label,'faults600/599=',got,'Y05 alarm=',z['aggregate'],'partial=',z['partial_stop'],flush=True)
        assert row['passed'],row
    def run(self):
        assert self.q['before']['temperature']==[9999,9999],self.q['before']
        self.expect('original configuration; missing optional probes', [0,0],3)
        baseline={236:0,315:0,333:0,335:0,338:0,346:0,374:0,377:2,381:0,138:0,139:0}
        for a,v in baseline.items():self.write(a,v)
        scenarios=[('ambient compressor',{315:1},[1,0]),
            ('antifreeze normal standby',{346:100},[1,0]),
            ('AO preheat ambient',{333:1},[1,0]),
            ('staged preheat ambient',{333:2},[1,0]),
            ('AO preheat post PID',{333:1,374:1},[0,1]),
            ('enthalpy fresh valve',{335:2,377:1},[1,0]),
            ('enthalpy exhaust valve',{338:2,377:1},[1,0]),
            ('enthalpy mix valve',{381:1,377:1},[1,0]),
            ('both required; manual mask cannot bypass protection',
                {333:1,374:1,346:100,138:1,139:1},[1,1])]
        for name,config,want in scenarios:
            for a,v in config.items():self.write(a,v)
            self.expect(name,want)
            for a in config:self.write(a,baseline[a])
            self.expect(name+' disable consumer clears only optional faults',[0,0],1)
        for mode in (1,2):
            self.write(236,mode)
            self.expect(f'no consumers mode{mode}',[0,0],2)
        self.q['sequence_completed']=True;self.save()
    def close(self):
        try:
            for a,v in reversed(list(self.changed.items())):
                self.c.write_single_register(1,a,v);assert self.rd(a)==v
            z=self.hold('physical inputs and original configuration restored',8)
            self.q['after']=z
            self.q['restore_differences']={str(a):[v,self.rd(a)] for a,v in self.changed.items() if self.rd(a)!=v}
            self.q['restored']=not self.q['restore_differences']
            assert self.q['restored'] and z['aggregate']==self.q['before']['aggregate'] and z['alarms'][5:7]==[0,0],z
        finally:
            self.q['finished']=d.now();self.save();self.stack.close();self.stream.close()


def main():
    b=Bench()
    try:b.run()
    except BaseException:b.q['error']=traceback.format_exc();b.save();raise
    finally:b.close()
    b.q['passed']=bool(b.q.get('sequence_completed') and b.q['restored']);b.save()
    print('BOARD PASS',len(b.q['cases']),b.path,flush=True)


if __name__=='__main__':main()
