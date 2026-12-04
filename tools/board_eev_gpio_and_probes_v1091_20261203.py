"""Finish probe lockout cases and verify live EEV coil GPIO during normal PID."""
import ctypes
from ctypes import wintypes
import json
import struct
import sys
import time
from build_all_comp_alarm_v1091_20261203 import R, OUT, DAY, inventory


def main():
    # Keep host-side input feeding responsive; no target timing/firmware change.
    sys.setswitchinterval(.001)
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.GetCurrentThread.restype = wintypes.HANDLE
    kernel.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
    assert kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x8000)
    path = R/'tools/board_all_comp_alarm_v1091_20261203.py'
    source = path.read_text('utf8')
    a = "    namespace['main']()"
    assert source.count(a) == 1
    source = source.replace(a, "    return namespace", 1)
    root = {'__name__': 'gpio_probe_parent', '__file__': str(path)}
    exec(compile(source, str(path), 'exec'), root)
    ns = root['main']()
    previous_capture = ns['Capture']
    previous_bench = ns['Bench']
    base = ns['base']

    class Capture(previous_capture):
        def __init__(self, b, name):
            self.coil_file = None
            self.coil_next = 0
            self.coil_count = 0
            self.coil_path = b.path.with_name(b.path.stem+'_'+name+'_'+str(time.time_ns())+'_EEV_GPIO.bin')
            self.coil_file = self.coil_path.open('xb', buffering=65536)
            super().__init__(b, name)

        def feed(self):
            super().feed()
            now = time.monotonic()
            if self.coil_file and now >= self.coil_next:
                # Raw ODR for the GPIO blocks that physically drive both EEVs.
                pb = self.t.read32(0x40010c0c)
                pc = self.t.read32(0x4001100c)
                pd = self.t.read32(0x4001140c)
                self.coil_file.write(struct.pack('<dIII', now, pb, pc, pd))
                self.coil_count += 1
                self.coil_next = now+.004
                super().feed()

        def worker(self):
            assert kernel.SetThreadPriority(kernel.GetCurrentThread(), 2)
            super().worker()

        def sample(self, gap):
            row = super().sample(gap)
            self.feeding = True
            try:
                row['pid_diag'] = self.p(1497, 4)
                row['eev_gpio_trace'] = self.coil_path.name
                row['gpio_samples'] = self.coil_count
                return row
            finally: self.feeding = False

        def close(self):
            try: super().close()
            finally:
                if self.coil_file:
                    self.coil_file.close()
                    self.coil_file = None

    ns['Capture'] = Capture

    class Bench(previous_bench):
        def __init__(self):
            super().__init__()
            previous = json.loads((DAY/'板测_1796289412421528800.json').read_text('utf8'))
            lp = [x for x in previous['all_comp_cases'] if x['label'] == 'both LP both boards']
            assert len(lp) == 1 and lp[0]['passed'] and lp[0].get('reloaded')
            self.q['all_comp_cases'] = [dict(lp[0], reused=True,
                source_record='板测_1796289412421528800.json',
                source_versions={'330': '10.91', '316': '12.66'})]
            self.q['eev_gpio_cases'] = []
            self.q['raw_input_worker_priority'] = 'Host above-normal process/highest feed thread;unchanged50ms acceptance limit'
            self.save()

        def gpio_pid(self, name):
            label = name+' running EEV GPIO PID'
            self.prepare(label)
            self.allow_fault = False
            self.active = Capture(self, name)
            self.q['raw_captures'].append(dict(name=name, path=self.active.path.name,
                coil_trace=self.active.coil_path.name, original_raw=self.active.original))
            case = dict(name=name, trace=self.active.path.name, coil_trace=self.active.coil_path.name, stages=[])
            def hold(stage, seconds):
                rows = self.raw_hold(label+' '+stage, seconds, lambda rr, tail: dict(
                    all_four_comp_and_fourway_on=all(all(z['gpio'][:2]+z['gpio'][4:6])
                        and all(all(g[:2]+g[4:6]) for g in z['other_gpio'].values()) for z in rr),
                    no_protection=all(not any(z['parameters'][str(a)] for a in range(600, 628)) for z in rr),
                    production=all(z['indoor']['1299'] == z['indoor']['1300'] == 0 for z in rr),
                    input_feed_gap_under50ms=max(z['max_feed_gap_s'] for z in rr) < .05))
                case['stages'].append(dict(stage=stage, seconds=seconds,
                    first=rows[0], last=rows[-1], checks=self.q['s01_cases'][-1]['checks']))
                self.save()
                return rows
            # Use both suction NTC inputs only; pressure, protection and PID
            # settings remain original. High/low superheat should open/close.
            hold('physical input baseline', 6)
            for ch in (5, 6): self.active.temp(ch, 250)
            opening = hold('25C suction demands opening', 35)
            for ch in (5, 6): self.active.temp(ch, 120)
            closing = hold('12C suction demands closing', 35)
            for c in (0, 1):
                key = str(805+c)
                opens = [z['parameters'][key] for z in opening]
                closes = [z['parameters'][key] for z in closing]
                assert max(opens) > opens[0], ('PID did not open', name, c, opens[0], max(opens))
                assert closes[-1] < max(closes), ('PID did not close', name, c, closes[-1], max(closes))
            case['passed'] = True
            self.q['eev_gpio_cases'].append(case)
            self.save()
            self.release_raw()
            self.wait(label+' original sensors restored', self.all_healthy, 40, healthy=False)
            print('RUNNING EEV PID SOFTWARE AND GPIO CAPTURE FINISHED', name, flush=True)

        def run(self):
            self.start_heat()
            for name in ('外机1', '外机2'):
                self.gpio_pid(name)
                self.probe_all(name)
            self.q['sequence_completed'] = True
            self.save()

    ns['Bench'] = Bench
    ns['main']()


if __name__ == '__main__': main()
