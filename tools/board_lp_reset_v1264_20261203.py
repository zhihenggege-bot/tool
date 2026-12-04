"""Both316/two LP systems: reset-active hold>120s and valid recovery.

Production1300=0, original120/180/30 and EEV10/fourway30 preserved.
Also correct NTC simulation feed gaps; no output/fault/counter forcing.
"""
import json
import struct
import time
import traceback
import reproduce_two_protection_findings_20261203 as previous
from build_lp_reset_v1264_20261203 import OUT,DAY,inventory

prior=previous.prior;ntc=previous.ntc;base=previous.base
for m in (previous,prior,prior.normal,prior.normal.previous,prior.normal.previous.previous,ntc,base):m.DAY=DAY
base.I=OUT/'PRODUCTION/PSC330_V10.90_PRODUCTION.hex'
base.O=OUT/'PRODUCTION/PSC316_V12.64_PRODUCTION.hex'
prior.normal.previous.previous.inventory=inventory


class ContinuousCapture(ntc.RawStimulus):
    """Interleave acquisition refresh with EVERY telemetry read, one SWD owner."""
    def __init__(self,b,name):
        self.feeding=False;self.last_feed=None;self.max_feed_gap=0;self.feed_count=0
        super().__init__(b,name)
        assert self.sy['ADbuffer'][0]+16==self.sy['NTC_Val_Filter'][0]
        assert self.sy['NTC_Val_Filter'][0]+320==self.sy['NTC_AD'][0]

    def feed(self):
        if self.release or not hasattr(self,'values'):return
        now=time.monotonic()
        if self.last_feed is not None:self.max_feed_gap=max(self.max_feed_gap,now-self.last_feed)
        payload=struct.pack('<176H',*(list(self.values)+[v for v in self.values for _ in range(20)]+list(self.values)))
        self.t.write_memory_block32(self.sy['ADbuffer'][0],list(struct.unpack('<88I',payload)))
        self.t.flush();self.last_feed=now;self.feed_count+=1

    def mem(self,name,size=None):
        if self.feeding:self.feed()
        v=super().mem(name,size)
        if self.feeding:self.feed()
        return v

    def p(self,a,count=1):
        if self.feeding:self.feed()
        v=super().p(a,count)
        if self.feeding:self.feed()
        return v

    def sample(self,gap):
        self.feeding=True
        try:
            r=super().sample(gap)
            self.feed();r['sensor_fault_count']=int.from_bytes(self.b.mem(self.t,self.sy['SensorErrCount'][0]+36,4),'little')
            self.feed();r['sensor_fault_internal']=self.b.mem(self.t,self.sy['SensorErr'][0]+9,1)[0]
            r['eev']=self.p(805,6)
            self.feed();r['other_gpio']={}
            for name,t in self.b.boards.items():
                if name in ('330',self.name):continue
                r['other_gpio'][name]=base.gpio(t);self.feed()
            ti=self.b.boards['330'];si=self.b.sy['330']
            r['indoor']={}
            for a in (398,709,710,861,1299,1300):
                r['indoor'][str(a)]=self.b.words(ti,si['Parameter']+2*a,1)[0];self.feed()
            r.update(full_acquisition_refreshes=self.feed_count,max_feed_gap_s=self.max_feed_gap)
            return r
        finally:self.feeding=False

    def worker(self):
        try:
            sample_at=0;last=time.monotonic();maxgap=0
            while not self.stop.is_set():
                with self.lock:
                    now=time.monotonic();maxgap=max(maxgap,now-last);last=now
                    self.feed()
                    if now>=sample_at:
                        self.last=self.sample(maxgap);self.rows.append(self.last)
                        self.stream.write(json.dumps(self.last,ensure_ascii=False,separators=(',',':'))+'\n')
                        sample_at=time.monotonic()+.2;maxgap=0
                self.stop.wait(.004)
        except BaseException:self.error=traceback.format_exc()


class Bench(previous.Bench):
    def __init__(self):
        super().__init__();self.q.update(scope=__doc__,versions={'330':'10.90','316':'12.64'},lp_cases=[],probe_cases=[]);self.save()

    def lp_case(self,ch,c):
        label=f'LP{c+1} V12.64 both boards'
        before=self.prepare(label,low=True);old=self.rd(ch+2)
        self.allow_fault=True;self.write(ch+2,1-old)
        alarm=self.wait(label+' normal5s alarm and affected GPIO off',lambda z:all(
            v['p'][str(600+c)]==1 and v['gpio'][c]==v['gpio'][c+4]==0 and
            v['gpio'][1-c]==v['gpio'][5-c]==1 and v[f'X_{ch:02}']==[1]
            for v in z['outdoor'].values()),35,healthy=False)
        case=dict(label=label,channel=ch,system=c+1,before=before,alarm=alarm,resets=[])
        def retained(z):
            for u,v in z['outdoor'].items():
                assert v[f'X_{ch:02}']==[1] and v['p'][str(600+c)]==1,('active fault not retained',u,z)
                assert v['gpio'][c]==v['gpio'][c+4]==0 and v['gpio'][1-c]==v['gpio'][5-c]==1,('GPIO protection/partner',u,z)
        began=time.monotonic()
        for i,seconds in enumerate((50,50,50)):
            self.reset();case['resets'].append(self.q['normal_resets'][-1])
            self.hold(label+f' active reset{i+1} protection retained',seconds,retained)
        case['protected_after_resets']=self.last;case['hold_s']=time.monotonic()-began
        assert case['hold_s']>=150
        assert self.last['indoor']['p']['861']==1
        for v in self.last['outdoor'].values():assert v['p'][str(805+c)]==v['p'][str(809+c)]==0
        self.write(ch+2,old)
        self.wait(label+' normal low input restored',lambda z:all(v[f'X_{ch:02}']==[0] for v in z['outdoor'].values()),30,healthy=False)
        # Confirm original automatic fault recovery BEFORE sending a reset.
        case['automatic_recovery']=self.wait(label+' original automatic recovery after valid input',self.all_healthy,45,healthy=False)
        self.reset()
        self.allow_fault=False
        case['reloaded']=self.prepare(label+' normal restart after recovery',low=True)
        case['passed']=True;self.q['lp_cases'].append(case);self.save()
        print('V12.64 LP CASE PASS BOTH BOARDS',c+1,'active hold',case['hold_s'],flush=True)

    def continuous_probe(self):
        self.prepare('continuous exhaust probe test');self.allow_fault=True
        self.active=ContinuousCapture(self,'外机2')
        self.q['raw_captures'].append(dict(name='外机2',path=self.active.path.name,original_raw=self.active.original))
        self.active.temp(3,'invalid_raw0')
        def check(rows,tail):
            after=[r for r in rows if r['t']>rows[0]['t']+8]
            return dict(alarm_continuously_held_after_confirmation=all(r['parameters']['615']==1 for r in after),
                invalid_temperature_and_status=all(r['ntc'][3]==9999 and r['sensor_status'][9]==1 for r in after),
                affected_comp_and_fourway_stayed_off=all(r['gpio'][0]==r['gpio'][4]==0 for r in after),
                healthy_partner_stayed_on=all(r['gpio'][1]==r['gpio'][5]==1 for r in rows),
                full_filter_refresh_gap_under50ms=max(r['max_feed_gap_s'] for r in rows)<.05,
                production_mode=all(r['indoor']['1300']==r['indoor']['1299']==0 for r in rows))
        rows=self.raw_hold('continuous invalid exhaust probe140s without reset',140,check)
        self.q['probe_cases'].append(dict(label='corrected continuous injection',trace=self.active.path.name,
            passed=self.q['s01_cases'][-1]['passed'],checks=self.q['s01_cases'][-1]['checks'],
            max_feed_gap_s=max(r['max_feed_gap_s'] for r in rows),last=rows[-1]));self.save()
        self.release_raw()
        self.wait('exhaust physical input recovered automatic probe alarm clear',self.all_healthy,45,healthy=False)

    def run(self):
        self.start_heat()
        self.lp_case(1,0);self.lp_case(3,1)
        self.continuous_probe()
        self.q['sequence_completed']=True;self.save()


def main():
    assert json.loads((DAY/'烧录记录.json').read_text('utf8'))['passed']
    b=None
    try:b=Bench();print('LP RESET BOARD START',b.path,flush=True);b.run()
    except BaseException:
        if b:b.q['error']=traceback.format_exc();b.save()
        raise
    finally:
        if b:b.close()
    print('LP RESET AND CONTINUOUS PROBE BOARD FINISHED',b.path,flush=True)


if __name__=='__main__':main()
