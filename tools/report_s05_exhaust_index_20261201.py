"""Read-only independent checks and report generation for completed S05 board run."""
import csv
import hashlib
import json

from deploy_s05_exhaust_index_20261201 import DAY, ROOT, PACKAGE


def main():
    paths = sorted(DAY.glob('board_S05_*.json'), key=lambda p: p.stat().st_mtime)
    runs = [(p, json.loads(p.read_text('utf-8'))) for p in paths]
    selected = {}
    for path, run in runs:
        for board in run['boards']:
            unit = board['unit']
            cases = [r for r in run['cases'] if r['unit'] == unit]
            if (len(cases) == 6 and all(r['passed'] for r in cases)
                    and board.get('raw_stimulus_released')):
                selected[unit] = (path, run, board, cases)
    assert set(selected) == {1, 2}, 'Both stations require complete independently restored case sets'
    q = dict(cases=[r for _, _, _, cases in selected.values() for r in cases],
             boards=[board for _, _, board, _ in selected.values()])
    deployment = json.loads((DAY / 'deployment.json').read_text('utf-8'))
    assert deployment['passed']
    assert len(q['cases']) == 12
    expected = {(u, c, condition) for u in (1, 2) for c in (1, 2)
                for condition in ('healthy_high', 'fin_fault_high', 'exhaust_fault')}
    assert {(row['unit'], row['system'], row['condition']) for row in q['cases']} == expected
    for row in q['cases']:
        assert row['passed'] and all(row['checks'].values())
        comp = row['system'] - 1
        for sample in row['tail']:
            assert sample['parameters'][str(602 + comp)] == int(row['condition'] != 'exhaust_fault')
            assert sample['sensor_status'][9 + comp] == int(row['condition'] == 'exhaust_fault')
            if row['condition'] == 'fin_fault_high':
                assert sample['sensor_status'][7 + comp] == 1
                assert abs(sample['parameters'][str(1433 + comp)] - 1200) <= 5
            if row['condition'] == 'exhaust_fault':
                assert sample['parameters'][str(615 + comp)] == 1
    samples = []
    used_paths = {path for path, _, _, _ in selected.values()}
    for file in sorted({file for path in used_paths for file in DAY.glob(path.stem + '_*.jsonl')}):
        for line in file.read_text('utf-8').splitlines():
            row = json.loads(line)
            assert not any(row['gpio'][i] for i in (0, 1, 2, 3, 4, 5, 7))
            samples.append(row)
    assert {row['unit'] for row in samples} == {1, 2}
    with (DAY / '板测DO_AO及故障时间记录.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['时间', '外机站号', '原始NTC模拟有效', '压机1', '压机2', '风机1低速',
                         '风机2', '四通阀1', '四通阀2', 'Y06', 'Y07', 'AO0软件值', 'AO1软件值',
                         '602排气高温1', '603排气高温2', '615排气探头1', '616排气探头2',
                         '1433排气1_0.1℃', '1434排气2_0.1℃', 'NTC模拟输入间隔秒'])
        for row in sorted(samples, key=lambda r: r['t']):
            writer.writerow([row['at'], row['unit'], row['acquisition_stimulus_active'],
                             *row['gpio'], *row['DA'],
                             *(row['parameters'][str(a)] for a in (602, 603, 615, 616, 1433, 1434)),
                             row['stimulus_gap_s']])
    for row in q['boards']:
        final = row['final_physical_inputs']
        assert not final['acquisition_stimulus_active']
        assert not any(final['parameters'][str(a)] for a in range(600, 628))
    (DAY / '板测独立核对.json').write_text(json.dumps(dict(
        passed=True, board_runs=[p.name for p in sorted(used_paths)],
        failed_runs_retained=[p.name for p, r in runs if r.get('error')],
        cases=12, stations=[1, 2], circuits=4,
        capture_samples=len(samples), max_stimulus_gap_s=max(r['stimulus_gap_s'] for r in samples),
        outputs_stayed_stopped=True, raw_stimulus_released=True,
        outdoor_faults_600_to_627_clear=True,
        limitation='Stopped board raw NTC simulation; no loaded compressor trip or physical contact/voltage measurement'),
        ensure_ascii=False, indent=2), 'utf-8')
    table = []
    for u in (1, 2):
        for c in (1, 2):
            table.append(f'| {u}号 | {c}路 | 通过，602／603对应置位 | 通过，排气高温仍置位 | 通过，615／616对应置位 |')
    links = '\n'.join(f'- [在线用例原始记录]({p.name})' for p in sorted(used_paths))
    diagnostic = max(DAY.glob('transient_diagnostic_*.json'), key=lambda p: p.stat().st_mtime)
    diag = json.loads(diagnostic.read_text('utf-8'))
    assert diag['passed'] and not diag.get('cleanup_error')
    diag_rows = [json.loads(line) for line in diagnostic.with_suffix('.jsonl').read_text('utf-8').splitlines()]
    fin_high = [r for r in diag_rows if r['requested_ntc'].get('1') == 'fault'
                and r['requested_ntc'].get('3') == 1200
                and r['parameters']['1433'] == 1200]
    assert len(fin_high) >= 80 and all(r['parameters']['602'] == 1 for r in fin_high)
    report = f'''# S05烧录及板上复测

2026-12-01，用户授权“烧录在线验证！”。仅烧录S05两处索引修复到两台316；330未烧录。沿用当天用户确认：动力负载全部断开，只测继电器／指示灯。

## 烧录

两台316均完成原Flash／SRAM备份、扇区烧录及Flash逐字节读回；每台核对83692个HEX有效字节，均与候选固件一致。站号分别为2（316_WJ1）、1（316_WJ2）；未更改站号。所核对的保护、外机配置、AI配置、NTC校准及正式档参数均保持原值，详见[烧录记录](deployment.json)。

内嵌版本仍为12.59；本次仅两处源码替换，没有修改版本常量。须按候选产物SHA256识别：HEX `db757913a841b356c28a5cb9e77965cbcb86c7260499a38d7df0d55ecf963ff7`，AXF `3af94d64e13d0f1f16acc4529603dfd962002f68aece42f9aff1770acad74efc`。

## 在线结果

正常模式1300=0，机组始终停机。逐台通过ST-Link模拟原始NTC采样、滤波输入，实际固件主循环完成温度换算及保护判断；未强写温度显示、故障位、压机命令或GPIO。复位走330[524]正常HMI入口。共两台、四路、每路三种条件，12项通过。

| 外机 | 系统 | 排气120℃、翅片正常 | 排气120℃、对应翅片故障 | 排气探头自身故障 |
| --- | --- | --- | --- | --- |
{chr(10).join(table)}

核心复现对照：修改前对应翅片故障会屏蔽排气高温检测；修改后四路均能在排气探头正常、120℃条件下报高温。排气探头自身故障时，不再按无效温度误判排气高温，独立探头故障正常报警。每项末段连续采样均满足预期，健康伙伴的排气高温位保持0。

## 首次中断与专项复核

首次脚本完成2号外机6项并恢复物理输入后，在1号外机一号系统的“翅片故障＋排气120℃”中观测到602先置位、短时清零、再置位，导致连续末段判据失败；该整条脚本未通过，失败JSON及JSONL全部保留，不能把它写成完整12项通过。

随后仅加强测试工具：缩短原始NTC滤波输入刷新间隔，增加保护累计计数及NTC原始值记录；未再改固件。专项先等待正常复位通讯结束，单独保持排气120℃，再加入翅片故障且不再发复位，持续25秒期间602保持置位；恢复健康输入后报警解除。随后重新执行1号外机完整6项，独立核对采用该次1号结果与首次已完整恢复的2号6项。

**首次短时清零的根因尚未完全确认。**加密模拟及专项未复现，不足以确定是输入模拟瞬态或复位通讯影响，也不能据此宣称该孤立现象已彻底解决。S05错误索引本身的四路修复结果有独立证据；该短时清零另外保留复核。详见[专项记录]({diagnostic.name})。

记录覆盖{len(samples)}条采样；[DO、AO及故障时间记录](板测DO_AO及故障时间记录.csv)保存每次采样时刻和输出。压机、风机及四通阀GPIO始终关闭；待机Y06预热允许按原逻辑动作。全程没有启动或卸载过程，不把本轮说成带载高温停压机验收。

## 恢复与边界

两台均已释放NTC模拟、恢复物理采样，并通过正常入口复位；最终316[600～627]全部为0。测试前后核对的330参数一致，先前S07断电测试标记330[1237]=7保持原状。本次没有做S07断电试验，不据316烧录复位判断实际断电保存通过。

S05源码修复、102项离线ARM断言及本次12项在线输入模拟验证完成。其他安全问题不在此次修改范围，S06继续保留、暂不修改。GPIO锁存／软件AO不等于实体触点、电压或带冷媒压机工况。

{links}
- [独立核对](板测独立核对.json)
- [源码修复及离线报告](修复与离线验证.md)
'''
    (DAY / '烧录与板测结果.md').write_text(report, 'utf-8')
    manifest_path = PACKAGE / 'manifest.json'
    manifest = json.loads(manifest_path.read_text('utf-8'))
    manifest['hardware_tested'] = True
    manifest['hardware_test_scope'] = 'S05 stopped-board raw NTC input simulation:12 cases,2 boards/4 circuits'
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), 'utf-8')
    evidence = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in DAY.iterdir() if p.is_file() and p.name != 'evidence_sha256.json'}
    (DAY / 'evidence_sha256.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2), 'utf-8')
    print('S05 independent checks and board report PASS; samples:', len(samples), flush=True)


if __name__ == '__main__':
    main()
