"""Four relay-bench exhaust channels: hot/invalid reset rejected; cool reset needed."""
import json
import time
import traceback
import board_lp_reset_v1264_20261203 as previous
from build_exhaust_reset_v1265_20261203 import OUT,DAY,inventory

base=previous.base
for m in (previous,previous.previous,previous.prior,previous.prior.normal,
          previous.prior.normal.previous,previous.prior.normal.previous.previous,previous.ntc,base):m.DAY=DAY
base.I=OUT/'PRODUCTION/PSC330_V10.90_PRODUCTION.hex'
base.O=OUT/'PRODUCTION/PSC316_V12.65_PRODUCTION.hex'
previous.prior.normal.previous.previous.inventory=inventory


class Bench(previous.Bench):
    def __init__(self):
        super().__init__();self.q.update(scope=__doc__,versions={'330':'10.90','316':'12.65'},exhaust_cases=[]);self.save()

    def exhaust_case(self,name,c):
        label=f'{name} exhaust{c+1} manual reset'
        self.prepare(label);self.allow_fault=True
        self.active=previous.ContinuousCapture(self,name)
        self.q['raw_captures'].append(dict(name=name,path=self.active.path.name,original_raw=self.active.original))
        threshold=self.active.p(28);recovery=self.active.p(29)
        assert 1000<=threshold<=1300 and recovery<threshold and recovery>=600,(threshold,recovery)
        hot=1350;mid=(threshold+recovery)//2;cool=recovery-50
        case=dict(label=label,name=name,system=c+1,alarm=602+c,probe_alarm=615+c,
            threshold=threshold,recovery=recovery,hot=hot,mid=mid,cool=cool,trace=self.active.path.name,
            stages=[],resets=[])
        def check(rows,tail,alarm=1,ntc=None,invalid=False):
            r=dict(high_alarm_retained_or_cleared=all(z['parameters'][str(602+c)]==alarm for z in tail),
                healthy_partner_comp_fourway_held=all(z['gpio'][1-c]==z['gpio'][5-c]==1 for z in rows),
                untouched_outdoor_held=all(all(g[:2]+g[4:6]) for z in rows for g in z['other_gpio'].values()),
                production=all(z['indoor']['1299']==z['indoor']['1300']==0 for z in rows),
                refresh_gap_under50ms=max(z['max_feed_gap_s'] for z in rows)<.05)
            if alarm:r['affected_comp_fourway_off']=all(z['gpio'][c]==z['gpio'][c+4]==0 for z in tail)
            if ntc is not None:r['correct_temperature']=all(abs(z['ntc'][3+c]-ntc)<=2 and z['sensor_status'][9+c]==0 for z in tail)
            if invalid:
                r['invalid_probe']=all(z['ntc'][3+c]==9999 and z['sensor_status'][9+c]==1 for z in tail)
                r['independent_probe_alarm']=all(z['parameters'][str(615+c)]==1 for z in tail)
            return r
        def hold(stage,seconds,**kw):
            rows=self.raw_hold(label+' '+stage,seconds,lambda rows,tail:check(rows,tail,**kw))
            case['stages'].append(dict(stage=stage,seconds=seconds,started_t=rows[0]['t'],ended_t=rows[-1]['t'],
                checks=self.q['s01_cases'][-1]['checks'],first=rows[0],last=rows[-1]));self.save()
            return rows
        def reset(stage):
            self.reset();case['resets'].append(dict(stage=stage,**self.q['normal_resets'][-1]));self.save()
        self.active.temp(3+c,hot);hold('135C high-temperature trip',9,ntc=hot)
        reset('hot');hold('hot reset rejected',14,ntc=hot)
        self.active.temp(3+c,mid);hold('between trip and recovery retained',4,ntc=mid)
        reset('above_recovery');hold('reset above recovery rejected',14,ntc=mid)
        self.active.temp(3+c,'invalid_raw0');hold('probe invalid high alarm retained',8,invalid=True)
        reset('invalid_probe');hold('invalid probe reset rejected',14,invalid=True)
        self.active.temp(3+c,cool)
        rows=hold('below recovery125s without reset',125,ntc=cool)
        assert all(z['parameters'][str(602+c)]==1 and z['gpio'][c]==z['gpio'][4+c]==0 for z in rows)
        assert all(z['eev'][c]==z['eev'][4+c]==0 and z['parameters'][str(615+c)]==0 for z in rows[-2:])
        reset('valid_cooled');hold('valid cooled manual reset accepted',14,ntc=cool,alarm=0)
        case['passed']=True;self.q['exhaust_cases'].append(case);self.save()
        self.release_raw()
        self.wait(label+' physical input restored no alarms',self.all_healthy,45,healthy=False)
        case['reloaded']=self.prepare(label+' recovery restart');self.save()
        print('EXHAUST MANUAL RESET BOARD PASS',name,c+1,flush=True)

    def run(self):
        self.start_heat()
        for c in (0,1):
            for name in ('外机1','外机2'):self.exhaust_case(name,c)
        self.q['sequence_completed']=True;self.save()


def main():
    assert json.loads((DAY/'烧录记录.json').read_text('utf8'))['passed']
    b=None
    try:b=Bench();print('EXHAUST MANUAL RESET BOARD START',b.path,flush=True);b.run()
    except BaseException:
        if b:b.q['error']=traceback.format_exc();b.save()
        raise
    finally:
        if b:b.close()
    print('FOUR EXHAUST CASES FINISHED',b.path,flush=True)


if __name__=='__main__':main()
