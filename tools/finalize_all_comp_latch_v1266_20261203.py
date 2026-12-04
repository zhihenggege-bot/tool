"""Independently inspect immutable board traces, then read back restored boards."""
import csv
import json
import time
from build_all_comp_latch_v1266_20261203 import R, OUT, DAY, inventory
import deploy_production_v1064_v1246_20261118 as d
from deploy_fan_clock_v1261_20261202 import BOARDS, gpio
from board_current_cool_heat_20261202 import Bench as Aligned


def records(path):
    return [json.loads(line) for line in path.read_text('utf8').splitlines()]


def main():
    path = max(DAY.glob('板测_*.json'))
    b = json.loads(path.read_text('utf8'))
    assert b.get('finished') and b.get('restored') and not b.get('error'), b.get('error')
    assert not b.get('cleanup_error'), b.get('cleanup_error')
    q = dict(started=d.now(), passed=False, source=path.name, cases=[], boards=[], checks={})
    checks = q['checks']
    checks['sequence_completed'] = b.get('sequence_completed', False)
    checks['single_LP_both_boards_complete'] = len(b['single_comp_cases']) == 1 and all(x['passed'] for x in b['single_comp_cases'])
    checks['all_failed_cases_complete'] = len(b['all_comp_cases']) == 3 and all(x['passed'] and x.get('reloaded') for x in b['all_comp_cases'])
    main_rows = records(path.with_name(path.stem+'_整机锁定及DO.jsonl'))
    points = {u: [] for u in ('1', '2')}
    for z in main_rows:
        for u, row in z['outdoor'].items():
            points[u].append(dict(at=row['at'], t=row['gpio_t'], gpio=row['gpio'], phase=z['phase'], source='full_DO'))
    lp = next(x for x in b['all_comp_cases'] if x['label'] == 'both LP both boards')
    for stage in lp['stages']:
        rows = [z for z in main_rows if z['phase'] == stage['label']]
        assert rows
        r = dict(label=stage['label'], count=len(rows), first_at=rows[0]['at'], last_at=rows[-1]['at'],
            span_s=round(rows[-1]['t']-rows[0]['t'], 3),
            local_interlock_held=all(v['unit_latch'] == v['unit_fault'] == 1 and (v['p']['1501'] & 16)
                for z in rows for v in z['outdoor'].values()),
            equipment_DO_off=all(not any(v['gpio'][:6]+v['gpio'][7:8]) for z in rows for v in z['outdoor'].values()),
            production=all(z['indoor']['p']['1299'] == z['indoor']['p']['1300'] == 0 for z in rows))
        r['passed'] = r['local_interlock_held'] and r['equipment_DO_off'] and r['production']
        if stage['requested_seconds'] == 125:
            r['passed'] &= r['span_s'] >= 124
            r['passed'] &= all(v['p']['600'] == v['p']['601'] == 0 for z in rows for v in z['outdoor'].values())
            r['passed'] &= all(all(v & 16 for v in z['indoor']['fault_status'][:2]) and z['indoor']['p']['861'] == 1 for z in rows)
        q['cases'].append(r)
    for case in (x for x in b['all_comp_cases'] if 'trace' in x):
        rr = records(DAY/case['trace'])
        u = case['name'][-1]
        for stage in case['stages']:
            rows = [z for z in rr if z['phase'] == case['label']+' '+stage['stage']]
            assert rows
            r = dict(label=case['label']+' '+stage['stage'], count=len(rows),
                first_at=rows[0]['at'], last_at=rows[-1]['at'], span_s=round(rows[-1]['t']-rows[0]['t'], 3),
                passed=all(stage['checks'].values()), checks=stage['checks'])
            if stage['stage'] == 'both probes repaired125s WITHOUT reset':
                r['passed'] &= r['span_s'] >= 124
                r['passed'] &= all(z['unit_latch'] == z['unit_fault'] == 1 and (z['parameters']['1501'] & 16)
                    and z['parameters']['615'] == z['parameters']['616'] == 0
                    and not any(z['gpio'][:6]+z['gpio'][7:8])
                    and z['indoor']['861'] == 1 and (z['indoor'][str(2597+int(u))] & 16) for z in rows)
            q['cases'].append(r)
        for z in rr:
            points[u].append(dict(at=z['at'], t=z['t'], gpio=z['gpio'], phase=z['phase'], source=case['trace']))
            for name, values in z['other_gpio'].items():
                points[name[-1]].append(dict(at=z['at'], t=z['t'], gpio=values, phase=z['phase'], source=case['trace']))
    checks['immutable_trace_checks_pass'] = bool(q['cases']) and all(x['passed'] for x in q['cases'])
    edges = []
    for u, rr in points.items():
        rr.sort(key=lambda z: z['t'])
        for a, z in zip(rr, rr[1:]):
            for ch, (old, new) in enumerate(zip(a['gpio'], z['gpio'])):
                if old != new:
                    edges.append(dict(at=z['at'], unit=int(u), output=f'Y{ch:02}', before=old, after=new,
                        observation_gap_s=round(z['t']-a['t'], 3), phase=z['phase'], source=z['source']))
    with (DAY/'全部外机DO时序.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['at', 'unit', 'output', 'before', 'after', 'observation_gap_s', 'phase', 'source'])
        writer.writeheader()
        writer.writerows(sorted(edges, key=lambda x: x['at']))
    for name, uid, target in [('330', '50FF73067289515145451367', 'stm32f407ze')]+BOARDS:
        kind = '330' if name == '330' else '316'
        image = OUT/('PRODUCTION/PSC330_V10.90_PRODUCTION.hex' if kind == '330' else 'PRODUCTION/PSC316_V12.66_PRODUCTION.hex')
        sy = d.symbols(image.with_suffix('.axf'))
        with d.ConnectHelper.session_with_chosen_probe(unique_id=uid, target_override=target,
                options={'connect_mode': 'attach', 'resume_on_disconnect': True, 'frequency': 200000}) as ss:
            t = ss.target
            def words(a, n): return Aligned.words(t, sy['Parameter']+2*a, n)
            current = words(1, 499)
            ignored = {1, 107, 115, 118, 119, 166, 167, 259, 373} if kind == '330' else {1, 150, 151, 163, 164}
            diffs = {str(i+1): [a, v] for i, (a, v) in enumerate(zip(b['settings_all_before'][name], current)) if a != v and i+1 not in ignored}
            row = dict(name=name, verified_bytes=d.verify(t, image), image_sha256=d.sha(image),
                unexpected_configuration_differences=diffs, faults=words(594, 34) if kind == '330' else words(600, 28))
            assert not diffs and not any(row['faults']), row
            if kind == '330':
                row['state'] = {str(a): words(a, 1)[0] for a in (398, 709, 710, 861, 1298, 1299, 1300)}
                assert row['state'] == {'398': 0, '709': 0, '710': 0, '861': 0, '1298': 300, '1299': 0, '1300': 0}
                row['fault_status'] = words(2598, 4)
                assert not any(v & 16 for v in row['fault_status'])
                changed = {e['address'] for e in b['writes'] if 0 < e['address'] < 500 and e['address'] != 398}
                end = time.monotonic()+130
                while any(t.read16(sy['Parameter']+2*a) != t.read16(sy['Old_Parameter']+2*a) for a in changed):
                    assert time.monotonic() < end, 'restored parameters not yet saved'
                    time.sleep(.2)
                row['restored_parameter_save_shadow_matches'] = True
            else:
                row['gpio'] = gpio(t)
                row['unit_latch'] = t.read8(sy['OutdoorAllCompFaultLatched'])
                row['unit_fault'] = t.read8(sy['UnitLevelFault'])
                row['ambient_offset'] = words(1586, 1)[0]
                assert row['unit_latch'] == row['unit_fault'] == 0 and not any(row['gpio'][:6]+row['gpio'][7:8])
                assert row['ambient_offset'] == b['ambient_offsets_before'][name[-1]]
            q['boards'].append(row)
    checks['three_boards_restored'] = len(q['boards']) == 3
    checks['source_matches_manifest'] = inventory() == json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))['source_inventory']
    q['passed'] = all(checks.values())
    q['finished'] = d.now()
    (DAY/'独立板测分析及最终恢复.json').write_text(json.dumps(q, ensure_ascii=False, indent=2), 'utf8')
    assert q['passed'], q['checks']
    manifest_path = OUT/'PRODUCTION/manifest.json'
    manifest = json.loads(manifest_path.read_text('utf8'))
    manifest.update(flashed=True, hardware_input_simulation_passed=True,
        deployment_record=str(DAY/'烧录记录.json'), board_acceptance_record=str(DAY/'独立板测分析及最终恢复.json'))
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), 'utf8')
    report = DAY/'修复及测试报告.md'
    text = report.read_text('utf8')
    text = text.replace('本轮仅修改、构建及ARM离线验证，未连接台架、未烧录、未做板测。',
        '已完成构建、ARM离线验证、两台316烧录和板上输入模拟验收，具体见末节及原始记录。')
    text = text.replace('manifest.json绑定源码清单及AXF/HEX哈希，flashed=false。',
        'manifest.json绑定源码清单及AXF/HEX哈希，已补充烧录及板测验收记录。')
    text = text.replace('待烧录后验证：两块316分别模拟全部压机故障，一路/全部排故后的输出保持，未排故复位拒绝，正常330[524]复位后的反馈及原保护启动流程。',
        '两块316的全部压机故障、一路/全部排故后的输出保持、未排故复位拒绝、正常330[524]复位反馈及原保护启动流程，后续板测已覆盖。')
    text += '\n## 后续烧录与板上输入模拟验收\n\n'
    text += f"完成时间：{q['finished']}。两台316均烧录V12.66并全量回读校验；330仍为V10.90，未重烧。\n\n"
    text += '单路低压：两台板均仅停止对应压机，健康伙伴保持；排故后单项自动消警，不产生整机锁定。两台板各自的压机2排气探头故障也分别确认健康压机1继续运行。\n\n'
    text += '全故障：两台板的两路低压，以及分别对两台板注入两路排气探头故障，共四组外机全故障场景通过。均验证异常时复位拒绝、仅一路排故后仍锁定、全部单项消警后125秒不复位仍锁定，正常330[524]重新复位才解除，随后按原保护重载。逐台探头试验期间，另一台外机健康输出保持。\n\n'
    text += '| 场景 | 保持起点 | 保持终点 | 首末样本跨度秒 | 结果 |\n|---|---|---|---:|---|\n'
    for case in q['cases']:
        if '125s' in case['label']:
            text += f"|{case['label']}|{case['first_at']}|{case['last_at']}|{case['span_s']}|通过|\n"
    text += '\n原参数及环境温度偏移已恢复、保存影子一致；最终正常停机、单项故障及整机锁定为0、330报警输出为0。全部八路外机DO转换及采样间隔见全部外机DO时序.csv。\n\n'
    text += '本次是动力负载断开后的板上输入模拟、GPIO及真实Modbus网关回读验证；不替代实际带冷媒压机、继电器触点、电压和阀机械位置验收。\n'
    report.write_text(text, 'utf8')
    print('V12.66 BOARD INDEPENDENT ACCEPTANCE PASS', q['checks'], q['finished'], flush=True)


if __name__ == '__main__':
    main()
