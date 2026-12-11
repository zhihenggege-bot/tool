"""S02/S04 fixed production tests, normal330->316 gateway and physical input signals.

Only HMI configuration/commands are written. No fault/output/timer/SWD-input forcing.
Power loads confirmed isolated today. S06 is deliberately excluded.
"""
import argparse
import json
import time
import traceback

import online_safety_outdoor_20261201 as s
from safety_serial_capture_20261201 import SerialBoard

ROOT = s.ROOT
DAY = ROOT / '测试证据/S02_S04修复_V1084_V1260_20261201'
s.DAY = DAY
s.IMAGES = ROOT / '.codex-tmp/s02_s04_v1084_v1260_20261201/PRODUCTION'
s.IMAGE_NAMES = {'330': 'PSC330_V10.84_PRODUCTION', '316': 'PSC316_V12.60_PRODUCTION'}
s.RemoteBoard = SerialBoard


class Bench(s.Bench):
    def __init__(self, action):
        super().__init__(action + '_REAL')
        self.q['scope'] = __doc__
        self.q['firmware'] = {'330': '10.84', '316': '12.60'}
        self.save()

    def close(self):
        """Normal stop/restoration must finish even if SWD capture fails."""
        try:
            if self.c:
                self.c.write_single_register(1, 398, 0)
                deadline = time.monotonic() + 650
                notice = 0
                while True:
                    try:
                        self.sample()
                    except BaseException as ex:
                        self.q.setdefault('cleanup_capture_errors', []).append(dict(at=s.d.now(), error=str(ex)))
                    step = self.rd(709)
                    states = self.c.read_holding_registers(1, 1555, 2) + self.c.read_holding_registers(1, 1625, 2)
                    if step == 0 and not any(states):
                        break
                    assert time.monotonic() < deadline, ('normal stop timeout', step, states)
                    if time.monotonic() - notice > 25:
                        print('NORMAL STOP', s.d.now(), step, states, flush=True)
                        notice = time.monotonic()
                    time.sleep(.4)
                for address, value in reversed(list(self.changed.items())):
                    if address == 398 or self.rd(address) == value:
                        continue
                    for attempt in range(5):
                        try:
                            self.c.write_single_register(1, address, value)
                            if self.rd(address) == value:
                                break
                        except Exception:
                            if attempt == 4:
                                raise
                        time.sleep(.2)
                    assert self.rd(address) == value, address
                self.q['restoration_differences'] = {str(a): [v, self.rd(a)] for a, v in self.changed.items()
                                                    if a != 398 and self.rd(a) != v}
                self.q['restored'] = not self.q['restoration_differences']
                try:
                    self.hold('restored configuration and stopped outputs', 10)
                except BaseException:
                    self.q['final_capture_error'] = traceback.format_exc()
                self.save()
        except BaseException:
            self.q['cleanup_error'] = traceback.format_exc()
            raise
        finally:
            for board in self.boards.values():
                try:
                    board.close()
                except Exception:
                    pass
            if self.c:
                self.c.close()
            self.q['finished'] = s.d.now()
            self.save()

    def s04_fixed(self):
        self.heat_setup()
        for unit in (1, 2):
            for comp in (0, 1):
                channel = 2 + comp
                address = 2680 + (unit - 1) * 49 + 12 * channel + 9
                local = 302 + 12 * channel + 9
                baseline = self.hold(f'S04 unit{unit} system{comp+1} valid baseline', 2)
                assert baseline[unit]['gpio'][comp] == 1
                raw = baseline[unit]['AI'][channel]
                assert baseline[unit]['sensor_status'][channel] == 0 and 0 < raw < 1800
                threshold = raw + 200
                other_running = {(u, c) for u in (1, 2) for c in (0, 1)
                                 if baseline[u]['gpio'][c] and (u, c) != (unit, comp)}
                self.write(address, threshold)
                self.wait('custom invalid threshold received', lambda z: self.boards[unit].p(local) == threshold, 40)
                bad = self.wait('custom-invalid LP alarm and corresponding physical output OFF',
                    lambda z: z[unit]['parameters'][str(610+comp)] == 1
                              and z[unit]['gpio'][comp] == 0, 18)
                sustained = self.hold('S04 alarm sustained, invalid derived temperature rejected', 4)
                row = sustained[unit]
                checks = dict(raw_acquisition_still_valid=row['sensor_status'][channel] == 0,
                              custom_invalid=row['AI'][channel] < threshold,
                              pressure_invalid=row['parameters'][str(1444+2*comp)] == 9999,
                              derived_temperature_invalid=row['parameters'][str(527+comp)] == 9999,
                              probe_alarm=row['parameters'][str(610+comp)] == 1,
                              affected_output_stopped=row['gpio'][comp] == 0,
                              other_running_outputs_held=all(sustained[u]['gpio'][c] == 1 for u, c in other_running))
                case = dict(item='S04', unit=unit, system=comp+1, threshold=threshold,
                            baseline=baseline[unit], first_fault=bad[unit], invalid=row,
                            checks=checks, passed=all(checks.values()))
                self.q['cases'].append(case)
                self.save()
                assert case['passed'], checks
                self.write(address, self.changed[address])
                recovered = self.wait('S04 original threshold recovered and probe alarm clears',
                    lambda z: self.boards[unit].p(local) == s.signed(self.changed[address])
                        and z[unit]['parameters'][str(610+comp)] == 0
                        and z[unit]['parameters'][str(1444+2*comp)] != 9999, 40)
                case['recovery'] = recovered[unit]
                self.save()
        self.wait('S04 all four reload with normal minimumOFF protection',
                  lambda z: all(all(z[u]['gpio'][:2]) for u in (1, 2)), 650)
        self.s04_indoor_loaded()
        self.q['sequence_completed'] = True
        self.save()

    def s04_indoor_loaded(self):
        # Add a running330 humidity-fault chain check, after outdoor cases recover.
        self.write(248, 1)
        self.write(334, 1)
        self.hold('room humidity input required with healthy physical signal', 8)
        self.reset()
        baseline = self.wait('four running outputs past normal minimumRUN before indoor protection test',
            lambda z: all(all(z[u]['gpio'][:2]) and
                all(int.from_bytes(bytes(z[u]['symbols']['CompRunTime']['bytes'][4*c:4*c+4]), 'little') >= 185
                    for c in (0, 1)) for u in (1, 2)), 450)
        raw = baseline[0]['AI'][1]
        assert baseline[0]['sensor_status'][1] == 0 and raw < 1900
        threshold = raw // 10 + 10
        address = 1229 + 12 + 9
        self.write(address, threshold)
        bad = self.wait('indoor humidity custom-invalid619 and partial-stop1',
            lambda z: z[0]['parameters']['619'] == 1 and
                any(z[0]['symbols']['IndoorSensorPartialStopFlag']['bytes']), 20)
        stopped = self.wait('indoor protection withdraws all outdoor compressor outputs',
            lambda z: all(not any(z[u]['gpio'][:2]) for u in (1, 2)), 60)
        checks = dict(raw_adc_normal=stopped[0]['sensor_status'][1] == 0,
                      below_custom_threshold=stopped[0]['AI'][1] < threshold * 10,
                      humidity_alarm=stopped[0]['parameters']['619'] == 1,
                      partial_stop=any(stopped[0]['symbols']['IndoorSensorPartialStopFlag']['bytes']),
                      four_compressor_outputs_off=all(not any(stopped[u]['gpio'][:2]) for u in (1, 2)),
                      supply_fan_retained=stopped[0]['output'][3] == 1)
        case = dict(item='S04_indoor_loaded', channel=1, threshold=threshold,
                    baseline=baseline, first_alarm=bad, stopped=stopped,
                    checks=checks, passed=all(checks.values()))
        self.q['cases'].append(case)
        self.save()
        assert case['passed'], checks
        self.write(398, 0)
        self.write(address, self.changed[address])
        self.reset()
        self.wait('indoor humidity fault recovered after normal reset',
            lambda z: z[0]['parameters']['619'] == 0, 30)

    def s02_fixed(self):
        self.heat_setup()
        self.write(42, 120)
        # Give the existing running compressor enough defrost duration for boundary checks.
        self.write(1398, 4)
        self.write(1399, 4)
        self.hold('minimumOFF120 and defrost durations propagated', 15)
        for comp in (1, 0):
            unit = 1
            disable = 1833 + comp
            self.write(disable, 1)
            stopped = self.wait('S02 target actual GPIO OFF; partner still running',
                                lambda z: z[unit]['gpio'][comp] == 0 and z[unit]['gpio'][1-comp] == 1, 50)
            stop_t = stopped[unit]['t']
            self.hold('S02 actual OFF held5seconds', 5)
            self.write(disable, 0)
            self.wait('S02 target enabled again', lambda z: self.boards[unit].p(168+comp) == 0, 40)
            command = 1323 + (1-comp)
            self.command(command, 1)
            self.wait('S02 active defrost phase', lambda z: self.state(z, unit) == 1, 40)
            pre = []
            while time.monotonic() - stop_t < 118.5:
                z = self.sample()
                elapsed = z[unit]['t'] - stop_t
                if 0 < elapsed < 118.5:
                    assert z[unit]['gpio'][comp] == 0, ('early supplement', elapsed, z[unit])
                if 35 < elapsed < 80 and not pre:
                    pre.append(z[unit])
                    self.mark('S02 beyond former37/38s failure point, output remainsOFF', z)
                time.sleep(.08)
            started = self.wait('S02 supplement after complete minimumOFF', lambda z: z[unit]['gpio'][comp] == 1, 45)
            elapsed = started[unit]['t'] - stop_t
            # First-observation times carry one sample period of uncertainty.
            off_bytes = started[unit]['symbols']['PSC316DefrostOffTick']['bytes']
            off_tick = int.from_bytes(bytes(off_bytes[8*comp:8*comp+8]), 'little')
            tick = int.from_bytes(bytes(started[unit]['symbols']['Systick_1ms']['bytes']), 'little')
            firmware_off_ms = tick - off_tick
            checks = dict(observed_off_within_sampling_bound=elapsed >= 118.5,
                          firmware_off_at_least120000=firmware_off_ms >= 120000,
                          not_extra120_after_defrost=elapsed < 150,
                          partner_still_running=started[unit]['gpio'][1-comp] == 1)
            case = dict(item='S02', unit=unit, system=comp+1, configured_minimum=120,
                        first_observed_off_seconds=elapsed, firmware_elapsed_off_ms=firmware_off_ms,
                        stopped=stopped[unit], former_failure_window=pre,
                        started=started[unit], checks=checks, passed=all(checks.values()))
            self.q['cases'].append(case)
            self.save()
            assert case['passed'], checks
            self.wait('both feedback states4 before normal manual end',
                      lambda z: self.c.read_holding_registers(1, 1555, 2) == [4, 4], 25)
            self.command(command, 2)
            self.wait('S02 defrost exit and full60s recovery', lambda z: self.state(z, unit) == 0, 150)
            self.wait('S02 four compressors reloaded normally',
                      lambda z: all(all(z[u]['gpio'][:2]) for u in (1, 2)), 650)
        self.q['sequence_completed'] = True
        self.save()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('S04_fixed', 'S02_fixed'))
    args = parser.parse_args()
    bench = Bench(args.action)
    try:
        getattr(bench, args.action.lower())()
    except BaseException:
        bench.q['error'] = traceback.format_exc()
        bench.save()
        raise
    finally:
        bench.close()
    print('COMPLETED', bench.path, flush=True)


if __name__ == '__main__':
    main()
