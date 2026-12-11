"""Independent summaries of live board checks and real power-retention readback."""
import csv,json
from pathlib import Path
from online_ai_config_power_20261130 import DAY,inventory

FIELDS=['使能','信号类型','信号下限','信号上限','工程下限','工程上限','副工程下限','副工程上限','校准偏移','断线判据','单位代码','小数位']

def main():
    q=json.loads((DAY/'在线检查.json').read_text('utf8'))
    assert inventory()==q['source_inventory']
    unique={c['name']:c for c in q['checks']}
    completed={(c['unit'],c['channel']) for c in unique.values() if c.get('passed') and c['name'].endswith(' restored original')}
    assert len(completed)==13 and q.get('matrix_completed')
    power=bool(q.get('power_checked'));restored=bool(q.get('restored'))
    if power:
        assert (DAY/'用户实际断电确认.json').exists()
        assert not q['power_readback_mismatches']
        assert len([c for c in unique.values() if c['name'].startswith('postboot ') and c['passed']])==13
    if restored:
        for u in (0,1,2):
            wanted=q['base_cfg_for_report'][str(u)] if 'base_cfg_for_report' in q else None
            if wanted is not None:assert q['final']['boards'][str(u)]['cfg']==wanted
    summary=dict(matrix_completed=True,channels_completed=13,checks=len(unique),
        passed_checks=sum(bool(c['passed']) for c in unique.values()),failed_checks=[c for c in unique.values() if not c['passed']],
        findings=q['findings'],real_power_checked=power,configuration_words_checked=156 if power else 0,
        original_restored=restored,firmware_changed=False,source_unchanged=True,
        limits='Real boards, normalCOM6 writes, raw ADC input retained, read-only SWD. Mapping/range/offset logic verification; not physical0/10V,4/20mA accuracy or loaded control acceptance. No all-parameter/all-combination claim.')
    raw=[json.loads(line) for line in (DAY/'在线原始采样.jsonl').read_text('utf8').splitlines()]
    verified_findings=[]
    for finding in q['findings']:
        u,ch=finding['unit'],finding['channel'];tag=f'unit{u}/AI{ch}'
        before=next(z for z in raw if z['label']==tag+' before disable')
        after=next(z for z in raw if z['label']==tag+' disabled final')
        a=after['boards'][str(u)];old=before['boards'][str(u)]
        assert old['faults'][6+ch]==0 and a['faults'][6+ch]==1
        assert a['cfg'][12*ch]==0 and a['sensor_status'][ch]==0
        # First runner's wire-order sample is retained; onlyAI0 was accepted
        # before the address-order correction, so its index remains zero.
        index=ch if 'display_address_map' in a else (0 if ch==0 else 2)
        assert a['display'][index]==9999
        verified_findings.append(dict(unit=u,channel=ch,at=after['at'],before=before['at'],
            raw=a['raw_after'][ch],sensor_status=a['sensor_status'][ch],
            invalid_engineering=a['display'][index],fault606or607=a['faults'][6+ch]))
    assert len(verified_findings)==4
    summary['independent_raw_findings']=verified_findings
    decision=DAY/'用户确认_Ⅱ型高压AI必须启用.json'
    if decision.exists():
        summary['user_disposition']=json.loads(decision.read_text('utf8'))
    if restored:
        assert not any(q['final']['boards']['0']['faults'])
        for u in (1,2):assert not any(q['final']['boards'][str(u)]['faults'])
    (DAY/'验收汇总.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
    if q.get('power_target'):
        original=q['original']['all_parameters'];base={int(a)+i:v for a,vs in original.items() for i,v in enumerate(vs)}
        rows=[]
        for u in (0,1,2):
            a=1229 if u==0 else 2680+(u-1)*49
            actual=q['power_after']['boards'][str(u)]['cfg'] if power else [None]*len(q['power_target'][str(u)])
            final=q['final']['boards'][str(u)]['cfg'] if restored else [None]*len(actual)
            for i,w in enumerate(q['power_target'][str(u)]):
                old=base[a+i];old=old-65536 if old>=32768 else old
                rows.append(dict(board='330' if u==0 else f'316_{u}',channel=i//12,field=FIELDS[i%12],
                    hmi_address=a+i,original=old,power_target=w,after_power=actual[i],restored=final[i],
                    intentionally_changed=old!=w,power_match=None if not power else w==actual[i],restore_match=None if not restored else old==final[i]))
        if power:assert all(r['power_match'] for r in rows)
        if restored:assert all(r['restore_match'] for r in rows)
        with (DAY/'逐字参数与断电恢复对照.csv').open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,list(rows[0]));writer.writeheader();writer.writerows(rows)
        summary['intentionally_changed_words']=sum(r['intentionally_changed'] for r in rows)
        (DAY/'验收汇总.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
    lines=['# AI禁用、量程、工程量、偏移及断电保存在线测试（2026-11-30）','',
        '330 V10.83、两台316 V12.59正式档。实际台号1/2，13路AI。固件未改、未烧录、未使用调试复位。机组全程停机，1300=0；配置经COM6写330再由网关下发316，SWD只读。原始输入来自台架实际ADC，没有改AI、ADC、SensorStatus、故障、计时或输出RAM。',
        '', '## 在线换算范围', '',
        '- 逐路使能/禁用及恢复；信号范围改变、低端和高端夹限、工程范围含负下限、偏移+37/−41、原配置恢复。330AI3同时核对主/副工程量。',
        '- 13路上述矩阵均执行完成。合法换算检查通过；高压AI禁用的保护处理另列失败，不能宣布禁用全部通过。',
        '- 工程值按采集前后的实际AI原始值和当前配置独立计算，采用整数截断、当前固件夹限，保留有限采样间隔和容差；没有将输入端真实电压/电流的准确度当作已验收。',
        '', '## 已确认问题', '',
        '316Ⅱ/Ⅲ型高压AI禁用时，换算返回9999；原始ADC状态仍正常，模拟高压保护仍比较9999>压力上限，约2秒后置位606/607。无效值也进入故障复位保留条件。当前ARM12组对照复现，未修改固件。']
    for f in q['findings']:
        u,ch=f['unit'],f['channel'];hmi=2022+(u-1)*128+6+ch
        lines.append(f'- {u}号AI{ch}：330使能地址{2680+(u-1)*49+12*ch}，316故障{606+ch}/330镜像{hmi}由{f["before"]}变{f["after"]}；工程值{f["engineering"]}、ADC状态{f["raw_sensor_status"]}。')
    lines+=['', '## 实际断电保存', '',
        ('用户已实际将330和两台316断电、再上电。重启后先读取原始保留值，156个配置字与断电前目标一致，随后13路重新启用的换算检查通过。' if power else '尚待用户实际断电；保存影子/空闲状态核对不替代真实断电。'),
        ('原配置已逐字恢复并核对保存状态，输入未更改，机组保持停机。' if restored else '原参数已完整备份；最终恢复尚待重启核对完成。'),
        '', '## 原始失败与脚本修正', '',
        '保留首轮脚本错误：316发布压力顺序是HP1/LP1/HP2/LP2，不能按AI0/AI1/AI2/AI3直接读取。正确AI顺序地址为1443/1445/1444/1446；修正后从未完成通道续测，不重跑已通过通道。此脚本错误不计作固件换算缺陷，高压AI0禁用触发606的证据不受影响。',
        '写入等待改为逐字段核对316实际写/回读任务完成，每组结束核对完整330镜像；保留所有中间记录，不更改固件调度。',
        '', '## 边界', '',
        '本轮不覆盖未接3/4号板、NTC校准、DI接点、所有非法量程组合、真实传感器多点精度及带载保护停机。参数保存与功能报警处理分别判定。']
    if decision.exists():
        lines+=['', '## 用户后续确认（2026-11-30，优先于上面的原测试分类）', '',
            '用户原话：“这个不用管 2型必须要装高压传感器”。Ⅱ型高压传感器必须安装且对应AI保持启用；本轮禁用后的报警现象按用户要求保留，不改固件、不列为Ⅱ型待修复缺陷。原始失败判据及采样记录保留，不改写成测试通过；合法启用配置下的换算和实际断电保存结论不变。此确认只记Ⅱ型，不另行扩大机型范围。']
    (DAY/'在线测试与断电保存结论.md').write_text('\n'.join(lines)+'\n','utf8')
    print(json.dumps({k:v for k,v in summary.items() if k not in ('failed_checks','findings')},ensure_ascii=False))

if __name__=='__main__':main()
