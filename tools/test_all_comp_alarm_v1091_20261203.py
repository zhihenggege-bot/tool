"""Actual330 ARM display/alarm regression, four units and all status-bit values."""
import json
import traceback
from build_all_comp_alarm_v1091_20261203 import OUT, OLD, DAY, inventory
import test_s02_s04_arm_20261201 as safety

NEW = OUT/'PRODUCTION/PSC330_V10.91_PRODUCTION.axf'
PREVIOUS = OLD/'PSC330_V10.90_PRODUCTION.axf'
ROWS = []


def ck(label, actual, expected, **context):
    r = dict(label=label, actual=actual, expected=expected, passed=actual == expected, **context)
    ROWS.append(r)
    assert r['passed'], r


def fixture(image=NEW, count=4):
    safety.IMAGES['330'] = image
    f = safety.board('330')
    f.p(214, count+1)
    f.p(388, count)
    f.p(700, 0)
    f.p(709, 0)
    f.p(737, 0)
    f.p(1300, 0)
    return f


def alarm(f):
    f.call('W5070Disp')
    return f.p(861)


def tests():
    for unit in range(4):
        for image, fixed in ((PREVIOUS, False), (NEW, True)):
            f = fixture(image)
            ck('no fault baseline', alarm(f), 0, unit=unit+1, fixed=fixed)
            f.p(2598+unit, 16)
            ck('unit latch with no individual alarms drives Y05', alarm(f), int(fixed), unit=unit+1, fixed=fixed)
            ck('Y05 output agrees with alarm flag', f.var('output', index=5, width=1), int(fixed), unit=unit+1, fixed=fixed)
            f.p(2598+unit, 0)
            ck('live unit alarm releases after latch reset', alarm(f), 0, unit=unit+1, fixed=fixed)
        f = fixture()
        for value in range(256):
            f.p(2598+unit, value)
            ck('only bit4 added to alarm summary', alarm(f), int(bool(value & 16)), unit=unit+1, word=value)
    for count in range(1, 5):
        f = fixture(count=count)
        for unit in range(4): f.p(2598+unit, 16)
        ck('configured outdoor count bounds loop', alarm(f), 1, count=count)
        for unit in range(count): f.p(2598+unit, 0)
        ck('unconfigured unit words do not alarm', alarm(f), 0, count=count)
    for unit in range(4):
        f = fixture()
        f.p(2598+unit, 16)
        f.var('UnitCommErr', 1, unit+1, 4)
        ck('existing communication alarm preserved', alarm(f), 1, unit=unit+1)
        old = fixture(PREVIOUS)
        old.p(2598+unit, 16)
        old.var('UnitCommErr', 1, unit+1, 4)
        alarm(old)
        ck('offline stale unit word adds no duplicate alarm', f.p(803), old.p(803), unit=unit+1)
    f = fixture()
    f.p(2618, 16)
    ck('historical latch alone is not live alarm', alarm(f), 0)
    f.p(600, 1)
    ck('existing indoor individual alarm still drives Y05', alarm(f), 1)
    f.p(600, 0)
    ck('existing individual alarm clearance preserved', alarm(f), 0)


def main():
    assert inventory() == json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))['source_inventory']
    q = dict(hardware_access=False, passed=False, checks=ROWS)
    try:
        tests()
        safety.IMAGES = {'330': NEW, '316': OUT/'PRODUCTION/PSC316_V12.66_PRODUCTION.axf'}
        safety.ROWS.clear()
        safety.indoor()
        q['indoor_S04_regression_count'] = len(safety.ROWS)
        q['passed'] = True
    except BaseException:
        q['error'] = traceback.format_exc()
        raise
    finally:
        q['count'] = len(ROWS)+q.get('indoor_S04_regression_count', 0)
        (DAY/'整机故障报警汇总ARM.json').write_text(json.dumps(q, ensure_ascii=False, indent=2), 'utf8')
    print('330 V10.91 OUTDOOR UNIT ALARM ARM PASS', q['count'], flush=True)


if __name__ == '__main__': main()
