"""S01 relay bench: raw acquisition stimuli only; production controls untouched.

All动力负载 remain disconnected per today's confirmation. A single SWD worker
owns each active target. No fault, PID, timer, command, output or counter writes.
Normal HMI commands load/unload; every changed setting is restored on exit.
"""
import json
import math
import struct
import threading
import time
import traceback

import board_three_findings_20261203 as previous
from build_s01_ntc_20261203 import OUT, DAY, inventory

base = previous.base
base.I = OUT/'PRODUCTION/PSC330_V10.90_PRODUCTION.hex'
base.O = OUT/'PRODUCTION/PSC316_V12.63_PRODUCTION.hex'
base.DAY = previous.DAY = previous.previous.DAY = DAY
previous.previous.inventory = inventory


class RawStimulus:
    def __init__(self, bench, name):
        self.b = bench; self.name = name; self.t = bench.boards[name]
        self.indoor = name == '330'
        self.fw = bench.fw if self.indoor else bench.f316
        self.sy = self.fw.symbols
        self.n = 12 if self.indoor else 8
        self.original = list(struct.unpack('<'+'H'*self.n, self.mem('NTC_AD', self.n*2)))
        self.cal = [self.p((495 if self.indoor else 493)-i) for i in range(self.n)]
        self.table = struct.unpack('<201f', self.mem('NTCtable', 804))
        self.values = list(self.original); self.requested = {}
        self.lock = threading.RLock(); self.stop = threading.Event()
        self.release = False; self.error = None; self.last = None
        self.rows = []
        self.path = bench.path.with_name(bench.path.stem+'_'+name+'_'+str(time.time_ns())+'_原始采样.jsonl')
        self.stream = self.path.open('x', encoding='utf8', buffering=1)
        self.t.session.probe.set_clock(500000)
        self.thread = threading.Thread(target=self.worker, daemon=True)
        self.thread.start()

    def mem(self, name, size=None):
        a,n = self.sy[name]
        return self.b.mem(self.t,a,n if size is None else size)

    def p(self, address, count=1):
        data=self.b.mem(self.t,self.sy['Parameter'][0]+address*2,count*2)
        values=list(struct.unpack('<'+'h'*count,data))
        return values[0] if count==1 else values

    def temp(self, channel, tenth):
        with self.lock:
            self.requested[channel] = tenth
            if tenth == 'invalid_raw0': raw=0
            else:
                value=(tenth-self.cal[channel])/10
                j=math.floor(value)+50
                assert 0<=j<200
                fraction=value-(j-50)
                resistance=self.table[j]+fraction*(self.table[j+1]-self.table[j])
                raw=round(2.048*resistance/(5.1+resistance)/.0000625)
            self.values[channel]=raw

    def sample(self,gap):
        blocks=[(398,1),(709,2),(861,1),(1298,3)] if self.indoor else [
            (25,5),(600,28),(800,2),(1400,7),(1431,8)]
        params={str(a+i):v for a,n in blocks for i,v in enumerate(
            [self.p(a)] if n==1 else self.p(a,n))}
        row=dict(at=base.d.now(),t=time.monotonic(),name=self.name,phase=self.b.phase,
                 parameters=params,requested=dict(self.requested),stimulus_active=not self.release,
                 raw_written=list(self.values),raw_observed=list(struct.unpack('<'+'H'*self.n,self.mem('NTC_AD'))),
                 ntc=list(struct.unpack('<'+'h'*self.n,self.mem('NTC'))),
                 sensor_status=list(self.mem('SensorStatus')),output=list(self.mem('output')),
                 tick=int.from_bytes(self.mem('Systick_1ms'),'little'),stimulus_gap_s=gap)
        if not self.indoor:
            row['gpio']=base.gpio(self.t)
            row['confirm_counts']=[int.from_bytes(self.b.mem(self.t,self.sy['ErrmsCount'][0]+i*4,4),'little') for i in (19,29)]
            row['latches']=list(self.mem('ErrFlag',4))
            row['CompRunTime']=list(self.mem('CompRunTime'))
            row['CompStopTime']=list(self.mem('CompStopTime'))
        return row

    def worker(self):
        try:
            last=time.monotonic();full_at=sample_at=0;maxgap=0
            while not self.stop.is_set():
                with self.lock:
                    now=time.monotonic();maxgap=max(maxgap,now-last);last=now
                    if not self.release:
                        packed=list(struct.pack('<'+'H'*self.n,*self.values))
                        if now-full_at>=.025:
                            self.t.write_memory_block8(self.sy['ADbuffer'][0],packed)
                            self.t.write_memory_block8(self.sy['NTC_Val_Filter'][0],
                                list(struct.pack('<'+'H'*(self.n*20),*(v for v in self.values for _ in range(20)))))
                            full_at=now
                        self.t.write_memory_block8(self.sy['NTC_AD'][0],packed);self.t.flush()
                    if now>=sample_at:
                        self.last=self.sample(maxgap);self.rows.append(self.last)
                        self.stream.write(json.dumps(self.last,ensure_ascii=False,separators=(',',':'))+'\n')
                        sample_at=time.monotonic()+.2;maxgap=0
                self.stop.wait(.008)
        except BaseException:self.error=traceback.format_exc()

    def close(self):
        self.stop.set();self.thread.join(15)
        assert not self.thread.is_alive()
        self.stream.close();self.t.session.probe.set_clock(200000)


class Bench(previous.Bench):
    def __init__(self):
        self.active=None
        super().__init__()
        self.q.update(scope=__doc__,versions={'330':'10.90','316':'12.63'},s01_cases=[],raw_captures=[])
        self.save()

    def raw_hold(self,label,seconds,check=None):
        self.phase=label;self.q['phase']=label;self.save()
        start=time.monotonic();end=start+seconds
        while time.monotonic()<end:
            assert not self.active.error,self.active.error
            row=self.active.last
            if row:
                assert time.monotonic()-row['t']<3,('stale raw capture',label)
                if self.active.indoor:
                    assert row['parameters']['398']==row['parameters']['709']==0
                    # Deliberately invalid NTC may assert the Y05 alarm relay.
                    # It must never enable an equipment output while stopped.
                    assert not any(v for i,v in enumerate(row['output']) if i!=5)
            time.sleep(.06)
        rows=[r for r in self.active.rows if r['t']>=start]
        assert rows,label
        tail=[r for r in rows if r['t']>=end-min(2,seconds/2)]
        assert tail
        checks=check(rows,tail) if check else {}
        item=dict(label=label,name=self.active.name,started_t=start,ended_t=time.monotonic(),
                  count=len(rows),trace=self.active.path.name,checks=checks,
                  first=rows[0],last=rows[-1],passed=all(checks.values()))
        self.q['s01_cases'].append(item);self.save()
        print('S01 BOARD',label,'PASS' if item['passed'] else 'FAIL',checks,flush=True)
        assert item['passed'],item
        return rows

    def reset(self):
        value=0 if self.rd(524) else 1
        self.q.setdefault('normal_hmi_resets',[]).append(dict(at=base.d.now(),address=524,value=value))
        self.save();self.c.write_single_register(1,524,value)
        self.raw_hold('normal HMI fault reset propagation',14)

    def open_raw(self,name):
        assert self.active is None
        self.active=RawStimulus(self,name)
        self.q['raw_captures'].append(dict(name=name,path=self.active.path.name,
            original_raw=self.active.original,calibration=self.active.cal))
        self.save()

    def release_raw(self):
        if self.active is None:return
        self.active.release=True
        self.raw_hold('physical acquisition released',10)
        self.reset()
        self.q['raw_captures'][-1]['released']=True
        self.q['raw_captures'][-1]['physical_final']=self.active.last
        self.save();self.active.close();self.active=None

    def run_s01(self):
        self.hold('S01 stopped original baseline',3,self.no_load)
        self.open_raw('330')
        for temp in (1270,1280,1350,1450,1490):
            self.active.temp(0,temp)
            self.raw_hold(f'330 NTC0 {temp/10:g}C',4,lambda rows,tail,temp=temp:dict(
                positive_correct_temperature=all(abs(r['ntc'][0]-temp)<=2 for r in tail),
                probe_status_normal=all(r['sensor_status'][5]==0 for r in tail)))
        self.active.temp(0,'invalid_raw0')
        self.raw_hold('330 NTC0 invalid raw0',5,lambda rows,tail:dict(
            invalid_sentinel=all(r['ntc'][0]==9999 for r in tail),
            probe_status_fault=all(r['sensor_status'][5]==1 for r in tail)))
        self.release_raw()
        self.wait('330 physical inputs healthy',lambda z:z['indoor']['p']['861']==0,30)
        self.ambient_target(265);self.write(495,100);self.write(160,160);self.write(398,1)
        self.wait('S01 cooling normal startup',lambda z:z['indoor']['p']['709']==2,130)
        self.load_four('S01 initial four compressors normal preparation',0)
        for comp in (0,1):
            for name in ('外机1','外机2'):
                self.wait(f'{name} both compressors ON before exhaust{comp+1}',
                    lambda z,name=name:all(z['outdoor'][name[-1]]['gpio'][:2]),400)
                self.open_raw(name)
                self.raw_hold('original raw acquisition baseline',3,lambda rows,tail:dict(
                    both_compressors_on=all(r['gpio'][:2]==[1,1] for r in tail),
                    no_alarm=all(not any(r['parameters'][str(a)] for a in range(600,628)) for r in tail)))
                for temp,seconds in ((1200,9),(1280,5),(1350,5),(1450,5),(1490,5)):
                    self.active.temp(3+comp,temp)
                    def checks(rows,tail,temp=temp,comp=comp):
                        return dict(positive_correct_temperature=all(abs(r['ntc'][3+comp]-temp)<=2 for r in tail),
                            published_temperature_correct=all(abs(r['parameters'][str(1433+comp)]-temp)<=2 for r in tail),
                            correct_exhaust_probe_normal=all(r['sensor_status'][9+comp]==0 for r in tail),
                            high_alarm_retained=all(r['parameters'][str(602+comp)]==1 for r in tail),
                            affected_compressor_off=all(r['gpio'][comp]==0 for r in tail),
                            healthy_partner_on=all(r['gpio'][1-comp]==1 for r in rows),
                            partner_no_high_alarm=all(r['parameters'][str(603-comp)]==0 for r in rows),
                            cooling_fourway_off=all(r['gpio'][4:6]==[0,0] for r in rows))
                    self.raw_hold(f'{name} exhaust{comp+1} {temp/10:g}C',seconds,checks)
                self.active.temp(3+comp,'invalid_raw0')
                self.raw_hold(f'{name} exhaust{comp+1} invalid raw0',8,lambda rows,tail,comp=comp:dict(
                    invalid_sentinel=all(r['ntc'][3+comp]==9999 for r in tail),
                    probe_status_fault=all(r['sensor_status'][9+comp]==1 for r in tail),
                    independent_probe_alarm=all(r['parameters'][str(615+comp)]==1 for r in tail),
                    affected_compressor_off=all(r['gpio'][comp]==0 for r in tail),
                    healthy_partner_on=all(r['gpio'][1-comp]==1 for r in tail)))
                self.release_raw()
                self.wait(f'{name} original physical signals alarm recovery',lambda z,name=name:
                    not any(z['outdoor'][name[-1]]['p'][str(a)] for a in range(600,628)),45)
        self.normal_stop('S01 protection tests completed')
        self.q['sequence_completed']=True;self.save()

    def close(self):
        try:
            if self.active:self.release_raw()
        finally:
            if self.active:
                self.active.release=True
                self.active.close();self.active=None
            super().close()


def main():
    b=None
    try:
        assert json.loads((DAY/'烧录记录.json').read_text('utf8'))['passed']
        b=Bench();b.run_s01()
    except BaseException:
        if b:b.q['error']=traceback.format_exc();b.save()
        raise
    finally:
        if b:b.close()
    b.q['execution_completed']=bool(b.q.get('sequence_completed') and b.q.get('restored'))
    b.q['acceptance_status']='execution_completed_pending_independent_analysis'
    b.save()
    print('S01 BOARD SEQUENCE COMPLETED',b.path,flush=True)


if __name__=='__main__':main()
