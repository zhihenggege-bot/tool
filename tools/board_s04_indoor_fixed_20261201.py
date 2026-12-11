"""S04 configured-invalid humidity / air-volume-pressure input,330 V10.84.

Stopped1300=0, original ADC raw stimulus only, normal HMI settings and resets.
Tests normal fault confirmation, non-vent partial-stop, vent exemption and recovery.
"""
import json
import time
import traceback

import online_safety_330_20261201 as s

s.DAY = s.ROOT / '测试证据/S02_S04修复_V1084_V1260_20261201'
s.IMAGE = s.ROOT / '.codex-tmp/s02_s04_v1084_v1260_20261201/PRODUCTION/PSC330_V10.84_PRODUCTION.hex'


class Bench(s.Bench):
    def run(self):
        self.q['scope'] = __doc__
        for a, v in {125: 1, 126: 1, 248: 1, 334: 1, 329: 3, 336: 1}.items():
            self.write(a, v)
        for ch in (1, 3):
            cfg = 1229 + 12 * ch
            for i, v in {0: 1, 1: 0, 2: 0, 3: 100, 4: 0, 5: 1000, 8: 0, 9: 0}.items():
                self.write(cfg + i, v)
        with self.lock:
            self.raw = 1676
        self.hold('valid raw voltage established', 6)
        for mode in (0, 2):
            self.write(236, mode)
            for ch, alarm, sensor in ((1, 619, 0), (3, 617, 0), (3, 617, 1)):
                self.write(133, sensor)
                cfg = 1229 + 12 * ch
                self.write(524, 0 if self.rd(524) else 1)
                healthy = self.hold('normal HMI reset and healthy input baseline', 20)
                assert healthy['sensor_status'][ch] == 0 and healthy['faults'][alarm-594] == 0
                self.write(cfg + 9, 50)
                bad = self.hold(f'custom invalid ch{ch} mode{mode} sensor{sensor}', 9)
                fault = bad['faults'][alarm-594]
                partial = int.from_bytes(bytes(bad['partial_stop']), 'little')
                checks = dict(raw_valid=bad['sensor_status'][ch] == 0,
                              below_configured_threshold=bad['AI'][ch] < 500,
                              alarm_set=fault == 1,
                              correct_mode_stop=partial == int(mode != 2))
                self.write(cfg + 9, 0)
                latched = self.hold('valid signal restored; existing latch until normal reset', 3)
                checks['alarm_latched_before_reset'] = latched['faults'][alarm-594] == 1
                self.write(524, 0 if self.rd(524) else 1)
                recovered = self.hold('normal reset clears restored channel', 20)
                checks['normal_reset_recovery'] = recovered['faults'][alarm-594] == 0
                case = dict(channel=ch, alarm_address=alarm, mode=mode,
                            airflow_sensor_selection=sensor, healthy=healthy,
                            invalid=bad, latched=latched, recovered=recovered,
                            checks=checks, passed=all(checks.values()))
                self.q['cases'].append(case)
                self.save()
                assert case['passed'], checks
        self.q['sequence_completed'] = True
        self.save()


def main():
    bench = Bench()
    try:
        bench.run()
    except BaseException:
        bench.q['error'] = traceback.format_exc()
        bench.save()
        raise
    finally:
        bench.close()
    print('S04 INDOOR PASS:6 cases, humidity and volume/pressure; restored', bench.path, flush=True)


if __name__ == '__main__':
    main()
