"""S02/S04 actual production ARM regressions; isolated RAM, no hardware."""
import json
import struct
import traceback

from audit_dx_safety_arm_20261130 import ROOT, Firmware, defaults
from unicorn import UC_HOOK_MEM_WRITE

OUT = ROOT / '.codex-tmp/s02_s04_v1084_v1260_20261201'
DAY = ROOT / '测试证据/S02_S04修复_V1084_V1260_20261201'
IMAGES = {b: OUT / f'PRODUCTION/PSC{b}_V{v}_PRODUCTION.axf'
          for b, v in [('330', '10.84'), ('316', '12.60')]}
ROWS = []


def check(name, actual, expected, **context):
    row = dict(name=name, actual=actual, expected=expected,
               passed=actual == expected, **context)
    ROWS.append(row)
    assert row['passed'], row


def board(kind):
    f = Firmware(IMAGES[kind])
    defaults(f)
    f.var('BoardAddressSet', int(kind == '316'))
    if kind == '330':
        # ErrorReset clears Pcoil via SRAM bit-band aliases. Model those stores.
        f.uc.mem_map(0x22000000, 0x100000)
        def bitband(uc, access, address, size, value, _):
            offset = address - 0x22000000
            target = 0x20000000 + offset // 32
            mask = 1 << ((offset % 32) // 4)
            old = bytes(uc.mem_read(target, 1))[0]
            uc.mem_write(target, bytes([(old | mask) if value else (old & ~mask)]))
        f.uc.hook_add(UC_HOOK_MEM_WRITE, bitband, begin=0x22000000, end=0x220fffff)
    return f


def outdoor_ai(comp=0, channel=None):
    f = board('316')
    for a, v in {1: 1, 80: 1, 99: 1, 165: 1, 166: 2, 152: 0, 153: 0,
                 350: 12643, 351: 0x3162}.items():
        f.p(a, v)
    for ch in range(4):
        base = 302 + ch * 12
        for i, v in {0: 1, 1: 1, 2: 400, 3: 2000, 4: 0,
                     5: 2000 if ch >= 2 else 5000, 8: 0, 9: 0}.items():
            f.p(base + i, v)
        f.var('AI', 1000, ch, 2)
    for ch in range(6, 14):
        f.var('AI', 100, ch, 2)
    f.var('AI', 500, 9, 2)
    f.var('AI', 500, 10, 2)
    f.var('uc100ms', 1)
    f.call('System_Real')
    return f


def pressure():
    for ch in range(4):
        comp = ch % 2
        for cause in ('below_custom', 'raw_fault', 'equal_threshold', 'zero_threshold', 'zero_span', 'disabled'):
            f = outdoor_ai(comp)
            cfg = 302 + 12 * ch
            if cause == 'below_custom':
                f.p(cfg + 9, 1100)
            elif cause == 'raw_fault':
                f.var('SensorStatus', 1, ch, 1)
            elif cause == 'equal_threshold':
                f.p(cfg + 9, 1000)
            elif cause == 'zero_span':
                f.p(cfg + 3, 400)
            elif cause == 'disabled':
                f.p(cfg, 0)
            f.call('System_Real')
            fault = cause in ('below_custom', 'raw_fault', 'zero_span')
            check('configured AI fault predicate', f.call('OutdoorAiChannelFault', ch), int(fault), channel=ch, cause=cause)
            for _ in range(50):
                f.call('SensorErrAction')
            check('AI probe fault detection', f.p((608, 609, 610, 611)[ch]), int(fault), channel=ch, cause=cause)
            if ch >= 2:
                valid = not fault and cause != 'disabled'
                check('EEV input guard', f.call('EEVSpecSensorValid', comp), int(valid), channel=ch, cause=cause)
                if not valid:
                    f.p(200, 0)
                    f.p(817 + comp, 3)
                    f.call('EEV_AdjustAction')
                    check('legacy EEV invalid input holds demand', f.p(817 + comp), 0, channel=ch, cause=cause)
                f.call('Temp_Real')
                check('evaporating display invalid sentinel', f.p(527 + comp) == 9999, not valid, channel=ch, cause=cause)
            for c in (0, 1):
                f.var('Comp', 1, c, 1)
            f.call('ErrorProcess')
            # Disabled HP behavior is intentionally outside this fix and preserved.
            if cause != 'disabled':
                check('affected system stops; healthy partner remains',
                      [f.var('Comp', index=c, width=1) for c in (0, 1)],
                      [int(not fault or c != comp) for c in (0, 1)], channel=ch, cause=cause)
            if cause in ('below_custom', 'raw_fault', 'zero_span'):
                f.p(cfg + 9, 0)
                f.p(cfg + 3, 2000)
                f.var('SensorStatus', 0, ch, 1)
                f.call('System_Real')
                f.call('SensorErrAction')
                check('outdoor probe fault clears on recovery', f.p((608, 609, 610, 611)[ch]), 0, channel=ch, cause=cause)


def indoor():
    for ch, alarm in ((1, 619), (3, 617)):
        for mode in (0, 1, 2):
            for cause in ('below_custom', 'raw_fault', 'equal_threshold', 'zero_threshold', 'zero_span', 'disabled'):
                f = board('330')
                for a, v in {1: mode, 125: 1, 126: 1, 248: 1, 334: 1, 329: 3,
                             336: 1, 236: mode}.items():
                    f.p(a, v)
                cfg = 1229 + ch * 12
                for i, v in {0: 1, 1: 0, 2: 0, 3: 100, 4: 0, 5: 1000, 8: 0, 9: 0}.items():
                    f.p(cfg + i, v)
                f.var('AI', 450, ch, 2)
                if cause == 'below_custom':
                    f.p(cfg + 9, 50)
                elif cause == 'raw_fault':
                    f.var('SensorStatus', 1, ch, 1)
                elif cause == 'equal_threshold':
                    f.p(cfg + 9, 45)
                elif cause == 'zero_span':
                    f.p(cfg + 3, 0)
                elif cause == 'disabled':
                    f.p(cfg, 0)
                fault = cause in ('below_custom', 'raw_fault', 'zero_span')
                f.call('IndoorNormalizeWorkMode')
                f.var('uc100ms', 1)
                for _ in range(60):
                    f.call('SensorErrAction')
                f.call('BoardErrAction')
                check('indoor configured AI fault predicate', f.call('IndoorAiChannelFault', ch), int(fault), channel=ch, mode=mode, cause=cause)
                check('indoor fault register', f.p(alarm), int(fault), channel=ch, mode=mode, cause=cause)
                check('indoor partial stop except ventilation', f.var('IndoorSensorPartialStopFlag'), int(fault and mode != 2), channel=ch, mode=mode, cause=cause)
                if fault:
                    f.p(cfg + 9, 0)
                    f.p(cfg + 3, 100)
                    f.var('SensorStatus', 0, ch, 1)
                    f.call('SensorErrAction')
                    check('indoor existing latch held pending reset', f.p(alarm), 1, channel=ch, mode=mode, cause=cause)
                    f.p(524, 1)
                    f.call('ErrorReset')
                    f.call('SensorErrAction')
                    f.call('BoardErrAction')
                    check('indoor normal reset recovery', f.p(alarm), 0, channel=ch, mode=mode, cause=cause)


def defrost_fixture(running, now=100000):
    f = board('316')
    for a, v in {1: 1, 80: 1, 99: 1, 107: 2, 165: 0, 166: 1, 182: 150,
                 183: 20, 184: 2, 185: 5, 186: -20, 187: 100, 188: 15,
                 189: 15, 190: 400, 191: 8, 192: 8, 1422: 50}.items():
        f.p(a, v)
    f.var('Systick_1ms', now)
    for c in (0, 1):
        f.var('output', running[c], c, 1)
        f.var('Comp', running[c], c, 1)
        f.var('FinTemp', 100, c, 2)
        f.var('CompRunTime', 2000 if running[c] else 0, c, 4)
        f.var('CompStopTime', 0, c, 4)
        f.var('DefGapCount', 5000, c, 4)
    f.call('DefrostProcess')
    f.p(1409, 1)
    f.p(1410 + running.index(1) if 1 in running else 1410, 1)
    f.call('DefrostProcess')
    check('defrost enters', f.var('PSC316DefrostState'), 1, initial_running=running)
    return f


def defrost():
    for comp in (0, 1):
        for minimum in (3, 120, 180, 300):
            running = tuple(int(c != comp) for c in (0, 1))
            f = defrost_fixture(running)
            f.p(42, minimum)
            required = max(120, minimum)
            for ms in (29999, 30000, 119000, required * 1000 - 1, required * 1000):
                f.var('Systick_1ms', 100000 + ms)
                # Deliberately round second counter up: wall time must still prevent early start.
                f.var('CompStopTime', (ms + 999) // 1000, comp, 4)
                f.call('DefrostProcess')
                check('supplement needs minOFF plus30s', f.var('Comp', index=comp, width=1),
                      int(ms >= required * 1000), comp=comp + 1, configured=minimum, elapsed_ms=ms)
                check('already running compressor stays running', f.var('Comp', index=1 - comp, width=1), 1, comp=comp + 1)
    # Both stopped: first must satisfy minimumOFF; partner additionally waits30s from actualON.
    f = defrost_fixture((0, 0))
    for c in (0, 1):
        f.var('CompStopTime', 120, c, 4)
    f.var('Systick_1ms', 219999)
    f.call('DefrostProcess')
    check('both stopped last millisecond', [f.var('Comp', index=c, width=1) for c in (0, 1)], [0, 0])
    f.var('Systick_1ms', 220000)
    f.call('DefrostProcess')
    check('both stopped first at minOFF', [f.var('Comp', index=c, width=1) for c in (0, 1)], [1, 0])
    f.var('output', 1, 0, 1)
    f.var('Systick_1ms', 220001)
    f.call('DefrostProcess')
    for ms, expected in ((250000, 0), (250001, 1)):
        f.var('Systick_1ms', ms)
        f.call('DefrostProcess')
        check('second waits full30s from actual output', f.var('Comp', index=1, width=1), expected, now_ms=ms)


def main():
    q = dict(scope='S02 and S04 only; actual ARM execution; no hardware', checks=ROWS, passed=False)
    try:
        pressure()
        indoor()
        defrost()
        # Keep S05 behavior proven on the new linked316 image.
        import test_s05_exhaust_index_20261201 as s05
        s05.IMAGES['after'] = IMAGES['316']
        s05.main()
        q['S05_checks'] = len(s05.ROWS)
        q['passed'] = True
    except BaseException:
        q['error'] = traceback.format_exc()
        raise
    finally:
        q['check_count'] = len(ROWS)
        (DAY / 'ARM回归.json').write_text(json.dumps(q, ensure_ascii=False, indent=2), 'utf-8')
        print('S02 S04 ARM checks', len(ROWS), 'PASS', q['passed'], flush=True)


if __name__ == '__main__':
    main()
