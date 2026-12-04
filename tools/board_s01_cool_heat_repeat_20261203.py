"""Current production S01 images: two cooling and two heating repetitions.

Existing isolated-load authorization applies. Normal HMI input only;1300=0.
All protection timings, four-way30s/hold0, fan/type and EEV settings unchanged.
"""
import json
import time
import traceback
import board_three_findings_20261203 as previous
from build_s01_ntc_20261203 import OUT,inventory,R

DAY=R/'测试证据/S01修复后冷热各两轮及故障模拟_20261203'
DAY.mkdir(exist_ok=True)
base=previous.base
base.I=OUT/'PRODUCTION/PSC330_V10.90_PRODUCTION.hex'
base.O=OUT/'PRODUCTION/PSC316_V12.63_PRODUCTION.hex'
base.DAY=previous.DAY=previous.previous.DAY=DAY
previous.previous.inventory=inventory


class Bench(previous.Bench):
    def __init__(self):
        super().__init__()
        self.q.update(scope=__doc__,versions={'330':'10.90','316':'12.63'},
                      formal_settings_unchanged={'compressor_off':120,'compressor_on':180,
                        'action_gap':30,'eev_arrival_wait':10,'fourway_start':30,'fourway_stop':0})
        assert self.rd(41)==30 and self.rd(1345)==0
        self.save()

    def run(self):
        self.hold('stopped cumulative baseline',15,self.no_load)
        self.runtime_mark('stopped baseline end')
        self.ambient_target(265);self.write(495,100);self.write(160,160);self.write(398,1)
        self.wait('cooling1 normal indoor start',lambda z:z['indoor']['p']['709']==2,130)
        self.load_four('cooling1 current configuration',0)
        self.runtime_mark('cooling1 full loaded')
        self.demand_off('cooling1',0)
        self.wait('cooling1 fans finish normal stop',lambda z:all(not any(v['gpio'][:6]) for v in z['outdoor'].values()),120)
        self.hold('cooling1 stopped cumulative retained',15,self.no_load)
        self.runtime_mark('cooling1 stopped')
        self.write(160,160);self.write(495,100)
        self.load_four('cooling2 current configuration restart',0)
        self.runtime_mark('cooling2 full loaded')
        self.normal_stop('cooling2')
        self.hold('cooling2 fully stopped cumulative retained',15,self.no_load)
        self.runtime_mark('cooling2 stopped')
        self.write(236,1);self.write(495,-100);self.write(161,310);self.ambient_target(165)
        self.wait('heating original300s ambient qualification',lambda z:all(
            v['symbols']['AmbientPermitTiming'][4] and
            v['tick']-int.from_bytes(bytes(v['symbols']['AmbientPermitTick'][32:40]),'little')>=300000
            for v in z['outdoor'].values()),340,healthy=False)
        self.write(398,1)
        self.wait('heating1 normal indoor start',lambda z:z['indoor']['p']['709']==2,130)
        self.load_four('heating1 current30s fourway hold0',1)
        self.runtime_mark('heating1 full loaded')
        self.demand_off('heating1',1)
        self.wait('heating1 all outdoor outputs stopped',lambda z:all(not any(v['gpio'][:6]) for v in z['outdoor'].values()),120)
        self.hold('heating1 stopped cumulative retained',15,self.no_load)
        self.runtime_mark('heating1 stopped')
        self.write(161,310);self.write(495,-100)
        self.load_four('heating2 current30s fourway hold0 repeated',1)
        self.runtime_mark('heating2 full loaded')
        self.normal_stop('heating2')
        self.hold('heating2 fully stopped cumulative retained',15,self.no_load)
        self.runtime_mark('heating2 stopped')
        self.q['sequence_completed']=True;self.save()


def main():
    b=None
    try:b=Bench();b.run()
    except BaseException:
        if b:b.q['error']=traceback.format_exc();b.save()
        raise
    finally:
        if b:b.close()
    b.q['execution_completed']=bool(b.q.get('sequence_completed') and b.q.get('restored'))
    b.q['acceptance_status']='sequences_finished_pending_independent_analysis';b.save()
    print('S01 TWO COOL TWO HEAT SEQUENCES COMPLETED',b.path,flush=True)


if __name__=='__main__':main()
