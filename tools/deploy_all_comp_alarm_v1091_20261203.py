"""Flash330 only; verify unchanged316 V12.66, settings and cumulative totals."""
from build_all_comp_alarm_v1091_20261203 import R, OUT, OLD, DAY, inventory


def main():
    path = R/'tools/deploy_three_findings_20261203.py'
    source = path.read_text('utf8')
    a = "        for name in ('三项修复ARM专项.json', '相关功能ARM回归汇总.json', '四通阀停机保持ARM回归.json'):\n            assert json.loads((R/'测试证据/三项异常修复_V1089_V1262_20261202'/name).read_text('utf8'))['passed']"
    b = "        assert json.loads((DAY/'整机故障报警汇总ARM.json').read_text('utf8'))['passed']"
    assert a in source
    source = source.replace(a, b, 1)
    a = "        for row,(name,uid,target) in zip(q['boards'],targets):\n            kind = '330' if name=='330' else '316'"
    b = "        for row,(name,uid,target) in zip(q['boards'],targets):\n            if name != '330':continue\n            kind = '330'"
    assert a in source
    source = source.replace(a, b, 1)
    namespace = {'__name__': 'unit_alarm_deploy', '__file__': str(path)}
    exec(compile(source, str(path), 'exec'), namespace)
    namespace.update(DAY=DAY, OUT=OUT/'PRODUCTION', inventory=inventory,
        IMAGES={'330': OUT/'PRODUCTION/PSC330_V10.91_PRODUCTION.hex',
                '316': OUT/'PRODUCTION/PSC316_V12.66_PRODUCTION.hex'},
        OLD={'330': OLD/'PSC330_V10.90_PRODUCTION.hex',
             '316': OLD/'PSC316_V12.66_PRODUCTION.hex'},
        EXPECTED_VERSIONS=[330, 10, 91, 2026, 12, 3]+[316, 12, 66, 2026, 12, 3]*2,
        AUTHORIZATION='用户要求烧录并板测；已确认动力负载断开，修复板测发现的整机锁定报警漏汇总，仅烧录330')
    namespace['main']()


if __name__ == '__main__': main()
