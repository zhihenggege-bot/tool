"""Independent evidence summary for optional temperature-probe alarm gating."""
import csv
import json
from build_optional_ntc_v1088_20261202 import R,OUT,DAY
from build_normal_stop_v1070_20261119 import inventory


def main():
    path=sorted(DAY.glob('板上验证_*.json'))[-1]
    b=json.loads(path.read_text('utf8'))
    a=json.loads((DAY/'ARM验证.json').read_text('utf8'))
    p=json.loads((DAY/'PID回归.json').read_text('utf8'))
    di=json.loads((DAY/'DI压差回归.json').read_text('utf8'))
    deploy=json.loads((DAY/'烧录记录.json').read_text('utf8'))
    final=json.loads((DAY/'最终独立核对.json').read_text('utf8'))
    assert all(q['passed'] for q in (b,a,p,di,deploy,final))
    assert len(b['cases'])==21 and b['restored'] and all(c['passed'] for c in b['cases'])
    assert b['after']['aggregate']==0 and b['after']['alarms'][5:7]==[0,0]
    assert b['after']['indoor_output'][5]==0
    previous=None;edges=[];samples=0;maxgap=0
    for line in path.with_suffix('.jsonl').open(encoding='utf8'):
        z=json.loads(line);samples+=1
        assert all(not any(v[:6]) for v in z['outdoor_gpio'].values()),z
        assert not any(v for i,v in enumerate(z['indoor_output']) if i!=5),z
        if previous:
            maxgap=max(maxgap,z['t']-previous['t'])
            for board,arr in z['outdoor_gpio'].items():
                for i,(old,new) in enumerate(zip(previous['outdoor_gpio'][board],arr)):
                    if old!=new:edges.append(dict(at=z['at'],previous_at=previous['at'],board=board,
                        output=f'Y{i:02}',before=old,after=new,sample_interval_s=z['t']-previous['t']))
        previous=z
    with (DAY/'外机DO时序.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=['at','previous_at','board','output','before','after','sample_interval_s'])
        writer.writeheader();writer.writerows(edges)
    manifest_path=OUT/'PRODUCTION/manifest.json';manifest=json.loads(manifest_path.read_text('utf8'))
    assert inventory()==manifest['source_inventory']
    before=json.loads((OUT/'source_before.json').read_text('utf8'))
    changed=[k for k,v in before.items() if manifest['source_inventory'][k]!=v]
    assert sorted(changed)==sorted(['PSC330RK-V10-内机/User/UserSrc/ErrorCheck.c','PSC330RK-V10-内机/User/UserHead/User.h']),changed
    result=dict(passed=True,version='330 V10.88 PRODUCTION /316 V12.60 unchanged',source_changed=changed,
        offline_counts=dict(optional_ntc=a['count'],PID=p['count'],DI_pressure=len(di['checks'])),
        board_cases=len(b['cases']),raw_input_injection=False,restored=b['restored'],
        gpio_samples=samples,max_sample_gap_s=maxgap,outdoor_edges=edges,
        final_faults599600=b['after']['alarms'][5:7],final_alarm861=b['after']['aggregate'],
        final_Y05_software=b['after']['indoor_output'][5],full_flash_readback_bytes=deploy['verified_bytes'],
        actual_live_scope='机组始终停机；真实未接入NTC2/3；配置由正常Modbus写入；正常故障链自行执行。GPIO锁存和软件输出，不代表实体触点、电压或带负载运行验收。')
    (DAY/'验收摘要.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    rows=['| 板测配置 | 预期600／599 | 实测 | 结论 |','|---|---|---|---|']
    for c in b['cases']:
        rows.append(f"| {c['label']} | {c['expected']} | {c['actual']} | 通过 |")
    text='''# 可选新风／预热后温度探头报警修复

330 V10.88正式档已烧录，完整回读一致；两台316仍为V12.60。

## 原因及修改范围

原SensorErrAction仅在手动探头禁用位置位时，才跳过未使用NTC2／NTC3的故障；禁用位为0时，未配置的探头断线仍置599／600，并由汇总计入Y05。

本次仅在ErrorCheck.c的故障检测循环中，复用现有IndoorNtcRequired，清除未使用NTC2／NTC3的故障计时和锁存；另更新版本号。不修改换算、温度原始诊断、PID、预热算法、压机启停、EEV、风机、四通阀或316源码。

功能启用后仍执行原故障确认、停机保护及故障复位要求。通道禁用位不能屏蔽必需探头。关闭最后一个使用该探头的功能后，此项故障清除；重新启用从零确认故障时间。

## 验证

- 当前ARM专项97项、PID回归308项、DI／压差回归186项全部通过。
- 板测21项全部通过，使用当前真实无效NTC输入，无原始采样、故障、输出、需求或计时强制写入，无故障复位。
- 原配置、环境温度压机控制、DA8防冻、环境温度预热、预热后PID、三种焓差风阀及必需探头禁用位组合均覆盖。
- 必需探头信号恢复后的锁存／正常复位行为和完整5秒确认在ARM中验证；本次板测始终停机，在线确认的是故障链及停机保护标志，不声称完成带负载停机试验。
- 参数已恢复，并独立核对保存状态、保存影子与烧录前设置。当前599=0、600=0、861=0、Y05软件输出=0。
- 两台外机所有DO逐次采样；压机、风机、四通阀GPIO始终为0。实体触点、电压未在本次验收范围。

## 板测明细

'''+ '\n'.join(rows)+'\n\n原始时间戳及所有DO记录见板上验证JSONL；变化边沿见外机DO时序.csv。\n'
    (DAY/'修复与测试报告.md').write_text(text,'utf8')
    manifest.update(hardware_tested=True,hardware_test_scope='21 stopped physical-missing-NTC configuration cases; GPIO observations; settings restored; no raw/output/fault injection')
    manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
