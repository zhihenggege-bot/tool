"""Independent acceptance extraction; preserves all failed runs and capture gaps."""
import csv
import hashlib
import json
from pathlib import Path

from deploy_s02_s04_20261201 import ROOT, DAY, OUT


def load(path):
    return json.loads(path.read_text('utf-8'))


def main():
    indoor_path = max(DAY.glob('330_S04_*.json'), key=lambda p: p.stat().st_mtime)
    indoor = load(indoor_path)
    assert indoor['sequence_completed'] and indoor['restored'] and not indoor.get('error')
    assert len(indoor['cases']) == 6 and all(c['passed'] for c in indoor['cases'])
    outdoor_path = max((p for p in DAY.glob('S04_fixed_REAL_*.json') if '_COM6' not in p.stem),
                       key=lambda p: p.stat().st_mtime)
    outdoor = load(outdoor_path)
    s02_path = max((p for p in DAY.glob('S02_fixed_REAL_*.json') if '_COM6' not in p.stem),
                   key=lambda p: p.stat().st_mtime)
    s02 = load(s02_path)
    for q in (outdoor, s02):
        assert q['sequence_completed'] and q['restored'] and not q.get('error')
        assert all(c['passed'] and all(c['checks'].values()) for c in q['cases'])
    pressure = [c for c in outdoor['cases'] if c['item'] == 'S04']
    indoor_loaded = [c for c in outdoor['cases'] if c['item'] == 'S04_indoor_loaded']
    assert {(c['unit'], c['system']) for c in pressure} == {(u, c) for u in (1, 2) for c in (1, 2)}
    assert len(indoor_loaded) == 1
    assert {c['system'] for c in s02['cases']} == {1, 2}
    for c in pressure:
        z = c['invalid']
        i = c['system'] - 1
        assert z['parameters'][str(610+i)] == 1 and z['gpio'][i] == 0
        assert z['sensor_status'][2+i] == 0
        assert z['parameters'][str(1444+2*i)] == z['parameters'][str(527+i)] == 9999
    for c in s02['cases']:
        assert c['firmware_elapsed_off_ms'] >= 120000
        assert 118.5 <= c['first_observed_off_seconds'] < 150

    samples = []
    reconnects = []
    for base in (outdoor_path, s02_path):
        for path in DAY.glob(base.stem + '_*.jsonl'):
            for line in path.read_text('utf-8').splitlines():
                z = json.loads(line)
                if 'probe_reconnect' in z:
                    reconnects.append(dict(source=path.name, **z['probe_reconnect']))
                    continue
                if z['unit']:
                    samples.append((path.name, z))
    with (DAY / '外机DO_AO_EEV连续时序.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['GPIO观测时间', '外机', 'Y00压机1', 'Y01压机2', 'Y02风机1低',
                         'Y03风机2', 'Y04四通阀1', 'Y05四通阀2', 'Y06', 'Y07高速',
                         'AO0', 'AO1', 'EEV1目标', 'EEV2目标', 'EEV1估计位置', 'EEV2估计位置',
                         '610低压探头1故障', '611低压探头2故障', '化霜阶段', '采样间隔秒', '来源'])
        for source, z in sorted(samples, key=lambda item: item[1]['t']):
            state = int.from_bytes(bytes(z['symbols']['PSC316DefrostState']['bytes']), 'little')
            writer.writerow([z.get('gpio_observed_at', z['at']), z['unit'], *z['gpio'], *z['DA'][:2],
                             *(z['parameters'][str(a)] for a in (805, 806, 809, 810, 610, 611)),
                             state, z.get('previous_sample_gap_s'), source])
    changes = []
    for base in (outdoor_path, s02_path):
        for unit in (1, 2):
            previous = None
            for source, z in sorted((row for row in samples if row[0].startswith(base.stem+'_')
                                    and row[1]['unit'] == unit), key=lambda item: item[1]['t']):
                if previous:
                    for channel, (old, new) in enumerate(zip(previous['gpio'], z['gpio'])):
                        if old != new:
                            changes.append(dict(unit=unit, channel=channel, before=old, after=new,
                                previous_at=previous.get('gpio_observed_at', previous['at']),
                                first_at=z.get('gpio_observed_at', z['at']),
                                uncertainty_seconds=z['t']-previous['t'], source=source))
                previous = z
    with (DAY / '外机DO启停变化.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        fields = ['unit', 'channel', 'before', 'after', 'previous_at', 'first_at', 'uncertainty_seconds', 'source']
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(changes)

    source_before = load(OUT.parent / 'source_before.json')
    source_after = load(OUT.parent / 'source_after.json')
    assert all(hashlib.sha256((ROOT / p).read_bytes()).hexdigest() == h for p, h in source_after.items())
    changed = [p for p in source_before if source_before[p] != source_after[p]]
    assert len(changed) == 9
    for path in ('PSC330RK-V10-内机/User/UserSrc/modulecontrol.c',
                 'PSC316RK-V12-外机/WELLTHINKER/User/moduleAction.c'):
        assert source_before[path] == source_after[path]
    result = dict(passed=True, indoor_stopped_cases=6, outdoor_running_pressure_cases=4,
                  indoor_running_stop_cases=1, S02_supplement_cases=2,
                  S02_off_seconds=[c['first_observed_off_seconds'] for c in s02['cases']],
                  S02_firmware_off_ms=[c['firmware_elapsed_off_ms'] for c in s02['cases']],
                  reconnects=reconnects, samples=len(samples), changed_firmware_sources=changed,
                  S06_unchanged=True, S05_retained=True,
                  sources=[indoor_path.name, outdoor_path.name, s02_path.name],
                  limitations=['GPIO latch and software EEV/AO only; isolated power loads',
                               'physical transmitter failure, voltages and cold circuit not exercised',
                               'real power-cut S07 not performed'])
    (DAY / '独立验收核对.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf-8')
    deployment = load(DAY / 'deployment.json')
    assert deployment['passed']
    bracket = load(DAY / 'S02实际输出停机区间.json')
    s02_table = '\n'.join(f'| {c["system"]}号压机 | {c["first_observed_off_seconds"]:.3f}秒 | '
                          f'{c["firmware_elapsed_off_ms"] / 1000:.3f}秒 | 通过 |'
                          for c in sorted(s02['cases'], key=lambda r: r['system']))
    report = f'''# S02／S04烧录及在线验证结果

2026-12-01。330 V10.84、两台316 V12.60，正式档1300=0。用户确认当天动力负载全部断开，只测继电器／指示灯。完成本轮范围的修复、全量编译、离线及在线验证，其他问题不能据此宣布通过。

## 根因和修改

S02根因为化霜未运行参与者的补开路径遗漏最低停机门禁。现须同时满足该路最低停机设定（正式档至少120秒）、实际输出连续关闭毫秒时长，以及原首台实际运行后30秒错峰。已有运行者保持运行。

S04根因为自定义无效输入只改变工程量，没有接入原始采样状态之外的探头故障累计；316的EEV也只检查原始采样状态。新增有效性故障谓词接入既有报警、对应系统／室内部分停机链；低压无效立即拒绝EEV使用，压力9999不再进入PT滤波换算，蒸发温度发布9999。保留原确认延时、复位与禁用策略，不新增寄存器。

详见[修复说明](修复说明与测试进度.md)、[源码差异](source_changes.diff)和[修改范围核对](修改范围与构建源码核对.json)。S05修复保留，S06不修改。两项目全量编译0错误0警告，349项S02／S04 ARM断言及102项S05对照断言通过；另有8项保护边界和3个其他330AI通道谓词对照。

## 烧录

三块板均备份原Flash／SRAM，扇区烧录后完整读回一致，版本回读正确、持久配置保持，详见[烧录记录](deployment.json)。首台316在写后读回遇USB错误，独立重连完整核对后才恢复运行，错误记录保留；未因此重复宣称整条首次脚本通过。

## S04在线结果

- 330停机对照6项通过：湿度、风量选择、风压选择各在制冷与通风模式测试。原始ADC正常、自定义故障下限高于信号时，619／617正常置位；制冷部分停机标志1，通风为0；信号恢复后的既有锁存、正常复位均通过。
- 316两台×两路运行中的低压4项通过：保留实际物理采样，只通过正常网关改变故障下限。原始SensorStatus仍0，压力与蒸发温度9999；对应610／611报警、对应压机GPIO停止，注入前运行的其他健康路保持输出。阈值逐路恢复后故障解除，四路按正常门禁重新加载。
- 330运行中的湿度1项通过：确认四路运行计数均超过185秒后提高湿度故障下限，619与部分停机标志置位，四路外机压机GPIO均关闭，室内送风保持。恢复阈值、正常复位后清除。

330原始ADC模拟已释放；316用例未写原始ADC／NTC、故障位、输出或计时器。最终恢复见[独立验收核对](独立验收核对.json)。

## S02在线结果

在1号外机交换两路验证，正常禁用目标压机使其输出关闭，再解除禁用、由仍运行伙伴申请化霜；两路均越过原先约38秒的失败点仍保持关闭，之后满足完整最低停机条件才补开。

| 对象 | 首次观测OFF→ON间隔 | 补开观测时固件连续OFF时长 | 结果 |
| --- | --- | --- | --- |
{s02_table}

**采样边界：**顺序读取各板GPIO，首次观测间隔不是精确电气边沿时间；两路GPIO观测的实际停机时长区间分别见[S02实际输出停机区间](S02实际输出停机区间.json)。因此不能将119秒首次观测差值解释为固件提前启动，也不能把快照中的固件计时称为示波器实测边沿。验收结合GPIO区间、固件连续停机毫秒量、源码门禁及120000毫秒边界ARM执行；本轮GPIO间隔本身未提供亚秒级端子验收。两路均正常手动退出、完成60秒恢复，并按原流程重新加载和正常停机。

## 记录与限制

首次外机三探针并行采集在加载时发生USB错误，未进入S04故障注入，整批不通过；正常停机／参数恢复使用COM6独立完成。之后改为单线程依次读取三探针和对齐32位读取，最终验收批次重连事件数为{len(reconnects)}，持续记录未删改。全部采样与前后变化区间导出在[DO／AO／EEV连续时序](外机DO_AO_EEV连续时序.csv)及[DO启停变化](外机DO启停变化.csv)。

本轮只确认上述条件下的控制板软件保护和GPIO锁存，未接真实压机负载，不代表触点、电压、实际阀位、冷媒系统或物理变送器断线全部验收。S07实际断电尚未执行，测试标记330[1237]=7继续保留。S05此前的孤立602短时清零仍保留复核；S01、S03、S06、S07未在本次修复。

原始用例：

- [330六项]({indoor_path.name})
- [S04运行中的四路低压及330停机链]({outdoor_path.name})
- [S02两路交换]({s02_path.name})
'''
    (DAY / '在线验收结果.md').write_text(report, 'utf-8')
    m = load(OUT / 'manifest.json')
    m['hardware_tested'] = True
    m['hardware_test_scope'] = 'S02 two actual minOFF120 supplement cases; S04 six stopped330, four running316 LP, one running330 partial stop'
    (OUT / 'manifest.json').write_text(json.dumps(m, ensure_ascii=False, indent=2), 'utf-8')
    print('Independent acceptance PASS:', json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
