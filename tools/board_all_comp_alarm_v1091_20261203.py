"""Repeat original V12.66 board criteria with330 alarm fix and real HMI reads."""
import json
import time
from build_all_comp_alarm_v1091_20261203 import R, OUT, DAY, inventory


def main():
    path = R/'tools/board_all_comp_latch_v1266_20261203.py'
    source = path.read_text('utf8')
    a = 'from build_all_comp_latch_v1266_20261203 import OUT, DAY, inventory'
    b = 'from build_all_comp_alarm_v1091_20261203 import OUT, DAY, inventory'
    assert a in source
    source = source.replace(a, b).replace('10.90', '10.91')
    source = source.replace("(DAY/'烧录记录.json')", "(DAY/'330恢复与最终烧录验收.json')")
    # The completed single-LP board scenario uses the identical316 image and
    # unchanged330 compressor control. Retain that evidence; repeat the failed
    # all-LP scenario and both probe scenarios against the new alarm path.
    assert source.count('        self.lp_single()') == 1
    source = source.replace('        self.lp_single()', '        # Single-LP evidence retained from the completed preceding board run.', 1)
    a = "            v['unit_fault'] = self.mem(t, self.sy['316']['UnitLevelFault'], 1)[0]"
    b = a+'''
            v['unit_fault_initial'] = v['unit_fault']
            if v['unit_latch'] and not v['unit_fault']:
                v['unit_fault_rereads'] = []
                for _ in range(4):
                    time.sleep(.001)
                    value = self.mem(t, self.sy['316']['UnitLevelFault'], 1)[0]
                    v['unit_fault_rereads'].append(dict(at=base.d.now(), value=value))
                    if value:
                        v['unit_fault'] = value
                        break'''
    assert a in source
    source = source.replace(a, b, 1)
    a = "            row['unit_fault'] = self.mem('UnitLevelFault', 1)[0]"
    b = a+'''
            row['unit_fault_initial'] = row['unit_fault']
            if row['unit_latch'] and not row['unit_fault']:
                row['unit_fault_rereads'] = []
                for _ in range(4):
                    time.sleep(.001)
                    value = self.mem('UnitLevelFault', 1)[0]
                    row['unit_fault_rereads'].append(dict(at=base.d.now(), value=value))
                    if value:
                        row['unit_fault'] = value
                        break'''
    assert a in source
    source = source.replace(a, b, 1)
    namespace = {'__name__': 'board_alarm_repeat', '__file__': str(path)}
    exec(compile(source, str(path), 'exec'), namespace)
    original = namespace['Bench']

    class Bench(original):
        def __init__(self):
            self.last_rtu_read = 0
            super().__init__()
            self.q['sample_confirmation_policy'] = 'Preserve first UnitLevelFault read; if latch1/layer0, re-read up to4 times at1ms. No RAM mutation. Original failed sample retained.'
            self.q['previous_failed_record'] = '../板测_1796287563163783900.json'
            previous = json.loads((DAY.parent/'板测_1796287563163783900.json').read_text('utf8'))
            assert len(previous['single_comp_cases']) == 1 and previous['single_comp_cases'][0]['passed']
            self.q['single_comp_cases'] = [dict(previous['single_comp_cases'][0], reused=True,
                source_record='../板测_1796287563163783900.json',
                source_versions={'330': '10.90', '316': '12.66'},
                reason='316 binary unchanged;330 change only adds live bit4 to alarm summary; failed all-LP and both probe scenarios are rerun')]
            self.save()

        def rtu_status(self):
            row = dict(at=namespace['base'].d.now(), phase=self.phase,
                status=self.c.read_holding_registers(1, 2598, 4),
                alarm=self.c.read_holding_registers(1, 861, 1)[0])
            self.q.setdefault('hmi_fault_reads', []).append(row)
            self.last_rtu_read = time.monotonic()
            return row

        def sample(self):
            z = super().sample()
            if time.monotonic()-self.last_rtu_read >= 10:
                self.rtu_status()
            return z

        def raw_hold(self, label, seconds, check=None):
            rows = super().raw_hold(label, seconds, check)
            public = self.rtu_status()
            u = int(self.active.name[-1])
            expected = bool(rows[-1]['parameters']['1501'] & 16)
            assert bool(public['status'][u-1] & 16) == expected, public
            if expected:
                assert public['alarm'] == 1, public
            self.save()
            return rows

    namespace['Bench'] = Bench
    namespace['main']()


if __name__ == '__main__': main()
