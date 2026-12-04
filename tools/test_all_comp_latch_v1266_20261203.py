"""Run actual old/new production ARM code; never connects to a board."""
import json
import traceback
from build_all_comp_latch_v1266_20261203 import OUT, OLD, DAY, inventory
from test_lp_reset_v1264_20261203 import fixture as lp_fixture

NEW = OUT / 'PRODUCTION/PSC316_V12.66_PRODUCTION.axf'
PREVIOUS = OLD / 'PSC316_V12.65_PRODUCTION.axf'
ROWS = []


def ck(name, actual, expected, **context):
    row = dict(name=name, actual=actual, expected=expected,
               passed=actual == expected, **context)
    ROWS.append(row)
    assert row['passed'], row


def fixture(image=NEW, pressure_mode=1):
    f = lp_fixture(image, 1, pressure_mode)
    for a, v in {80: 1, 99: 1, 152: 0, 153: 0, 165: 1, 166: 2,
                 28: 1100, 29: 900, 1433: 850, 1434: 850}.items():
        f.p(a, v)
    return f


def scan(f, count=1, reset=0):
    if reset:
        f.p(1402, reset)
    for _ in range(count):
        f.call('ErrorCheck')


def lp_input(f, c, active):
    f.var('X01_En' if c == 0 else 'X03_En', active)


def both_low(f):
    for c in (0, 1):
        lp_input(f, c, 1)
    scan(f, 50)
    assert [f.p(600), f.p(601)] == [1, 1]


def layer(f):
    return [f.p(800), f.p(801), f.var('UnitLevelFault')]


def recover_low(f):
    for c in (0, 1):
        lp_input(f, c, 0)
        f.var('CompRunTime', 0, c, 4)
    scan(f)


def focused():
    for image, fixed in ((PREVIOUS, False), (NEW, True)):
        f = fixture(image)
        both_low(f)
        ck('both low alarms stop whole outdoor', layer(f), [1, 1, 1], fixed=fixed)
        lp_input(f, 0, 0)
        scan(f)
        ck('individual low alarm auto-clears', [f.p(600), f.p(601)], [0, 1], fixed=fixed)
        ck('only one recovered still holds whole outdoor', layer(f),
           [1, 1, 1] if fixed else [0, 1, 0], fixed=fixed)
        recover_low(f)
        ck('all individual alarms clear without reset', [f.p(600), f.p(601)], [0, 0], fixed=fixed)
        scan(f, 1500)
        ck('whole outdoor cannot auto-recover150s later', layer(f), [int(fixed)] * 3, fixed=fixed)
        if fixed:
            for name in ('Comp', 'Four', 'Fan'):
                for c in (0, 1):
                    f.var(name, 1, c, 1)
            f.call('ErrorProcess')
            ck('renewed output requests cannot defeat latch',
               [f.var(name, index=c, width=1) for name in ('Comp', 'Four', 'Fan') for c in (0, 1)], [0] * 6)
            ck('existing fault status bit4 remains set', f.p(1501) & 16, 16)
            scan(f, reset=1)
            ck('fresh reset after complete repair clears latch', layer(f), [0, 0, 0])

    # Reset while both or one LP input is still faulty must never be queued.
    for remaining in (0, 1, 2):
        f = fixture()
        both_low(f)
        if remaining != 2:
            lp_input(f, 1 - remaining, 0)
        for _ in range(3):
            scan(f, reset=1)
        ck('active fault rejects repeated reset', f.var('UnitLevelFault'), 1, remaining=remaining)
        recover_low(f)
        scan(f, 100)
        ck('earlier reset not applied after subsequent recovery', layer(f), [1, 1, 1], remaining=remaining)
        scan(f, reset=1)
        ck('new eligible reset succeeds', layer(f), [0, 0, 0], remaining=remaining)

    # Sensors may auto-clear individually, but not the all-failed interlock.
    for channels in ((0, 1), (2, 3), (7, 8), (9, 10), (11, 12), (2, 10)):
        f = fixture()
        for ch in channels:
            f.var('SensorStatus', 1, ch, 1)
        scan(f, 50)
        ck('two probe faults latch whole outdoor', layer(f), [1, 1, 1], channels=channels)
        scan(f, reset=1)
        ck('raw invalid probes reject reset despite cleared counters', f.var('UnitLevelFault'), 1, channels=channels)
        for ch in channels:
            f.var('SensorStatus', 0, ch, 1)
        scan(f)
        ck('probe alarm recovery is still automatic',
           [f.p(608 + ch) if ch < 4 else f.p(606 + ch) for ch in channels], [0, 0], channels=channels)
        ck('repaired probes still require new unit reset', layer(f), [1, 1, 1], channels=channels)
        scan(f, reset=1)
        ck('repaired probe reset unlocks whole outdoor', layer(f), [0, 0, 0], channels=channels)

    # Check live validity before generic ErrorReset erases the probe history.
    for cause in ('raw_low', 'custom_low', 'disabled_low', 'sentinel_low',
                  'raw_high', 'custom_high', 'zero_span_high', 'sentinel_high',
                  'ambient', 'fin', 'exhaust', 'suction'):
        f = fixture()
        both_low(f)
        recover_low(f)
        if cause == 'raw_low': f.var('SensorStatus', 1, 2, 1)
        elif cause == 'custom_low': f.p(335, 1100)
        elif cause == 'disabled_low': f.p(326, 0)
        elif cause == 'sentinel_low': f.p(1444, 9999)
        elif cause == 'raw_high': f.var('SensorStatus', 1, 0, 1)
        elif cause == 'custom_high': f.p(311, 1100)
        elif cause == 'zero_span_high': f.p(305, 400)
        elif cause == 'sentinel_high': f.p(1443, 9999)
        else: f.var('SensorStatus', 1, {'ambient': 6, 'fin': 7, 'exhaust': 9, 'suction': 11}[cause], 1)
        scan(f, reset=1)
        ck('unconfirmed live invalid input cannot unlock', f.var('UnitLevelFault'), 1, cause=cause)

    # One failed compressor must not escalate while another is enabled/healthy.
    for c in (0, 1):
        f = fixture()
        lp_input(f, c, 1)
        scan(f, 50)
        ck('single fault leaves healthy partner available', layer(f), [int(c == 0), int(c == 1), 0], system=c+1)
        lp_input(f, c, 0)
        scan(f)
        ck('single low fault retains original automatic recovery', layer(f), [0, 0, 0], system=c+1)
        f = fixture()
        f.p(152 + (1-c), 1)
        lp_input(f, c, 1)
        scan(f, 50)
        ck('one enabled compressor fault is all configured failed', f.var('UnitLevelFault'), 1, system=c+1)
        recover_low(f)
        ck('disabled partner does not bypass latch', f.var('UnitLevelFault'), 1, system=c+1)
        scan(f, reset=1)
        ck('one enabled healthy compressor can be reset', f.var('UnitLevelFault'), 0, system=c+1)

    for cause in ('disable_unit', 'disable_both', 'mode_switch', 'startup_reset99'):
        f = fixture()
        both_low(f)
        recover_low(f)
        if cause == 'disable_unit': f.p(167, 1)
        elif cause == 'disable_both': f.p(152, 1); f.p(153, 1)
        elif cause == 'mode_switch': f.p(1, 0)
        scan(f, reset=99 if cause == 'startup_reset99' else 0)
        ck('configuration/initialization is not manual reset', f.var('UnitLevelFault'), 1, cause=cause)
        if cause == 'disable_both':
            scan(f, reset=1)
            ck('zero enabled compressors cannot release latch', f.var('UnitLevelFault'), 1)

    for kind in ('ambient', 'communication'):
        f = fixture()
        if kind == 'ambient':
            f.var('SensorStatus', 1, 6, 1)
            scan(f, 50)
        else:
            f.var('ucUart5ReceError', 1)
            scan(f)
        ck('unit-only fault still stops whole outdoor', f.var('UnitLevelFault'), 1, kind=kind)
        f.var('SensorStatus', 0, 6, 1)
        f.var('ucUart5ReceError', 0)
        scan(f)
        ck('unit-only recovery policy unchanged', layer(f), [0, 0, 0], kind=kind)

    # A common pressure/suction group can fault both configured systems.
    for mode in (1, 2):
        f = fixture(pressure_mode=mode)
        f.p(80, 0)
        f.var('SensorStatus', 1, 2, 1)
        scan(f, 50)
        ck('shared low sensor faults both systems', layer(f), [1, 1, 1], pressure_mode=mode)
        scan(f, reset=1)
        ck('shared sensor invalid reset rejected', f.var('UnitLevelFault'), 1, pressure_mode=mode)
        f.var('SensorStatus', 0, 2, 1)
        scan(f)
        scan(f, reset=1)
        ck('shared sensor repaired reset accepted', layer(f), [0, 0, 0], pressure_mode=mode)


def configuration_boundaries():
    # Missing HP inputs on LP-only models, and sensors on disabled systems,
    # must not create additional reset requirements.
    for mode in (0, 1, 2):
        for disabled in (None, 0, 1):
            f = fixture(pressure_mode=mode)
            both_low(f)
            recover_low(f)
            if mode != 1:
                for ch in (0, 1):
                    f.var('SensorStatus', 1, ch, 1)
                    f.p(302 + 12*ch, 0)
                    f.p(1443 + 2*ch, 9999)
            if mode == 0:
                for ch in (2, 3):
                    f.var('SensorStatus', 1, ch, 1)
                    f.p(302 + 12*ch, 0)
                    f.p(1444 + 2*(ch-2), 9999)
            if disabled is not None:
                f.p(152+disabled, 1)
                for ch in (disabled, 2+disabled, 7+disabled, 9+disabled, 11+disabled):
                    f.var('SensorStatus', 1, ch, 1)
            scan(f, reset=1)
            ck('reset ignores uninstalled/disabled system probes', layer(f), [0, 0, 0],
               pressure_mode=mode, disabled_system=disabled)
    for fault in ('communication', 'ambient', 'fan', 'emergency'):
        f = fixture()
        both_low(f)
        recover_low(f)
        if fault == 'communication': f.var('ucUart5ReceError', 1)
        elif fault == 'ambient': f.var('SensorStatus', 1, 6, 1)
        elif fault == 'fan': f.var('X04_En', 1)
        elif fault == 'emergency': f.p(1406, 1)
        scan(f, reset=1)
        ck('other active unit protection rejects unlock', f.var('UnitLevelFault'), 1, fault=fault)
        f.var('ucUart5ReceError', 0)
        f.var('SensorStatus', 0, 6, 1)
        f.var('X04_En', 0)
        f.p(1406, 0)
        scan(f)
        ck('unit protection recovery cannot reuse earlier reset', f.var('UnitLevelFault'), 1, fault=fault)
        scan(f, reset=1)
        ck('new reset after unit protection repaired succeeds', layer(f), [0, 0, 0], fault=fault)


def regressions():
    import test_exhaust_reset_v1265_20261203 as previous
    previous.NEW = NEW
    previous.fixture.__defaults__ = (NEW,)
    previous.DAY = DAY
    previous.ROWS.clear()
    previous.focused()
    result = [dict(name='exhaust_manual_reset', count=len(previous.ROWS))]
    result.extend(previous.regressions())
    return result


def main():
    assert inventory() == json.loads((OUT / 'PRODUCTION/manifest.json').read_text('utf8'))['source_inventory']
    q = dict(hardware_access=False, passed=False, checks=ROWS)
    try:
        focused()
        configuration_boundaries()
        q['regressions'] = regressions()
        q['passed'] = True
    except BaseException:
        q['error'] = traceback.format_exc()
        raise
    finally:
        q['count'] = len(ROWS) + sum(r['count'] for r in q.get('regressions', []))
        (DAY / '整机锁定ARM专项及回归.json').write_text(json.dumps(q, ensure_ascii=False, indent=2), 'utf8')
    print('V12.66 ALL COMPRESSOR FAULT LATCH ARM PASS', q['count'], flush=True)


if __name__ == '__main__':
    main()
