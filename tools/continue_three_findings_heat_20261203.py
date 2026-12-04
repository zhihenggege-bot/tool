"""Continue from safe stopped handoff; retain two completed cooling rounds."""
import json
import time
import traceback
from board_three_findings_20261203 import Bench, base, DAY
from test_defrost_lifecycle_arm import Firmware


class HeatingBench(Bench):
    def __init__(self,source):
        old=json.loads(source.read_text('utf8'))
        assert old.get('segment_completed')=='two_cooling_rounds'
        self.runtime_stream=None;self.last_modbus=0
        self.f316=Firmware(base.O.with_suffix('.axf'))
        self.confirmed_fault_since=None;self.extra={};self.stage_start=time.monotonic();self.fault_recheck=False
        # The base resume path carries the original settings and every prior
        # changed value, so final restoration includes the completed segment.
        base.Bench.__init__(self,resume_from=source)
        self.q['settings_all_before']=old['settings_all_before']
        self.q['ambient_offsets_before']=old['ambient_offsets_before']
        self.q['scope']='Continuation:heating30/60s fourway delays,0/30s stop hold; original cooling records retained'
        self.q['source_segment']=source.name
        self.save()

    def run(self):
        self.wait('heating original300s ambient qualification',
                  lambda z:all(v['symbols']['AmbientPermitTiming'][4] and
                    v['tick']-int.from_bytes(bytes(v['symbols']['AmbientPermitTick'][32:40]),'little')>=300000
                    for v in z['outdoor'].values()),340,healthy=False)
        self.write(398,1)
        self.wait('heating1 indoor start sequence',lambda z:z['indoor']['p']['709']==2,130)
        self.load_four('heating1 full30s fourway delay',1)
        self.runtime_mark('heating1 full loaded')
        self.demand_off('heating1',1)
        self.wait('heating1 all outdoor outputs stopped',lambda z:all(not any(v['gpio'][:6]) for v in z['outdoor'].values()),120)
        self.hold('heating1 stopped cumulative retained',20,self.no_load)
        self.runtime_mark('heating1 stopped')
        #1345 explicitly requires SysStep0, not merely compressor outputs OFF.
        self.normal_stop('heating1 before changing stopped-only1345')
        self.write(41,60);self.write(1345,30)
        self.write(161,310);self.write(495,-100)
        self.write(398,1)
        self.wait('heating2 indoor start sequence',lambda z:z['indoor']['p']['709']==2,130)
        self.load_four('heating2 full60s fourway delay hold30',1)
        self.runtime_mark('heating2 full loaded')
        self.normal_stop('heating2')
        self.hold('heating2 fully stopped cumulative retained',20,self.no_load)
        self.runtime_mark('heating2 stopped')
        self.q['sequence_completed']=True;self.save()


def main():
    source=next(p for p in DAY.glob('板测_*.json') if json.loads(p.read_text('utf8')).get('segment_completed'))
    b=None
    try:b=HeatingBench(source);b.run()
    except BaseException:
        if b is not None:b.q['error']=traceback.format_exc();b.save()
        raise
    finally:
        if b is not None:b.close()
    b.q['execution_completed']=bool(b.q.get('sequence_completed') and b.q.get('restored'))
    b.q['passed']=False;b.q['acceptance_status']='segments_completed_pending_independent_analysis';b.save()
    print('HEATING SEGMENT FINISHED; ALL ORIGINAL SETTINGS RESTORED',b.path,flush=True)


if __name__=='__main__':main()
