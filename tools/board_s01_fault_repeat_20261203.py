"""Production heating protection repeat: normal shared DI polarity and raw NTC.

No output/fault/timer writes. Isolated relays/indicators per today's authorization.
Both316 systems: HP/LP switch,compressor overload;both configured fan inputs.
Additional high exhaust and exhaust-probe failure;all original settings restored.
"""
import json
import struct
import time
import traceback
import board_s01_cool_heat_repeat_20261203 as normal
import board_s01_ntc_20261203 as ntc

DAY=normal.DAY/'故障模拟'
DAY.mkdir(exist_ok=True)
base=normal.base
base.DAY=normal.previous.DAY=normal.previous.previous.DAY=ntc.DAY=DAY


class Capture(ntc.RawStimulus):
    def sample(self,gap):
        row=super().sample(gap)
        row['parameters'].update({str(a):self.p(a) for a in (805,806,809,810)})
        # Other probes are accessed only by this worker while NTC stimulation
        # is active, preserving one sequential SWD owner and all outdoor DO.
        row['other_gpio']={name:base.gpio(t) for name,t in self.b.boards.items()
                           if name!='330' and name!=self.name}
        ti=self.b.boards['330'];si=self.b.sy['330']
        row['indoor']={str(a):self.b.words(ti,si['Parameter']+2*a,1)[0] for a in (398,709,710,861,1299,1300)}
        return row


class Bench(normal.Bench):
    def __init__(self):
        self.fault_stream=None;self.allow_fault=False;self.active=None
        super().__init__()
        self.q.update(scope=__doc__,fault_cases=[],raw_captures=[],expected_faults=True)
        self.save()

    def sample(self):
        z=super().sample()
        for name,t in self.boards.items():
            if name=='330':continue
            sy=self.sy['316'];row=z['outdoor'][name[-1]]
            row['polarity']=self.words(t,sy['Parameter']+4,8)
            for n in ('input','X_00','X_01','X_02','X_03','X_04','X_05','X_06','X_07',
                      'EnableCheckLow','LowPressDelayTimeSet','LowPressCount','SensorStatus','NTC'):
                a,w=self.f316.symbols[n];row[n]=list(self.mem(t,a,w))
        if self.fault_stream is None:
            self.fault_stream=self.path.with_name(self.path.stem+'_保护输入及DO.jsonl').open('x',encoding='utf8',buffering=1)
        self.fault_stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
        return z

    def healthy(self,z,ambient_setup=False):
        if not self.allow_fault:return super().healthy(z,ambient_setup)
        assert z['indoor']['p']['1299']==z['indoor']['p']['1300']==0

    def write(self,a,v):
        if 2<=a<=9:
            assert v in (0,1)
            old=self.rd(a)
            if old==v:return
            self.changed.setdefault(a,old)
            row=dict(at=base.d.now(),t=time.monotonic(),address=a,before=old,value=v)
            self.q['writes'].append(row);self.save();self.c.write_single_register(1,a,v)
            assert self.rd(a)==v
            row['verified']=True;self.save()
        else:super().write(a,v)

    def reset(self):
        value=1-self.rd(524)
        self.q.setdefault('normal_resets',[]).append(dict(at=base.d.now(),address=524,value=value));self.save()
        self.c.write_single_register(1,524,value)

    def all_healthy(self,z):
        return z['indoor']['p']['861']==0 and not any(v['p'][str(a)] for v in z['outdoor'].values() for a in range(600,628))

    def prepare(self,label,low=False):
        self.allow_fault=False
        self.wait(label+' healthy four compressors reloaded with original minimumOFF120',
                  lambda z:all(v['gpio'][:2]==[1,1] and v['gpio'][4:6]==[1,1] for v in z['outdoor'].values())
                    and self.all_healthy(z),650)
        if low:
            self.wait(label+' existing low-pressure startup gates satisfied',lambda z:all(
                int.from_bytes(bytes(v['symbols']['CompRunTime'][4*c:4*c+4]),'little')>
                int.from_bytes(bytes(v['LowPressDelayTimeSet']),'little') and
                int.from_bytes(bytes(v['EnableCheckLow'][4*c:4*c+4]),'little')!=0
                for v in z['outdoor'].values() for c in (0,1)),300)
        return self.hold(label+' stable healthy baseline',3,self.loaded)['last']

    def polarity_case(self,label,ch,alarm,comp=None):
        before=self.prepare(label,low=ch in (1,3))
        original=self.rd(2+ch)
        assert all(v['polarity'][ch]==original and v['X_'+f'{ch:02}']==[0] for v in before['outdoor'].values())
        self.allow_fault=True;began=time.monotonic();self.write(2+ch,1-original)
        first=self.wait(label+' alarm and affected actual GPIO off',lambda z:all(
            v['p'][str(alarm)]==1 and
            (not any(v['gpio'][:2]+v['gpio'][4:6]) if comp is None else
             v['gpio'][comp]==v['gpio'][comp+4]==0 and v['gpio'][1-comp]==v['gpio'][5-comp]==1)
            for v in z['outdoor'].values()),35,healthy=False)
        reset_active=not getattr(self,'skip_active_reset_for_low',False) or ch not in (1,3)
        if reset_active:self.reset()
        self.hold(label+' fault retained and EEV closes',32)
        final=self.last
        checks=dict(both_alarm=all(v['p'][str(alarm)]==1 for v in final['outdoor'].values()),
            input_active_protection_held=all(v['p'][str(alarm)]==1
                and (not any(v['gpio'][:2]) if comp is None else v['gpio'][comp]==0)
                for v in final['outdoor'].values()),
            normal_profile=final['indoor']['p']['1299']==final['indoor']['p']['1300']==0,
            faulted_outputs_off=all(not any(v['gpio'][:2]+v['gpio'][4:6]) if comp is None else
                v['gpio'][comp]==v['gpio'][comp+4]==0 for v in final['outdoor'].values()),
            healthy_partner_held=comp is None or all(v['gpio'][1-comp]==v['gpio'][5-comp]==1 for v in final['outdoor'].values()),
            affected_eev_closed=all(v['p'][str(809+c)]==0 and v['p'][str(805+c)]==0
                for v in final['outdoor'].values() for c in ((0,1) if comp is None else (comp,))))
        case=dict(label=label,channel=f'X{ch:02}',alarm=alarm,affected_comp=None if comp is None else comp+1,
            reset_while_active_tested=reset_active,
            stimulus_at_t=began,baseline=before,first_fault=first,sustained=final,checks=checks,passed=all(checks.values()))
        self.q['fault_cases'].append(case);self.save()
        assert case['passed'],case
        self.write(2+ch,original)
        self.wait(label+' normal input polarity restored',lambda z:all(v['polarity'][ch]==original and
            v['X_'+f'{ch:02}']==[0] for v in z['outdoor'].values()),30,healthy=False)
        self.reset()
        recovered=self.wait(label+' fault cleared after input recovery and normal reset',self.all_healthy,45,healthy=False)
        case['recovered']=recovered;case['recovery_passed']=True;self.save()
        print('FAULT GROUP PASS',label,'both boards',flush=True)

    def raw_hold(self,label,seconds,check=None):
        # Reuse the continuously logged raw-input acceptance; it never calls
        # normal sample() concurrently with the SWD stimulus worker.
        self.q.setdefault('s01_cases',[])
        return ntc.Bench.raw_hold(self,label,seconds,check)

    def raw_case(self,name,comp,value,alarm,label):
        self.prepare(label);self.allow_fault=True
        self.active=Capture(self,name)
        self.q['raw_captures'].append(dict(name=name,path=self.active.path.name,original_raw=self.active.original))
        self.active.temp(3+comp,value)
        rows=self.raw_hold(label,35,lambda rows,tail:dict(
            expected_alarm=all(r['parameters'][str(alarm)]==1 for r in tail),
            affected_comp_and_valve_off=all(r['gpio'][comp]==r['gpio'][4+comp]==0 for r in tail),
            partner_comp_and_valve_held=all(r['gpio'][1-comp]==r['gpio'][5-comp]==1 for r in tail),
            affected_eev_closed=all(r['parameters'][str(805+comp)]==r['parameters'][str(809+comp)]==0 for r in tail),
            expected_temperature=all((r['ntc'][3+comp]==9999 if value=='invalid_raw0' else abs(r['ntc'][3+comp]-value)<=2) for r in tail),
            normal_mode=all(r['indoor']['1299']==r['indoor']['1300']==0 for r in tail)))
        case=dict(label=label,name=name,system=comp+1,alarm=alarm,trace=self.active.path.name,
                  passed=self.q['s01_cases'][-1]['passed'],checks=self.q['s01_cases'][-1]['checks'])
        self.q['fault_cases'].append(case);self.save()
        self.release_raw()
        self.reset()
        case['recovered']=self.wait(label+' physical input recovered and alarm cleared',self.all_healthy,45,healthy=False)
        case['recovery_passed']=True;self.save()

    def release_raw(self):
        if self.active:
            self.active.release=True
            try:self.raw_hold('fault input released to physical sampling',10)
            finally:
                self.q['raw_captures'][-1]['released']=True
                self.active.close();self.active=None;self.save()

    def run_faults(self):
        self.write(236,1);self.write(495,-100);self.write(161,310);self.ambient_target(165)
        self.wait('fault test original heating300s ambient qualification',lambda z:all(
            v['symbols']['AmbientPermitTiming'][4] and v['tick']-
            int.from_bytes(bytes(v['symbols']['AmbientPermitTick'][32:40]),'little')>=300000
            for v in z['outdoor'].values()),340,healthy=False)
        self.write(398,1)
        for label,ch,alarm,comp in [
            ('HP1 mechanical high pressure',0,606,0),('HP2 mechanical high pressure',2,607,1),
            ('LP1 low pressure existing5s confirmation',1,600,0),('LP2 low pressure existing5s confirmation',3,601,1),
            ('OL1 compressor overload',6,626,0),('OL2 compressor overload',7,627,1),
            ('FAN1 overload',4,621,None),('FAN2 overload',5,622,None)]:
            self.polarity_case(label,ch,alarm,comp)
        self.raw_case('外机1',0,1350,602,'unit1 system1 exhaust135C protection')
        self.raw_case('外机1',1,'invalid_raw0',616,'unit1 system2 exhaust probe failure')
        self.raw_case('外机2',0,'invalid_raw0',615,'unit2 system1 exhaust probe failure')
        self.allow_fault=False
        self.wait('all protection tests fault clear',self.all_healthy,45)
        self.normal_stop('all deliberate protection tests complete')
        self.q['sequence_completed']=True;self.save()

    def close(self):
        try:
            if self.active:self.release_raw()
            # Restore any active shared polarity even after an assertion, before
            # waiting for ordinary shutdown and normal fault-reset propagation.
            self.allow_fault=True
            for a in range(2,10):
                if a in self.changed:self.write(a,self.changed[a])
            self.reset()
            self.wait('cleanup deliberate alarms cleared',self.all_healthy,45,healthy=False)
        finally:
            try:super().close()
            finally:
                if self.fault_stream:self.fault_stream.close()


def main():
    b=None
    try:b=Bench();b.run_faults()
    except BaseException:
        if b:b.q['error']=traceback.format_exc();b.save()
        raise
    finally:
        if b:b.close()
    b.q['execution_completed']=bool(b.q.get('sequence_completed') and b.q.get('restored'))
    b.q['acceptance_status']='faults_finished_pending_independent_analysis';b.save()
    print('S01 FAULT GROUPS FINISHED',b.path,flush=True)


if __name__=='__main__':main()
