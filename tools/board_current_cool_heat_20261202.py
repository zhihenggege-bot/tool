"""Current configuration: two cooling and two heating load/unload sequences.

Production images; isolated relays/indicators under existing authorization.
Normal HMI setpoints and bounded NTC offsets provide stimuli. No RAM, output,
fault, timer or demand forcing; all original settings are restored on exit.
All outdoor DO GPIO, software EEV positions, PID and communication are logged.
This does not validate physical pressure/voltage, refrigerant or loaded machinery.
"""
import json
import struct
import time
import traceback
from pathlib import Path

import board_fan_clock_v1261_20261202 as base
from test_defrost_lifecycle_arm import Firmware
from build_normal_stop_v1070_20261119 import inventory

R = Path(__file__).resolve().parents[1]
DAY = R / '测试证据/当前配置冷热全流程_20261202'
DAY.mkdir(exist_ok=True)
base.DAY = DAY


class Bench(base.Bench):
    def __init__(self):
        self.f316 = Firmware(base.O.with_suffix('.axf'))
        self.confirmed_fault_since = None
        self.extra = {}
        self.stage_start = time.monotonic()
        self.fault_recheck = False
        super().__init__()
        self.q['scope'] = __doc__
        self.q['settings_all_before'] = {
            name: self.words(t, self.sy['330' if name == '330' else '316']['Parameter'] + 2, 499)
            for name, t in self.boards.items()}
        self.q['source_inventory_matches'] = {}
        current = inventory()
        for kind, image in [('330', base.I), ('316', base.O)]:
            m = json.loads((image.parent / 'manifest.json').read_text('utf8'))
            expected = {n:h for n,h in m['source_inventory'].items() if n.startswith('PSC'+kind)}
            assert all(current.get(n) == h for n,h in expected.items()), ('source mismatch', kind)
            self.q['source_inventory_matches'][kind] = True
        self.q['ambient_offsets_before'] = {u:self.last['outdoor'][u]['p']['1586'] for u in ('1','2')}
        assert all(self.rd(a) == v for a,v in [(388,2),(236,0),(38,0),(315,0),(431,1),
                  (125,0),(126,0),(329,1),(330,0),(331,0),(386,2),(365,1),(42,120),(43,180),(258,10)])
        assert all(v['p']['165']==0 and v['p']['166']==1 for v in self.last['outdoor'].values())
        self.save()

    @staticmethod
    def mem(t,a,n):
        lo = a & ~3
        count = (a-lo+n+3)//4
        data = struct.pack('<'+'I'*count, *t.read_memory_block32(lo,count))
        return data[a-lo:a-lo+n]

    @classmethod
    def words(cls,t,a,n):
        return list(struct.unpack('<'+'H'*n,cls.mem(t,a,n*2)))

    def sample(self):
        z = dict(at=base.d.now(),t=time.monotonic(),phase=self.phase,outdoor={})
        for name,t in self.boards.items():
            indoor = name == '330'
            sy = self.sy['330' if indoor else '316']
            fw = self.fw if indoor else self.f316
            blocks = [(118,3),(160,5),(236,1),(250,9),(315,1),(398,1),(500,24),(594,54),
                      (700,15),(738,6),(861,1),(872,37),(912,18),(1144,85),(1298,3),(1345,5)] if indoor else [
                      (1,1),(165,42),(527,2),(600,28),(800,32),(1400,102),(1586,8)]
            p={str(a+i):v for a,n in blocks for i,v in enumerate(self.words(t,sy['Parameter']+a*2,n))}
            row=dict(at=base.d.now(),t=time.monotonic(),p=p,
                     tick=int.from_bytes(self.mem(t,sy['Systick_1ms'],8),'little'),
                     output=list(self.mem(t,sy['output'],24 if indoor else 8)),
                     AO=self.words(t,sy['DA'],10 if indoor else 2),symbols={})
            names = ('EEVPreopenReadyFlag','EEVPreopenTiming','EEVPreopenTick','CompPrepareMask',
                     'UnitCommErr','CompMinRunCount','CompMinStopCount') if indoor else (
                     'EEVPreopenReadyFlag','EEVPreopenTiming','EEVPreopenTick',
                     'CompRunTime','CompStopTime','CompMinRunCount','CompMinStopCount',
                     'AmbientLockout','AmbientWaitActive','AmbientPermitTick','AmbientPermitTiming',
                     'PSC316DefrostState','OutdoorFanRunTick','OutdoorFanStopTick','OutdoorFanChangeTick')
            for n in names:
                if n in fw.symbols:
                    a,w = fw.symbols[n]
                    row['symbols'][n] = list(self.mem(t,a,w))
            if indoor:
                size,fields=self.fw.structs['UNIT_STATUS_STRU_Write']
                row['requests']=[[t.read16(sy['UnitWriteStatus']+m*size+fields['CompControl']+c*2)
                                  for c in (0,1)] for m in (1,2)]
                row['eev_current']=[p[str(a)] for a in range(1153,1161)]
                row['eev_ready']=row['symbols'].get('EEVPreopenReadyFlag',[])
                z['indoor']=row
            else:
                row['gpio']=base.gpio(t)
                row['gpio_t']=time.monotonic()
                row['ambient_lock']=row['symbols']['AmbientLockout'][0]
                row['ambient_wait']=row['symbols']['AmbientWaitActive'][0]
                z['outdoor'][str(p['197'])]=row
            row['finished_t']=time.monotonic()
        if self.last:
            for u,row in z['outdoor'].items():
                previous=self.last['outdoor'][u]
                for ch,(old,new) in enumerate(zip(previous['gpio'],row['gpio'])):
                    if old != new:
                        e=dict(at=row['at'],t=row['gpio_t'],previous_t=previous.get('gpio_t',previous['t']),
                               unit=int(u),channel=ch,output=f'Y{ch:02}',before=old,after=new,
                               phase=self.phase,tick=row['tick'],request=z['indoor']['requests'][int(u)-1],
                               comp_run=row['symbols'].get('CompRunTime'),comp_stop=row['symbols'].get('CompStopTime'),
                               eev_tick=row['symbols'].get('EEVPreopenTick'),eev_ready=row['symbols'].get('EEVPreopenReadyFlag'))
                        self.q['edges'].append(e)
                        print('DO EDGE',e['at'],u,e['output'],old,new,self.phase,flush=True)
            old=self.last['indoor']['output'];new=z['indoor']['output']
            for ch,(a,b) in enumerate(zip(old,new)):
                if a != b:
                    e=dict(at=z['indoor']['at'],t=z['indoor']['t'],unit=0,channel=ch,output=f'Y{ch:02}',
                           before=a,after=b,phase=self.phase,previous_t=self.last['indoor']['t'])
                    self.q['edges'].append(e)
                    print('INDOOR DO',e['at'],e['output'],a,b,self.phase,flush=True)
        self.stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
        self.last=z
        if time.monotonic()-self.notice >= 25:
            p=z['indoor']['p']
            print('TRACE',self.phase,z['at'],'step',p['709'],'room/set',p['738'],p['739'],
                  'N/target/actual',[p[str(a)] for a in (880,881,119)],'alarm',p['861'],
                  'outdoor',{u:(r['gpio'],r['p']['1422'],r['ambient_lock']) for u,r in z['outdoor'].items()},flush=True)
            self.notice=time.monotonic();self.save()
        return z

    def write(self,a,v):
        if a == 495:
            old=self.rd(a);v &= 65535
            if old == v:return
            assert -100 <= (v-65536 if v>=32768 else v) <= 100
            self.changed.setdefault(a,old)
            e=dict(at=base.d.now(),t=time.monotonic(),address=a,before=old,value=v)
            self.q['writes'].append(e);self.save()
            self.c.write_single_register(1,a,v)
            assert self.rd(a)==v,(a,v)
            e['readback_verified']=True;self.save()
        else:
            super().write(a,v)

    @staticmethod
    def count(z):return sum(sum(v['gpio'][:2]) for v in z['outdoor'].values())

    @staticmethod
    def requested(z):return sum(sum(x) for x in z['indoor']['requests'])

    def healthy(self,z,ambient_setup=False):
        p=z['indoor']['p']
        assert p['1299']==p['1300']==p['710']==0,('normal profile/protective stop',p)
        faults={u:{a:v['p'][str(a)] for a in range(600,628) if v['p'][str(a)]}
                for u,v in z['outdoor'].items()}
        fi={a:p[str(a)] for a in range(594,628) if p[str(a)]}
        bad=bool(fi or any(faults.values()) or (p['861'] and not ambient_setup))
        if bad:
            self.q.setdefault('suspect_samples',[]).append(dict(at=z['at'],phase=self.phase,indoor=fi,outdoor=faults,alarm=p['861']))
            self.save()
            if self.confirmed_fault_since is None:self.confirmed_fault_since=time.monotonic()
            assert time.monotonic()-self.confirmed_fault_since<2,('confirmed fault',fi,faults,p['861'])
        else:self.confirmed_fault_since=None
        if p['236']==0:
            assert all(v['gpio'][4:6]==[0,0] for v in z['outdoor'].values()),('fourway energized during cooling',z)

    def wait(self,label,predicate,timeout,healthy=True):
        self.phase=label;self.q['phase']=label;self.save()
        end=time.monotonic()+timeout
        while True:
            z=self.sample()
            if healthy:self.healthy(z)
            if predicate(z):return z
            assert time.monotonic()<end,('timeout',label,z)
            time.sleep(.15)

    def hold(self,label,seconds,check=None):
        end=time.monotonic()+seconds;self.phase=label;self.q['phase']=label;self.save()
        first=None
        while True:
            z=self.sample();self.healthy(z)
            if first is None:first=z
            if check:check(z)
            if time.monotonic()>=end:return dict(first=first,last=z)
            time.sleep(.15)

    def mark(self,label,z=None):
        self.q['cases'].append(dict(label=label,at=base.d.now(),sample=z or self.last,observed=True))
        self.save()

    def loaded(self,z):
        assert self.count(z)==4 and self.requested(z)==4,('four loads not retained',z)

    def no_load(self,z):
        assert self.count(z)==self.requested(z)==0,('unexpected request/restart',z)

    def ambient_target(self,celsius10):
        for u in ('1','2'):
            row=self.last['outdoor'][u]
            old=row['p']['1586'];old=old-65536 if old>=32768 else old
            v=old+celsius10-row['p']['1422']
            assert -100<=v<=100,('ambient target outside offset range',u,v)
            self.write(2534+(int(u)-1)*16,v)
        self.wait(f'ambient stimulus {celsius10/10:.1f}C received',
                  lambda z:all(abs(v['p']['1422']-celsius10)<=5 for v in z['outdoor'].values()),30,healthy=False)

    def load_four(self,label,mode):
        z=self.wait(label+' four compressor GPIO ON',lambda z:self.count(z)==4,600)
        self.mark(label+' four compressor GPIO ON',z)
        if mode==1:
            self.wait(label+' fourway energized for all four systems',
                      lambda z:all(v['gpio'][4:6]==[1,1] for v in z['outdoor'].values()),70)
        hold=self.hold(label+' continuous loaded observation',65,self.loaded)
        self.mark(label+' loaded observation completed',hold['last'])

    def demand_off(self,label,mode):
        # A bounded normal temperature offset and setpoint provide a clear
        # error reversal; leave every protection and PID coefficient intact.
        self.write(495,-100 if mode==0 else 0)
        self.write(160 if mode==0 else 161,320 if mode==0 else 150)
        z=self.wait(label+' PID target0',lambda z:z['indoor']['p']['881']==0,180)
        self.mark(label+' PID target0',z)
        z=self.wait(label+' all compressor GPIO OFF',lambda z:self.count(z)==0,420)
        self.mark(label+' all compressor GPIO OFF',z)
        self.wait(label+' no pending compressor requests',lambda z:self.requested(z)==0,30)
        self.hold(label+' no-demand no-restart observation',20,self.no_load)

    def normal_stop(self,label):
        self.write(398,0)
        z=self.wait(label+' complete normal shutdown',self.stopped,600,healthy=False)
        self.mark(label+' complete normal shutdown',z)
        self.hold(label+' stopped all outdoor outputs',5,self.no_load)

    def run(self):
        self.hold('original configuration stopped baseline',5,self.no_load)
        # First cooling load keeps the current physical signals and parameters.
        self.write(398,1)
        self.wait('cooling1 indoor start sequence',lambda z:z['indoor']['p']['709']==2,130)
        self.load_four('cooling1 original room16C target',0)
        # The existing dual-fixed-fan configuration is retained; temperature
        # input crosses25C to exercise both actual fan outputs.
        self.ambient_target(265)
        self.wait('cooling1 ambient>25C both fans each board',
                  lambda z:all(v['gpio'][2:4]==[1,1] for v in z['outdoor'].values()),90)
        self.hold('cooling1 two fans per outdoor retained',35,self.loaded)
        self.mark('cooling1 dual fan high ambient branch')
        self.demand_off('cooling1',0)
        self.write(160,self.q['config_before']['160']);self.write(495,self.q['config_before']['495'])
        self.load_four('cooling2 restart with minimumOFF120',0)
        self.normal_stop('cooling2')
        # Heating uses the same type/fan/PID/EEV/protection settings. Ambient
        # qualification remains the original300 seconds, never accelerated.
        self.write(236,1)
        self.write(495,-100)
        self.ambient_target(165)
        self.wait('heating ambient original300s continuous qualification',
                  lambda z:all(v['symbols']['AmbientPermitTiming'][4] and
                    v['tick']-int.from_bytes(bytes(v['symbols']['AmbientPermitTick'][32:40]),'little')>=300000
                    for v in z['outdoor'].values()),340,healthy=False)
        self.mark('heating300s continuous qualification completed')
        self.write(398,1)
        self.wait('heating1 indoor start sequence',lambda z:z['indoor']['p']['709']==2,130)
        self.load_four('heating1 original31C target simulated room',1)
        self.demand_off('heating1',1)
        self.write(161,self.q['config_before']['161']);self.write(495,-100)
        self.load_four('heating2 restart with minimumOFF120',1)
        self.normal_stop('heating2')
        self.q['sequence_completed']=True;self.save()

    def close(self):
        try:
            self.write(398,0)
            self.wait('cleanup ordinary shutdown',self.stopped,650,healthy=False)
            # Restore offsets while stopped, then the selected operating mode.
            for a,old in reversed(list(self.changed.items())):
                if a not in (398,236):self.write(a,old)
            if 236 in self.changed:self.write(236,self.changed[236])
            self.phase='original inputs and configuration restored'
            end=time.monotonic()+12
            while time.monotonic()<end:self.sample();time.sleep(.2)
            self.q['restoration_differences']={str(a):[old,self.rd(a)] for a,old in self.changed.items()
                                               if a!=398 and self.rd(a)!=old}
            self.q['after']=self.sample()
            for u,old in self.q.get('ambient_offsets_before',{}).items():
                assert self.last['outdoor'][u]['p']['1586']==old,(u,'offset not restored')
            self.q['restored']=not self.q['restoration_differences'] and self.stopped(self.last)
            assert self.q['restored'],self.q['restoration_differences']
        except BaseException:
            self.q['cleanup_error']=traceback.format_exc();self.save();raise
        finally:
            self.q['finished']=base.d.now();self.save();self.stack.close();self.stream.close()


def main():
    b=None
    try:
        b=Bench();b.run()
    except BaseException:
        if b is not None:b.q['error']=traceback.format_exc();b.save()
        raise
    finally:
        if b is not None:b.close()
    b.q['passed']=bool(b.q.get('sequence_completed') and b.q.get('restored'));b.save()
    print('CURRENT CONFIGURATION COOL/HEAT FINISHED',b.path,flush=True)


if __name__=='__main__':main()
