"""Original/fixed actual ARM stop-hold and restart regression; no hardware."""
import json
from test_three_findings_v1089_v1262_20261202 import (
    Firmware, OLD_O, NEW_O, DAY, module_fixture, module_scan)

ROWS = []


def ck(label, got, expected):
    row = dict(label=label, actual=got, expected=expected, passed=got == expected)
    ROWS.append(row)
    assert row['passed'], row


def fixture(image, delay):
    f = module_fixture(image)
    for a, v in {78: 1, 107: 2, 165: 0, 166: 1, 1297: delay}.items():
        f.p(a, v)
    for c in (0, 1):
        f.var('Four', 1, c, 1)
    return f


def scan(f, time):
    f.var('Systick_1ms', time)
    f.call('OutdoorFourWayHoldOutput')
    return [f.var('output', index=c, width=1) for c in (4, 5)]


def main():
    result = dict(hardware_access=False, passed=False, checks=ROWS)
    try:
        for image in (OLD_O, NEW_O):
            for delay in (0, 30, 60, 120):
                f = fixture(image, delay)
                ck('running coils on', scan(f, 100000), [1, 1])
                f.p(1400, 0)
                f.var('output', 0, 0, 1)
                f.var('Four', 0, 0, 1)
                ck('channel1 independent stop', scan(f, 101000), [int(delay > 0), 1])
                if delay:
                    ck('hold before exact boundary', scan(f, 101000+delay*1000-1), [1, 1])
                    ck('hold full boundary', scan(f, 101000+delay*1000), [0, 1])
            # A healthy renewed request retains the existing coil even while
            # compressor actual output waits for its independent startup gates.
            f = fixture(image, 30)
            scan(f, 100000)
            f.p(1400, 0); f.var('output', 0, 0, 1); f.var('Four', 0, 0, 1)
            scan(f, 101000); f.p(1400, 1)
            ck('restart request cancels hold', scan(f, 110000), [1, 1])
            ck('waiting compressor does not drop retained coil', scan(f, 140000), [1, 1])
            # Actual restart has a fresh startup clock; retained coil bridges it.
            f.var('output', 1, 0, 1)
            module_scan(f, 150000, 1)
            ck('actual restart keeps its physical coil', scan(f, 150000)[0], 1)
            for time in range(151000,180001,1000):module_scan(f,time,1)
            ck('startup delay eventually completes', f.var('Four', index=0, width=1), 1)
            ck('normal running coil remains on', scan(f, 180000), [1, 1])
            for address in (1, 800, 1406):
                f = fixture(image, 30); scan(f, 100000)
                f.p(1400, 0); f.var('output', 0, 0, 1); f.var('Four', 0, 0, 1)
                scan(f, 101000); f.p(address, 0 if address == 1 else 1)
                ck('hold cancelled by cooling/fault/emergency '+str(address),
                   scan(f, 102000), [0, 1] if address == 800 else [0, 0])
        result.update(passed=True, count=len(ROWS))
    finally:
        (DAY/'四通阀停机保持ARM回归.json').write_text(
            json.dumps(result, ensure_ascii=False, indent=2), 'utf8')
    print('FOURWAY HOLD OLD/NEW ARM PASS', len(ROWS), flush=True)


if __name__ == '__main__':
    main()
