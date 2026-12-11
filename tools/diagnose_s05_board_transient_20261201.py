"""Stopped S05 diagnostic: sequential high/fin fault, denser raw input refresh."""
import json
import time
import traceback

from board_s05_exhaust_index_20261201 import Capture, BOARDS, DAY, d


def main():
    path = DAY / ('transient_diagnostic_' + str(time.time_ns()) + '.json')
    q = dict(started=d.now(), stages=[], passed=False)
    c = d.client()
    b = None

    def save():
        path.write_text(json.dumps(q, ensure_ascii=False, indent=2), 'utf-8')

    def hold(label, seconds):
        start = time.monotonic()
        while time.monotonic() - start < seconds:
            assert not b.error, b.error
            time.sleep(.08)
        q['stages'].append(dict(label=label, start=start, end=time.monotonic(), last=b.last))
        save()
        print('S05 DIAGNOSTIC', label, b.last['parameters']['602'],
              b.last['exhaust_confirm_counters'], flush=True)

    try:
        assert all(c.read_holding_registers(1, a, 1) == [0] for a in (398, 709, 1300))
        b = Capture(BOARDS[2], path.with_suffix('.jsonl'))
        assert b.unit == 1
        b.temp({0: 80, 1: 100, 2: 100, 3: 500, 4: 500, 5: 100, 6: 100, 7: 250})
        hold('healthy baseline', 3)
        v = 0 if c.read_holding_registers(1, 524, 1)[0] else 1
        c.write_single_register(1, 524, v)
        hold('normal reset and bus settling', 30)
        b.temp({3: 1200})
        hold('high exhaust alone', 20)
        b.temp({1: 'fault'})
        hold('same high exhaust plus fin fault, no new reset command', 25)
        b.temp({1: 100, 3: 500})
        hold('healthy recovery', 8)
        q['passed'] = True
    except BaseException:
        q['error'] = traceback.format_exc()
        raise
    finally:
        if b:
            b.release = True
            try:
                hold('physical NTC release', 8)
                v = 0 if c.read_holding_registers(1, 524, 1)[0] else 1
                c.write_single_register(1, 524, v)
                hold('physical normal reset', 18)
            except BaseException:
                q['cleanup_error'] = traceback.format_exc()
            b.close()
        c.close()
        q['finished'] = d.now()
        save()


if __name__ == '__main__':
    main()
