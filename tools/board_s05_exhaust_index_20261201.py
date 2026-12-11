"""S05-only online regression. Isolated loads; raw NTC stimulation, normal HMI reset.

No direct writes to faults, temperatures, output commands, timers or GPIO.
One316 probe at a time;330 stays in normal stopped mode1300=0.
"""
import argparse
import json
import math
import struct
import threading
import time
import traceback

import deploy_production_v1064_v1246_20261118 as d
from diagnose_manual_do_20261126 import BOARDS
from deploy_s05_exhaust_index_20261201 import DAY, IMAGE, gpio
from test_defrost_lifecycle_arm import Firmware


class Capture:
    def __init__(self, info, path):
        self.name, self.uid, target, _ = info
        self.ss = d.ConnectHelper.session_with_chosen_probe(
            unique_id=self.uid, target_override=target,
            options={'connect_mode': 'attach', 'resume_on_disconnect': True, 'frequency': 500000})
        self.ss.open()
        self.t = self.ss.target
        self.verified = d.verify(self.t, IMAGE)
        self.sy = Firmware(IMAGE.with_suffix('.axf')).symbols
        self.unit = self.p(197)
        self.cal = [self.p(493 - i) for i in range(8)]
        self.table = struct.unpack('<201f', bytes(self.t.read_memory_block8(self.sy['NTCtable'][0], 804)))
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.release = False
        self.values = {}
        self.requested = {}
        self.last = None
        self.error = None
        self.stream = path.open('x', encoding='utf-8', buffering=1)
        self.thread = threading.Thread(target=self.worker, daemon=True)
        self.thread.start()

    def p(self, address, count=1):
        raw = bytes(self.t.read_memory_block8(self.sy['Parameter'][0] + address * 2, count * 2))
        result = list(struct.unpack('<' + 'h' * count, raw))
        return result[0] if count == 1 else result

    def temp(self, changes):
        with self.lock:
            for ch, temp in changes.items():
                self.requested[ch] = temp
                if temp == 'fault':
                    self.values[ch] = 0
                    continue
                value = (temp - self.cal[ch]) / 10
                index = math.floor(value) + 50
                fraction = value - (index - 50)
                resistance = self.table[index] + fraction * (self.table[index + 1] - self.table[index])
                self.values[ch] = round(2.048 * resistance / (5.1 + resistance) / .0000625)

    def sample(self, gap):
        params = {str(a + i): v for a, n in ((25, 5), (600, 28), (800, 2),
                                            (1298, 2), (1400, 14), (1431, 8))
                  for i, v in enumerate(self.p(a, n))}
        return dict(at=d.now(), t=time.monotonic(), unit=self.unit, parameters=params,
                    requested_ntc=dict(self.requested), raw_adc=dict(self.values) if not self.release else {},
                    acquisition_stimulus_active=not self.release,
                    sensor_status=list(self.t.read_memory_block8(self.sy['SensorStatus'][0], 14)),
                    gpio=gpio(self.t), output=list(self.t.read_memory_block8(self.sy['output'][0], 8)),
                    Comp=list(self.t.read_memory_block8(self.sy['Comp'][0], 2)),
                    exhaust_confirm_counters=[self.t.read32(self.sy['ErrmsCount'][0] + 4 * i) for i in (19, 29)],
                    error_latches=list(self.t.read_memory_block8(self.sy['ErrFlag'][0], 4)),
                    observed_ntc_adc=list(struct.unpack('<8H', bytes(self.t.read_memory_block8(self.sy['NTC_AD'][0], 16)))),
                    DA=list(struct.unpack('<2H', bytes(self.t.read_memory_block8(self.sy['DA'][0], 4)))),
                    stimulus_gap_s=gap)

    def worker(self):
        try:
            last = time.monotonic()
            full_at = sample_at = 0
            maxgap = 0
            while not self.stop.is_set():
                with self.lock:
                    now = time.monotonic()
                    maxgap = max(maxgap, now - last)
                    last = now
                    if self.values and not self.release:
                        assert sorted(self.values) == list(range(8))
                        values = [self.values[i] for i in range(8)]
                        packed = list(struct.pack('<8H', *values))
                        if now - full_at >= .025:
                            self.t.write_memory_block8(self.sy['ADbuffer'][0], packed)
                            self.t.write_memory_block8(self.sy['NTC_Val_Filter'][0],
                                list(struct.pack('<160H', *(v for v in values for _ in range(20)))))
                            full_at = now
                        self.t.write_memory_block8(self.sy['NTC_AD'][0], packed)
                        self.t.flush()
                    if now >= sample_at:
                        self.last = self.sample(maxgap)
                        self.stream.write(json.dumps(self.last, separators=(',', ':')) + '\n')
                        sample_at = time.monotonic() + .2
                        maxgap = 0
                self.stop.wait(.008)
        except BaseException:
            self.error = traceback.format_exc()

    def close(self):
        self.stop.set()
        self.thread.join(15)
        self.ss.close()
        self.stream.close()


def main(units=(1, 2)):
    path = DAY / ('board_S05_' + str(time.time_ns()) + '.json')
    q = dict(started=d.now(), scope=__doc__, image_sha256=d.sha(IMAGE),
             cases=[], reset_commands=[], boards=[], passed=False, restoration_complete=False)
    c = d.client()
    active = None

    def save():
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(q, ensure_ascii=False, indent=2), 'utf-8')
        temp.replace(path)

    def stopped():
        assert c.read_holding_registers(1, 398, 1) == [0]
        assert c.read_holding_registers(1, 709, 1) == [0]
        assert c.read_holding_registers(1, 1300, 1) == [0]

    def hold(label, seconds):
        end = time.monotonic() + seconds
        rows = []
        previous = None
        while time.monotonic() < end:
            assert not active.error, active.error
            row = active.last
            if row and row['t'] != previous:
                assert time.monotonic() - row['t'] < 3, 'stale probe sample'
                assert not any(row['gpio'][i] for i in (0, 1, 2, 3, 4, 5, 7)), row['gpio']
                rows.append(row)
                previous = row['t']
            time.sleep(.06)
        stopped()
        assert rows, label
        print('S05', active.unit, label, rows[-1]['parameters']['602'],
              rows[-1]['parameters']['603'], flush=True)
        return rows

    def reset():
        value = 0 if c.read_holding_registers(1, 524, 1)[0] else 1
        q['reset_commands'].append(dict(at=d.now(), address=524, value=value))
        save()
        c.write_single_register(1, 524, value)
        hold('normal HMI reset propagated', 12)

    healthy = {0: 80, 1: 100, 2: 100, 3: 500, 4: 500, 5: 100, 6: 100, 7: 250}
    try:
        stopped()
        q['configuration_before'] = {str(a): c.read_holding_registers(1, a, 1)[0]
                                     for a in (25, 28, 29, 1237, 1298, 1300)}
        save()
        for info in BOARDS[1:]:
            active = Capture(info, path.with_name(path.stem + '_' + info[0] + '.jsonl'))
            if active.unit not in units:
                active.close()
                active = None
                continue
            q['boards'].append(dict(board=info[0], unit=active.unit, verified_bytes=active.verified))
            save()
            for comp in (0, 1):
                for condition in ('healthy_high', 'fin_fault_high', 'exhaust_fault'):
                    active.temp(healthy)
                    hold('healthy baseline', 3)
                    reset()
                    baseline = hold('baseline high alarms clear', 1)[-1]
                    assert baseline['parameters']['602'] == baseline['parameters']['603'] == 0
                    changes = {3 + comp: 1200}
                    if condition == 'fin_fault_high':
                        changes[1 + comp] = 'fault'
                    elif condition == 'exhaust_fault':
                        changes[3 + comp] = 'fault'
                    active.temp(changes)
                    samples = hold(f'system{comp + 1} {condition}', 15)
                    tail = samples[-10:]
                    expected = int(condition != 'exhaust_fault')
                    checks = dict(
                        high_alarm=all(z['parameters'][str(602 + comp)] == expected for z in tail),
                        partner_high_clear=all(z['parameters'][str(603 - comp)] == 0 for z in tail),
                        correct_exhaust_status=all(z['sensor_status'][9 + comp] == int(condition == 'exhaust_fault') for z in tail),
                        correct_fin_status=all(z['sensor_status'][7 + comp] == int(condition == 'fin_fault_high') for z in tail),
                        exhaust_temperature_valid=all(abs(z['parameters'][str(1433 + comp)] - 1200) <= 5 for z in tail) if expected else True,
                        independent_probe_alarm=all(z['parameters'][str(615 + comp)] == 1 for z in tail) if not expected else True,
                        stopped_outputs=all(not any(z['gpio'][i] for i in (0, 1, 2, 3, 4, 5, 7)) for z in samples))
                    case = dict(unit=active.unit, system=comp + 1, condition=condition,
                                checks=checks, passed=all(checks.values()), baseline=baseline,
                                first=samples[0], tail=tail)
                    q['cases'].append(case)
                    save()
                    assert case['passed'], case
            active.temp(healthy)
            hold('healthy inputs restored before reset', 3)
            reset()
            active.release = True
            physical = hold('physical NTC inputs restored', 8)[-1]
            reset()
            physical = hold('physical inputs final alarm check', 2)[-1]
            assert not any(physical['parameters'][str(a)] for a in range(600, 628)), physical['parameters']
            q['boards'][-1]['final_physical_inputs'] = physical
            q['boards'][-1]['raw_stimulus_released'] = True
            save()
            active.close()
            active = None
        q['configuration_after'] = {str(a): c.read_holding_registers(1, a, 1)[0]
                                    for a in (25, 28, 29, 1237, 1298, 1300)}
        assert q['configuration_after'] == q['configuration_before']
        q['restoration_complete'] = True
        q['passed'] = len(q['cases']) == 6 * len(units) and all(row['passed'] for row in q['cases'])
        assert q['passed']
    except BaseException:
        q['error'] = traceback.format_exc()
        save()
        raise
    finally:
        if active:
            try:
                active.release = True
                hold('failure cleanup physical input release', 8)
                reset()
                q['failure_cleanup_sample'] = active.last
            except BaseException:
                q['cleanup_error'] = traceback.format_exc()
            active.close()
        c.close()
        q['finished'] = d.now()
        save()
    print('S05 ONLINE PASS:', len(q['cases']), 'cases; stopped GPIO; physical inputs restored', path, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--units', nargs='+', type=int, choices=(1, 2), default=[1, 2])
    main(tuple(parser.parse_args().units))
