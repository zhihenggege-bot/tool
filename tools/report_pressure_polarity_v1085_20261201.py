"""Extract independent board acceptance, preserve prior failures and raw evidence."""
import csv
import hashlib
import json
from pathlib import Path

import deploy_pressure_polarity_v1085_20261201 as deploy

ROOT=deploy.ROOT;DAY=deploy.DAY;OUT=deploy.OUT


def load(p):return json.loads(p.read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    runs=[(p,load(p)) for p in DAY.glob('在线极性验证_*.json')]
    path,q=max(((p,q) for p,q in runs if q.get('passed')),key=lambda x:x[0].stat().st_mtime)
    assert q['sequence_completed'] and q['restored'] and q['save_task_idle_shadow_matches']
    assert not q.get('error') and not q.get('cleanup_error')
    complete={}
    for source,run in sorted(runs,key=lambda x:x[0].stat().st_mtime):
        for c in run['cases']:
            if c.get('passed'):
                complete[c['channel'],c['repeat']]=(source,c)
    assert set(complete)=={(ch,i) for ch in (14,15) for i in (1,2)}
    accepted=[c for source,c in complete.values()]
    for c in accepted:
        assert c['passed'] and all(c['checks'].values())
        assert c['elapsed_fan_to_trip_ms']>=70000 and c['elapsed_bad_to_trip_ms']>=10000
        alarm=str(913 if c['channel']==14 else 912)
        assert c['trip']['parameters'][alarm]==1 and c['healthy_latched']['parameters'][alarm]==1
        assert c['reset']['parameters'][alarm]==0
        assert c['stopped']['output'][5]==1 and not any(c['stopped']['output'][i] for i in (3,6))
    image=load(OUT/'manifest.json')
    assert image['flashed'] and image['hardware_tested']
    assert all(sha(ROOT/p)==h for p,h in image['source_inventory'].items())
    assert all(sha(OUT/p)==h for p,h in image['artifacts'].items())
    gui=load(DAY/'监控实际按钮在线验证.json')
    assert gui['passed'] and gui['restored'] and len(gui['cases'])==4
    assert all(c['passed'] for c in gui['cases'])
    samples=[]
    for source in sorted({source for source,c in complete.values()}):
        samples.extend(json.loads(line) for line in source.with_suffix('.jsonl').read_text(encoding='utf-8').splitlines())
    with (DAY/'压差输入_报警_外机输出时序.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream)
        writer.writerow(['时间','固件毫秒','阶段709','386','396','397','X14原始','X15原始',
            'X14极性后','X15极性后','1362滤波后','1363滤波后','912','913','Y03送风','Y06回风','Y05报警',
            '1号Y00','1号Y01','1号Y02','1号Y03','1号Y04','1号Y05','1号Y06','1号Y07',
            '2号Y00','2号Y01','2号Y02','2号Y03','2号Y04','2号Y05','2号Y06','2号Y07','采集耗时秒','外机证据来源'])
        for z in samples:
            p=z['parameters'];g=z['outdoor_gpio']
            evidence='live316GPIO'
            if not g:
                g={'316_WJ1':z['outdoor_feedback']['1'],'316_WJ2':z['outdoor_feedback']['2']}
                evidence='Modbus software feedback'
            writer.writerow([z['at'],z['tick'],*(p[str(a)] for a in (709,386,396,397)),*z['input'][12:14],
                z['X14'],z['X15'],*(p[str(a)] for a in (1362,1363,912,913)),
                *(z['output'][i] for i in (3,6,5)),*g['316_WJ1'],*g['316_WJ2'],z['capture_seconds'],evidence])
    rows=[]
    for source,c in complete.values():
        rows.append(dict(channel=c['channel'],repeat=c['repeat'],fan_on=c['fan_on']['at'],
            alarm_first_observed=c['trip']['at'],fan_to_alarm_ms=c['elapsed_fan_to_trip_ms'],
            continuous_bad_to_alarm_ms=c['elapsed_bad_to_trip_ms'],
            fans_off_Y05_on=c['stopped']['at'],reset_cleared=c['reset']['at'],
            source=source.name,outdoor_capture=c.get('outdoor_capture','live316GPIO'),passed=True))
    failed=[dict(file=p.name,error=q.get('error'),restored=q.get('restored'),cleanup_error=q.get('cleanup_error'))
            for p,q in runs if not q.get('passed')]
    result=dict(passed=True,production='330 V10.85; two316 V12.60 unchanged',cases=rows,
        gui_button_actions=4,samples=len(samples),prior_failed_attempts=failed,
        final_restored=True,save_task_idle_shadow_matches=True,final_configuration=q['final']['parameters'],
        USB_recovery=load(DAY/'USB中断后独立串口恢复.json'),
        limitations=['Same connected rawDI=1; HMI polarity reversal simulates fault/normal, not physical contact change',
                     'Ventilation: outdoor compressor/fan/four-way outputs OFF throughout, not running-compressor shutdown board acceptance',
                     'GPIO latch and software output only; no physical voltage/contact measurement',
                     'EEPROM shadow checked, no actual power cut'])
    (DAY/'板测独立验收.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    table='\n'.join(f"| X{c['channel']} | {c['repeat']} | {c['continuous_bad_to_alarm_ms']/1000:.3f}秒 | {c['alarm_first_observed'][11:23]} | 通过 |" for c in rows)
    text=f'''# 330 V10.85烧录与压差极性在线验证

2026-12-01，用户确认动力负载断开、仅测继电器／指示灯的台架。330烧录V10.85正式档，两台316仍为V12.60。完整Flash读回一致、版本核对通过，烧录前后设置无非预期变化。1300全程0。

通过普通Modbus手动写396／397反转极性，真实DI保持原接线（原始X14／X15均1）；未写原始DI、故障位、输出、运行阶段或计时器。极性设1时故障输入触发，设0时正常，实际1362／1363滤波输入及912／913分别核对。

## 四轮板测

| 通道 | 轮次 | 连续故障计时至首次观测报警 | 首次报警时间 | 结果 |
| --- | --- | --- | --- | --- |
{table}

两通道各两轮均验证：正常连续10秒确认；60秒前异常不报；60秒后故障连续完整10秒才置位；对应912／913独立报警；Y05软件输出1，室内送／回风软件输出关闭、709归0；信号恢复不自动清除锁存，经524正常复位才解除。每个通道第1轮追加短故障及中断重新计时。次轮启动也确认复位后重新走正常流程。

上表为固件毫秒计时和离散采样首次观测，不是示波器触点边沿。通风模式下前三个完成用例的外机压机／风机／四通阀GPIO保持OFF；回风第2遍独立补测改为330探针和Modbus软件反馈，外机软件输出保持OFF，不能称为该轮外机GPIO实测。完整逐点时序及证据来源见CSV。本轮没有启动压机，因此不宣称运行中外机停机已另做板测。内外机停机命令链已有本版ARM专项断言。

## 监控实际按钮

真实Tk界面连接COM6，调用界面396／397的“反转”按钮，每路反转两次，共4次；写后回读、下一轮轮询确认、输入3秒滤波刷新、常开／常闭文字及保持停机无确认报警均通过。结束恢复按钮测试前极性。此项使用实际按钮处理函数和真实协议，不是只做模拟客户端测试。

## 恢复与保留

全部正常停机后恢复原模式、风机配置、延时和极性；398=0、709=0、1300=0、912／913及Y05软件输出0。原396／397均1，原386=2；当前接线闭合输入会显示触发，但停机时不新增压差报警。主参数EEPROM保存任务空闲、影子与运行值一致，330最终完整Flash再读回一致；未执行实际断电。

首轮脚本漏算原132=30秒回风启动延时，等待启动完成仅25秒而超时；当时压差正常确认已10秒，无压力报警。该失败完整保留，正常停机及参数恢复通过。随后仅临时将132设0进行专项，固件未变，四轮正式60／10秒通过；最终132已恢复。不得将该首次脚本超时记成通过或新增固件缺陷。

后续批次完成送风两遍、回风第1遍后，在回风第2遍启动过程中发生316探针USB输入输出错误，结束采集及原清理采样均中断。独立COM6正常停机、原参数恢复和故障复位核对通过（见USB中断后独立串口恢复.json）。保留整批不通过状态及前三个已完成用例；最后一遍另以330探针和正常Modbus独立补完，未修改固件或跳过60／10秒时序。

本轮无实体电压、触点或负载验收；不能将软件输出和GPIO采样扩大为整机验收。
'''
    (DAY/'烧录与板测结果.md').write_text(text,encoding='utf-8')
    print('INDEPENDENT PRESSURE BOARD ACCEPTANCE PASS',len(samples),'samples',flush=True)


if __name__=='__main__':main()
