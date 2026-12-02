"""Re-run related ARM suites against the exact new images, without hardware."""
import hashlib
import json
import traceback
from test_three_findings_v1089_v1262_20261202 import NEW_I, NEW_O, DAY
import test_s02_s04_arm_20261201 as safety
import test_s05_exhaust_index_20261201 as exhaust
import test_optional_ntc_v1088_20261202 as ntc
import test_pid_deadband_v1087_20261202 as pid
import test_fan_clock_v1261_20261202 as clock


def main():
    report = dict(hardware_access=False, flashed=False, passed=False,
                  images={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in (NEW_I, NEW_O)}, suites=[])
    try:
        for label, mod, image in [('optional_ntc', ntc, NEW_I),
                                   ('pid', pid, NEW_I), ('fan_clock', clock, NEW_O)]:
            mod.DAY = DAY / label
            mod.DAY.mkdir(exist_ok=True)
            # Default function arguments capture image paths at definition time.
            mod.fixture.__defaults__ = (image,) + mod.fixture.__defaults__[1:]
            if mod is clock:
                mod.NEW = image
            else:
                mod.IMAGE = image
            mod.main()
            checks = mod.Q['checks'] if mod is pid else mod.ROWS
            report['suites'].append(dict(name=label, count=len(checks), passed=True))
        safety.DAY = DAY / 'safety'
        safety.DAY.mkdir(exist_ok=True)
        safety.IMAGES.update({'330': NEW_I, '316': NEW_O})
        exhaust.DAY = safety.DAY
        safety.main()
        report['suites'].extend([
            dict(name='S02_S04', count=len(safety.ROWS), passed=True),
            dict(name='S05', count=len(exhaust.ROWS), passed=True)])
        report.update(passed=True, count=sum(s['count'] for s in report['suites']))
    except BaseException:
        report['error'] = traceback.format_exc()
        raise
    finally:
        (DAY / '相关功能ARM回归汇总.json').write_text(
            json.dumps(report, ensure_ascii=False, indent=2), 'utf8')
    print('CURRENT EXACT IMAGES RELATED ARM REGRESSION PASS', report['count'], flush=True)


if __name__ == '__main__':
    main()
