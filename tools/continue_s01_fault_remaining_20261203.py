"""Retain failed active-LP-reset case; finish remaining protections independently."""
import json
import time
import traceback
import board_s01_fault_repeat_20261203 as previous


class Bench(previous.Bench):
    def __init__(self,source):
        self.skip_active_reset_for_low=True
        super().__init__()
        self.q['prior_fault_segment']=source.name
        self.q['known_failure_retained']='低压输入仍故障时正常复位会清报警；另存失败记录，不整改固件。后续低压先验证不复位时保持，再恢复输入后复位。'
        self.save()

    def run_remaining(self):
        self.write(236,1);self.write(495,-100);self.write(161,310);self.ambient_target(165)
        self.wait('remaining fault test original heating300s qualification',lambda z:all(
            v['symbols']['AmbientPermitTiming'][4] and v['tick']-
            int.from_bytes(bytes(v['symbols']['AmbientPermitTick'][32:40]),'little')>=300000
            for v in z['outdoor'].values()),340,healthy=False)
        self.write(398,1)
        for label,ch,alarm,comp in [
            ('LP1 low pressure without active reset',1,600,0),('LP2 low pressure without active reset',3,601,1),
            ('OL1 compressor overload',6,626,0),('OL2 compressor overload',7,627,1),
            ('FAN1 overload',4,621,None),('FAN2 overload',5,622,None)]:
            self.polarity_case(label,ch,alarm,comp)
        self.raw_case('外机1',0,1350,602,'unit1 system1 exhaust135C protection')
        self.raw_case('外机1',1,'invalid_raw0',616,'unit1 system2 exhaust probe failure')
        self.raw_case('外机2',0,'invalid_raw0',615,'unit2 system1 exhaust probe failure')
        self.allow_fault=False
        self.wait('remaining tests deliberate faults all cleared',self.all_healthy,45)
        self.normal_stop('remaining protection cases completed')
        self.q['sequence_completed']=True;self.save()


def main():
    source=next(p for p in previous.DAY.glob('板测_*.json') if
        any(not r['passed'] for r in json.loads(p.read_text('utf8')).get('fault_cases',[])))
    end=time.monotonic()+900
    while not json.loads(source.read_text('utf8')).get('finished'):
        assert time.monotonic()<end,'prior test cleanup did not finish'
        time.sleep(2)
    old=json.loads(source.read_text('utf8'));assert old.get('restored') and not old.get('cleanup_error')
    b=None
    try:b=Bench(source);b.run_remaining()
    except BaseException:
        if b:b.q['error']=traceback.format_exc();b.save()
        raise
    finally:
        if b:b.close()
    b.q['execution_completed']=bool(b.q.get('sequence_completed') and b.q.get('restored'))
    b.q['acceptance_status']='remaining_tests_finished_known_failure_retained';b.save()
    print('REMAINING FAULT TESTS COMPLETED; ACTIVE LOW-PRESSURE RESET FAILURE RETAINED',b.path,flush=True)


if __name__=='__main__':main()
