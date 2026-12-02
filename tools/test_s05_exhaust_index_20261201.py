"""S05-only regression on original and rebuilt ARM images; never uses hardware."""
import hashlib
import json
import struct

from audit_dx_safety_arm_20261130 import ROOT, Firmware, defaults

DAY = ROOT / '测试证据/S05排气探头索引修复_20261201'
IMAGES = {
    'before': ROOT / '.codex-tmp/defrost_clock_v1259_20261130/PRODUCTION/PSC316_V12.59_PRODUCTION.axf',
    'after': ROOT / '.codex-tmp/s05_exhaust_index_20261201/PRODUCTION/PSC316_V12.59_S05_PRODUCTION.axf',
}
ROWS = []


def check(name, actual, expected, **context):
    row = dict(name=name, actual=actual, expected=expected,
               passed=actual == expected, **context)
    ROWS.append(row)
    assert row['passed'], row


def inputs(f, temperatures, failed=()):
    """Run real NTC conversion and engineering-value propagation."""
    table = struct.unpack('<201f', bytes(f.uc.mem_read(f.symbols['NTCtable'][0], 804)))
    for ch in range(8):
        resistance = table[temperatures.get(ch, 25) + 50]
        adc = round((2.048 * resistance / (5.1 + resistance)) / 0.0000625)
        f.var('NTC_AD', 0 if ch in failed else adc, ch, 2)
    f.call('Get_temp16')
    f.call('System_Real')


def fixture(image, comp, temperature=120, failed=()):
    f = Firmware(IMAGES[image])
    defaults(f)
    f.var('BoardAddressSet', 1)
    for address, value in {25: 2, 28: 1100, 29: 900, 99: 1, 107: 2,
                           152: 0, 153: 0}.items():
        f.p(address, value)
    inputs(f, {3 + comp: temperature}, failed)
    f.var('uc100ms', 1)
    return f


def scan(f, count=30):
    for _ in range(count):
        f.call('UnitTempErr')


def main():
    for image in IMAGES:
        for comp in (0, 1):
            conditions = {
                'healthy': (),
                'matching_fin_failed': (1 + comp,),
                'matching_exhaust_failed': (3 + comp,),
                'both_matching_failed': (1 + comp, 3 + comp),
                'other_fin_failed': (2 - comp,),
                'other_exhaust_failed': (4 - comp,),
            }
            for condition, failed in conditions.items():
                f = fixture(image, comp, failed=failed)
                check('raw acquisition maps faults',
                      [f.var('SensorStatus', index=6 + ch, width=1) for ch in range(8)],
                      [int(ch in failed) for ch in range(8)],
                      image=image, comp=comp + 1, condition=condition)
                scan(f)
                gate = (1 if image == 'before' else 3) + comp
                check('high temperature gate', f.p(602 + comp), int(gate not in failed),
                      image=image, comp=comp + 1, condition=condition,
                      exhaust_raw_tenths=f.p(1433 + comp))
                partner_expected = int(image == 'before' and (4 - comp) in failed
                                       and (2 - comp) not in failed)
                check('partner temperature gate', f.p(603 - comp), partner_expected,
                      image=image, comp=comp + 1, condition=condition)

            # Existing confirmation delay and recovery/latch behavior must match.
            f = fixture(image, comp)
            scan(f, 20)
            check('existing delay not shortened', f.p(602 + comp), 0, image=image, comp=comp + 1)
            scan(f, 1)
            check('existing next-tick trip', f.p(602 + comp), 1, image=image, comp=comp + 1)
            inputs(f, {3 + comp: 95})
            scan(f, 1)
            check('above recovery retains alarm', f.p(602 + comp), 1, image=image, comp=comp + 1)
            f.var('ErrFlag', 1, 2 + comp, 1)
            inputs(f, {3 + comp: 85})
            scan(f, 1)
            check('latched alarm retained', f.p(602 + comp), 1, image=image, comp=comp + 1)
            f.var('ErrFlag', 0, 2 + comp, 1)
            scan(f, 1)
            check('existing recovery allowed', f.p(602 + comp), 0, image=image, comp=comp + 1)

            # Exhaust-probe failure still uses its independent protection path.
            f = fixture(image, comp, failed=(3 + comp,))
            for _ in range(50):
                f.call('SensorErrAction')
            check('independent exhaust probe alarm', f.p(615 + comp), 1, image=image, comp=comp + 1)
            for ch in (0, 1):
                f.var('Comp', 1, ch, 1)
            f.call('ErrorProcess')
            check('probe fault stops matching system only',
                  [f.var('Comp', index=ch, width=1) for ch in (0, 1)],
                  [int(ch != comp) for ch in (0, 1)], image=image, comp=comp + 1)

    # High-temperature protection still stops only the corresponding compressor.
    for comp in (0, 1):
        f = fixture('after', comp)
        scan(f)
        for ch in (0, 1):
            f.var('Comp', 1, ch, 1)
        f.call('ErrorProcess')
        check('high temperature stops matching system only',
              [f.var('Comp', index=ch, width=1) for ch in (0, 1)],
              [int(ch != comp) for ch in (0, 1)], comp=comp + 1)


if __name__ == '__main__':
    result = dict(scope='S05 only', hardware_access=False,
                  method='Execute actual ARM NTC conversion, UnitTempErr and independent protection paths',
                  images={name: dict(path=str(path.relative_to(ROOT)),
                                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
                          for name, path in IMAGES.items()}, checks=ROWS)
    try:
        main()
        result['passed'] = True
    except BaseException:
        result['passed'] = False
        raise
    finally:
        result['check_count'] = len(ROWS)
        (DAY / 'ARM离线回归.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf-8')
        print('S05 ARM checks:', len(ROWS), 'passed:', result['passed'], flush=True)
