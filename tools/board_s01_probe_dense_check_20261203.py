"""Stopped isolated capture of last probe mismatch; dense single-target stimulus."""
import json
import time
import traceback
import board_s01_ntc_20261203 as original
from board_s01_cool_heat_repeat_20261203 import DAY

original.base.DAY=original.previous.DAY=original.previous.previous.DAY=original.DAY=DAY/'探头差异复核'
original.DAY.mkdir(exist_ok=True)


class Capture(original.RawStimulus):
    def sample(self,gap):
        row=super().sample(gap)
        row['sensor_fault_confirmation_count']=int.from_bytes(self.b.mem(self.t,self.sy['SensorErrCount'][0]+9*4,4),'little')
        row['sensor_fault_internal']=self.b.mem(self.t,self.sy['SensorErr'][0]+9,1)[0]
        row['reset_command']=self.p(1402)
        return row


def main():
    source=max((DAY/'故障模拟').glob('板测_*.json'))
    end=time.monotonic()+900
    while not json.loads(source.read_text('utf8')).get('finished'):
        assert time.monotonic()<end;time.sleep(2)
    assert json.loads(source.read_text('utf8')).get('restored')
    b=None
    try:
        b=original.Bench()
        b.active=Capture(b,'外机2')
        b.q['raw_captures'].append(dict(name='外机2',path=b.active.path.name,original_raw=b.active.original))
        b.save();b.active.temp(3,'invalid_raw0')
        b.raw_hold('unit2 exhaust1 invalid probe dense stopped35s',35,lambda rows,tail:dict(
            invalid_temperature=all(r['ntc'][3]==9999 for r in tail),
            invalid_sensor_status=all(r['sensor_status'][9]==1 for r in tail),
            probe_alarm_sustained=all(r['parameters']['615']==1 for r in rows if r['t']>rows[0]['t']+8),
            stopped_outputs=all(not any(r['gpio'][:6]) for r in rows)))
        b.release_raw()
        b.wait('dense probe physical input recovery no alarms',lambda z:all(not any(v['p'][str(a)] for a in range(600,628))
            for v in z['outdoor'].values()) and z['indoor']['p']['861']==0,30)
        b.q['sequence_completed']=True;b.save()
    except BaseException:
        if b:b.q['error']=traceback.format_exc();b.save()
        raise
    finally:
        if b:b.close()
    b.q['passed']=b.q.get('sequence_completed') and b.q.get('restored');b.save()
    print('DENSE STOPPED PROBE RECHECK',b.q['passed'],b.path,flush=True)


if __name__=='__main__':main()
