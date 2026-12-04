"""Production full mode verification; isolated relay bench, all raw failures retained."""
import json
import struct
import time
import traceback
from pathlib import Path
from contextlib import ExitStack
import board_current_cool_heat_20261202 as normal
import deploy_production_v1064_v1246_20261118 as d
from build_all_comp_alarm_v1091_20261203 import R, OUT, inventory

DAY=R/'测试证据/正式冷热通风及锁定GPIO复测_20261204'
DAY.mkdir(exist_ok=True)
base=normal.base
base.DAY=normal.DAY=DAY
base.I=OUT/'PRODUCTION/PSC330_V10.91_PRODUCTION.hex'
base.O=OUT/'PRODUCTION/PSC316_V12.66_PRODUCTION.hex'
normal.inventory=inventory

def bootstrap():
    path=DAY/('开测前恢复_'+str(time.time_ns())+'.json')
    q={'started':d.now(),'restored':False,'writes':[]}
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    with ExitStack() as stack:
        c=d.client();stack.callback(c.close)
        boards={}
        for name,uid,target in [('330','50FF73067289515145451367','stm32f407ze')]+base.BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}))
            image=base.I if name=='330' else base.O
            boards[name]=(ss.target,d.symbols(image.with_suffix('.axf')))
            q.setdefault('image_verification',{})[name]=d.verify(ss.target,image);save()
        def snap():
            return {'at':d.now(),'330':{str(a):c.read_holding_registers(1,a,n) for a,n in
                [(398,1),(236,1),(495,1),(709,2),(861,1),(1298,3),(2534,1),(2550,1),(2598,4),(2622,18)]},
                'outdoors':{name:{'gpio':base.gpio(t),'p':{str(a):t.read16(sy['Parameter']+2*a) for a in
                    (197,600,601,602,603,615,616,1422,1501,1586)}} for name,(t,sy) in boards.items() if name!='330'}}
        q['before']=snap();save()
        def write(a,v):
            old=c.read_holding_registers(1,a,1)[0]
            if old!=v:
                q['writes'].append({'at':d.now(),'address':a,'before':old,'value':v});save()
                c.write_single_register(1,a,v)
        write(398,0)
        end=time.monotonic()+650
        while True:
            z=snap();q['latest']=z;save()
            if z['330']['709'][0]==0 and all(not any(v['gpio'][:6]) for v in z['outdoors'].values()):break
            assert time.monotonic()<end,('stop timeout',z)
            time.sleep(.5)
        for a in (236,495,2534,2550):
            write(a,0)
            if a>2500:time.sleep(3)
        time.sleep(12)
        q['after']=snap()
        assert all(q['after']['330'][str(a)]==[0] for a in (398,236,495,2534,2550))
        assert all(v['p']['1586']==0 and not any(v['gpio'][:6]) for v in q['after']['outdoors'].values())
        q.update(restored=True,finished=d.now());save()
        print('PREVIOUS PARAMETER RESTORE VERIFIED',json.dumps(q['after'],ensure_ascii=False),flush=True)

class Bench(normal.Bench):
    def __init__(self):
        self.active=None
        self.allow_fault=False
        super().__init__()
        self.q.update(versions={'330':'10.91','316':'12.66'},raw_cases=[],mode_cases=[],raw_failures=[])
        self.save()

    def sample(self):
        z=super().sample()
        for u,v in z['outdoor'].items():
            t=self.boards['外机'+u]
            v['unit_latch']=t.read8(self.sy['316']['OutdoorAllCompFaultLatched'])
            v['comp_total_seconds']=self.words(t,self.sy['316']['CompTotalRunSeconds'],4)
            v['fan_total_seconds']=self.words(t,self.sy['316']['OutdoorFanTotalRun'],4)
        z['indoor']['fault_status']=self.words(self.boards['330'],self.sy['330']['Parameter']+2598*2,4)
        return z

    def healthy(self,z,ambient_setup=False):
        if self.allow_fault:
            assert z['indoor']['p']['1299']==z['indoor']['p']['1300']==0
        else:super().healthy(z,ambient_setup)

    def reset(self):
        v=1-self.rd(524)
        self.q.setdefault('normal_resets',[]).append(dict(at=d.now(),value=v));self.save()
        self.c.write_single_register(1,524,v)

    def run(self):
        self.hold('original stopped baseline',5,self.no_load)
        self.write(236,1);self.write(495,-100);self.write(161,310);self.ambient_target(165)
        self.wait('heating original300s ambient qualification',lambda z:all(
            v['symbols']['AmbientPermitTiming'][4] and
            v['tick']-int.from_bytes(bytes(v['symbols']['AmbientPermitTick'][32:40]),'little')>=300000
            for v in z['outdoor'].values()),345,healthy=False)
        self.mark('heating formal ambient qualification completed')
        self.write(398,1)
        self.wait('heating indoor startup complete',lambda z:z['indoor']['p']['709']==2,150)
        self.load_four('heating1 startup and all DO timing',1)
        from board_full_modes_raw_20261204 import run_supplement
        run_supplement(self)
        self.demand_off('heating PID demand unloading',1)
        self.write(161,310);self.write(495,-100)
        self.load_four('heating2 normal minimumOFF restart',1)
        self.normal_stop('heating complete normal stop')
        self.q['mode_cases'].append({'mode':'heating','sequences_completed':True});self.save()
        self.write(236,0);self.ambient_target(265);self.write(495,100);self.write(160,160)
        self.write(398,1)
        self.wait('cooling indoor startup complete',lambda z:z['indoor']['p']['709']==2,150)
        self.load_four('cooling1 startup and all DO timing',0)
        self.wait('cooling high ambient dual fan output both boards',lambda z:all(
            v['gpio'][2:4]==[1,1] for v in z['outdoor'].values()),100)
        self.demand_off('cooling PID demand unloading',0)
        self.write(160,160);self.write(495,100)
        self.load_four('cooling2 normal minimumOFF restart',0)
        self.normal_stop('cooling complete normal stop')
        self.q['mode_cases'].append({'mode':'cooling','sequences_completed':True});self.save()
        self.write(236,2);self.write(398,1)
        self.wait('ventilation indoor startup complete',lambda z:z['indoor']['p']['709']==2,150)
        def vent(z):
            self.no_load(z)
            assert all(not any(v['gpio'][:6]) for v in z['outdoor'].values()),z
            assert not any(z['indoor']['output'][i] for i in (0,1,2,3)),z
        self.hold('ventilation120s no compressor fourway heating humidification',120,vent)
        self.normal_stop('ventilation complete normal stop')
        self.q['mode_cases'].append({'mode':'ventilation','sequences_completed':True})
        self.q['sequence_completed']=True;self.save()

    def close(self):
        try:
            if self.active:
                self.active.release=True;time.sleep(2);self.active.close();self.active=None
            self.allow_fault=True
            self.write(398,0)
            self.wait('cleanup ordinary shutdown actual DO OFF',self.stopped,650,healthy=False)
            # Restore cooling before removing the low-ambient heating stimulus.
            self.write(236,self.q['config_before']['236'])
            for a,old in reversed(list(self.changed.items())):
                if a not in (236,398):self.write(a,old)
            self.reset()
            self.phase='independent original parameter and stopped verification'
            end=time.monotonic()+20
            while time.monotonic()<end:self.sample();time.sleep(.2)
            self.q['restoration_differences']={str(a):[old,self.rd(a)] for a,old in self.changed.items()
                if a!=398 and self.rd(a)!=old}
            self.q['after']=self.sample()
            self.q['final_hmi']={str(a):self.c.read_holding_registers(1,a,n) for a,n in
                [(398,1),(709,2),(861,1),(1298,3),(2598,4),(2622,18)]}
            self.q['restored']=not self.q['restoration_differences'] and self.stopped(self.last) and self.rd(398)==0
            assert self.q['restored']
        except BaseException:
            self.q['cleanup_error']=traceback.format_exc();raise
        finally:
            self.q['finished']=d.now();self.save();self.stack.close();self.stream.close()

def main():
    b=None
    try:
        b=Bench();print('FULL MODES START',b.path,flush=True);b.run()
    except BaseException:
        if b:b.q['error']=traceback.format_exc();b.save()
        raise
    finally:
        if b:b.close()
    b.q['execution_completed']=bool(b.q.get('sequence_completed') and b.q.get('restored'))
    b.save();print('FULL MODES EXECUTION FINISHED',b.path,flush=True)

if __name__=='__main__':
    import sys
    if '--bootstrap' in sys.argv:bootstrap()
    else:main()
