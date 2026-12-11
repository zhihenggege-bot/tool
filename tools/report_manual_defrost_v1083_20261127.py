"""Independent acceptance of recorded COM6 commands and complete GPIO streams."""
import csv
import json
from build_manual_defrost_v1083_20261127 import DAY,OUT
from report_defrost_supplement_20261127 import analyze,LABELS

def main():
    q=json.loads((DAY/'补测结果.json').read_text('utf8'))
    assert q.get('finished') and q.get('sequence_completed') and q.get('restored')
    assert not q.get('error') and not q.get('cleanup_error')
    boards=[analyze(p) for p in sorted(DAY.glob('316*_原始采样.jsonl'))]
    cmds=q['manual_commands'];rows=[];checks=[]
    indoor=[]
    with (DAY/'330同步采样.jsonl').open(encoding='utf8') as f:
        for line in f:indoor.append(json.loads(line))
    def ck(name,v):checks.append(dict(name=name,passed=bool(v)));assert v,name
    ck('four board cases finished',len(q['cases'])==4 and all(v['passed'] for v in q['cases']))
    ck('every COM6 ACK/rejection matches expected',all(v['acknowledged']==v['expected_ack'] for v in cmds))
    for b in boards:
        u=b['last']['station'];cycles=b['cycles'];ck(f'unit{u} two complete cycles',len(cycles)==2)
        ck(f'unit{u} no outdoor fault edges',not b['fault_edges'])
        ck(f'unit{u} final all outputs off',not any(b['last']['gpio']) and not any(b['last']['AO']))
        entries=[v for v in cmds if v['value']==1 and v['acknowledged'] and (v['address']-1323)//2+1==u]
        exits=[v for v in cmds if v['value']==2 and v['acknowledged'] and (v['address']-1323)//2+1==u]
        for n,c in enumerate(cycles):
            ck(f'unit{u} cycle{n+1} phase1/2/0',c['observed_phase_sequence']==[1,2,0])
            ck(f'unit{u} cycle{n+1} stable defrost outputs',c['active_outputs_passed'])
            ck(f'unit{u} cycle{n+1} stable recovery outputs',c['recovery_outputs_passed'])
            ck(f'unit{u} cycle{n+1} complete60s recovery',c['full60s_recovery_passed'])
            on=c['entry'];off=c['recovery_entry']
            feedback=[v for v in indoor if entries[n]['t']<=v['t']<exits[n]['t']
                and v['unit_mirrors'][str(u)][5:7]==[4,4]]
            cleared=[v for v in indoor if exits[n]['t']<v['t']<c['idle']['t']+10
                and v['unit_mirrors'][str(u)][5:7]==[0,0]]
            ck(f'unit{u} cycle{n+1} 330 compressor state4 feedback',bool(feedback))
            ck(f'unit{u} cycle{n+1} 330 state0 after exit',bool(cleared))
            row=dict(unit=u,circuit=(entries[n]['address']-1323)%2+1,
                enter_address=entries[n]['address'],enter_fn=entries[n]['fn'],enter_command_at=entries[n]['at'],
                defrost_at=on['at'],enter_to_defrost_s=on['t']-entries[n]['t'],
                exit_address=exits[n]['address'],exit_fn=exits[n]['fn'],exit_command_at=exits[n]['at'],
                recovery_at=off['at'],exit_to_recovery_s=off['t']-exits[n]['t'],
                idle_at=c['idle']['at'],recovery_elapsed_ms=c['recovery_elapsed_at_idle_ms'],
                entry_gpio=on['gpio'],recovery_gpio=off['gpio'],idle_gpio=c['idle']['gpio'],
                first330_both_state4_at=feedback[0]['at'],
                first330_both_state0_after_exit_at=cleared[0]['at'])
            rows.append(row)
    audit=json.loads((DAY/'最终恢复及保存核对.json').read_text('utf8'));ck('final restoration audit',audit['passed'])
    arm=json.loads((DAY/'ARM_regression.json').read_text('utf8'))
    normal=json.loads((DAY/'ARM_normal_regression.json').read_text('utf8'))
    ck('actual ARM command checks',arm['passed']);ck('normal/factory scheduler regression',normal['passed'])
    result=dict(passed=True,checks=checks,cycles=rows,boards=boards,commands=cmds,
        arm_checks=len(arm['checks']),normal_checks=len(normal['checks']),
        limitations=['Only stations1/4 physically present;2/3 routing tested against compiled ARM',
            'GPIO latch/software AO/EEV samples; physical contacts/voltages/mechanical valve positions not measured',
            'Independent pre-existing automatic-defrost end-time issue below1s unchanged'],
        acquisition='~0.12s per probe; exact max gaps recorded per board; individual fields not atomic')
    (DAY/'最终验收.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    with (DAY/'全部DO及AO变化.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,['station','signal','before','after','previous_at','at','interval_lo_t','interval_hi_t','state'],extrasaction='ignore')
        w.writeheader()
        for b in boards:w.writerows(b['edges'])
    lines=['# 手动化霜命令修复与验收（2026-11-27）','',
        '330已更新为V10.83，316保持V12.58，均为PRODUCTION正式时序。仅改330三个源码文件，补齐写入权限、命令消费、按台号转发与事务清理。',
        '',f'实际ARM：命令接口{len(arm["checks"])}项、正常及点检通讯回归{len(normal["checks"])}项通过。',
        '',f'COM6实际命令{len(cmds)}次，应答／拒绝均符合预期。在线1、4号各两次，分别由两路按钮进入并退出；写2退出整组。540故意选2，未影响路由。',
        '', '| 外机/按钮路 | 进入地址/功能码 | 命令→化霜 | 退出地址/功能码 | 命令→恢复 | 首次观察恢复完成 |',
        '| --- | --- | --- | --- | --- | --- |']
    for r in rows:lines.append(f'| {r["unit"]}/{r["circuit"]} | {r["enter_address"]}/FC{r["enter_fn"]} | {r["enter_to_defrost_s"]:.3f}s | {r["exit_address"]}/FC{r["exit_fn"]} | {r["exit_to_recovery_s"]:.3f}s | {r["recovery_elapsed_ms"]/1000:.3f}s |')
    lines+=['','进入化霜后：两路压机保持运行，冷凝风机及四通阀关闭；退出后两路压机停止，完整执行原60秒恢复后释放授权。每个DO与AO变化的前后观测时刻见CSV；EEV目标、当前位置和温度原始采样见JSONL。',
        '', '时刻为探针首次观测，采样不是同时锁存；与命令发送的差值包含通讯、仲裁和采样误差，不是固件固定延时。',
        '', '正常停机、恢复全部测试设置与原始输入，核对三块板镜像、正式档、门禁、输出及EEPROM保存影子完成。没有更改站号。',
        '', '**保留项**：2、3号没有实体板，只完成ARM路由及离线拒绝验证；继电器触点、电压和实际阀位没有物理测量。此前自动化霜持续时间可能提前不足1秒的问题，本次未修改。']
    (DAY/'修复与验证结果.md').write_text('\n'.join(lines)+'\n','utf8')
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'));m.update(hardware_tested=True,manual_defrost_acceptance=str(DAY/'最终验收.json'))
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(m,indent=2),'utf8')
    print(json.dumps(dict(passed=True,cycles=rows,checks=len(checks)),ensure_ascii=False))

if __name__=='__main__':main()
