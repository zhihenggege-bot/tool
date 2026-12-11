"""Independent negative-ambient manual-entry timeout acceptance and DO edges."""
import csv
import json
from pathlib import Path
from report_defrost_supplement_20261127 import analyze

DAY=Path(__file__).resolve().parents[1]/'测试证据/手动化霜负环温自然退出_20261130'
def main():
    q=json.loads((DAY/'补测结果.json').read_text('utf8'))
    assert q.get('sequence_completed') and q.get('restored') and q.get('finished')
    assert not q.get('error') and not q.get('cleanup_error')
    cmds=q['manual_commands'];assert len(cmds)==1 and cmds[0]['address']==1326 and cmds[0]['value']==1 and cmds[0]['acknowledged']
    bs=[analyze(p) for p in DAY.glob('316*_原始采样.jsonl')]
    target=next(b for b in bs if b['last']['station']==2)
    partner=next(b for b in bs if b['last']['station']==1)
    assert len(target['cycles'])==1 and not partner['cycles']
    c=target['cycles'][0];assert c['observed_phase_sequence']==[1,2,0]
    assert c['active_outputs_passed'] and c['recovery_outputs_passed'] and c['full60s_recovery_passed']
    assert not any(target['last']['gpio']) and not any(partner['last']['gpio'])
    assert not target['fault_edges'] and not partner['fault_edges']
    start=c['entry']['t'];stop=c['recovery_entry']['t'];elapsed=stop-start
    assert 178.5<elapsed<181.5 and c['max_runtime']==[180,180]
    assert c['entry']['settings'][26:28]==[2,3]
    samples=[]
    with (DAY/target['file']).open(encoding='utf8') as f:
        for l in f:
            z=json.loads(l)
            if start<=z['t']<stop:samples.append(z)
    assert all(z['published'][2]==-10 for z in samples)
    assert all(z['published'][11:13]==[100,100] for z in samples)
    assert any(125<=z['t']-start<=130 and z['gpio'][:2]==[1,1] for z in samples),'wrongly selected positive120s path'
    assert all(z['symbols']['PSC316DefrostTimedMode'][0]==0 for z in samples)
    mirror=[]
    with (DAY/'330同步采样.jsonl').open(encoding='utf8') as f:
        for l in f:mirror.append(json.loads(l))
    active=[z for z in mirror if start<=z['t']<stop and z['unit_mirrors']['2'][5:7]==[4,4]]
    after=[z for z in mirror if stop<=z['t']<=c['idle']['t']+10 and z['unit_mirrors']['2'][5:7]==[0,0]]
    assert active and after
    partner_healthy=[z for z in mirror if start+1<=z['t']<stop]
    assert all(z['outdoor']['1']['gpio'][:2]==[1,1] for z in partner_healthy)
    audit=json.loads((DAY/'最终恢复及保存核对.json').read_text('utf8'));assert audit['passed']
    r=dict(functional_passed=True,strict_full180s_accepted=elapsed>=180,
        scope='330V10.83/316V12.58 PRODUCTION; actual stations1/2; one actual COM6 manual entry, no manual exit',
        command=cmds[0],ambient10=-10,positive_minutes=2,negative_minutes=3,entry=c['entry']['at'],
        natural_exit=c['recovery_entry']['at'],observed_defrost_s=elapsed,counters=c['max_runtime'],
        recovery_ms=c['recovery_elapsed_at_idle_ms'],first330_both4=active[0]['at'],first330_both0=after[0]['at'],
        manual_exit_commands_sent=0,temperature_exit_excluded=True,fault_exit_excluded=True,
        positive120s_branch_excluded=True,healthy_unit1_kept_running=True,
        timing_issue='Existing global uc1s phase may end less than1s early; no firmware edits',
        boards=bs,restored=True,limits='GPIO latches/software AO/EEV; physical terminal/contacts/valve position not measured')
    (DAY/'独立验收.json').write_text(json.dumps(r,ensure_ascii=False,indent=2),'utf8')
    with (DAY/'全部DO及AO变化.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,['station','signal','before','after','previous_at','at','interval_lo_t','interval_hi_t','state'],extrasaction='ignore');w.writeheader()
        for b in bs:w.writerows(b['edges'])
    text=f'''# 手动化霜负环温自然退出补测（2026-11-30）

当前330 V10.83、两台316 V12.58，正式档。现场现为1/2号、330配置2台，未改拨码或站号。开测原先按历史1/4断言失败，未写板参数；重新读取确认实际1/2后适配采集和测试，保留开测前记录。

## 一轮实际结果

通过COM6写330[1326]=1进入2号化霜，没有发送值2。2号环温−1℃，两路翅片10℃，结束温度40℃；正环温1398=2分钟，负环温1399=3分钟，316读回一致。

- {c['entry']['at']}首次观察进入。
- {c['recovery_entry']['at']}首次观察两路自动关闭并进入恢复。
- 实际观测化霜{elapsed:.3f}秒，两路运行计数均180秒；超过正环温120秒后仍运行，确认采用负环温时长。
- 330[1625]/[1626]化霜时均4（首次{active[0]['at']}），退出后均0（首次{after[0]['at']}）。
- 化霜期间风机及四通阀关闭、压机均运行，1号健康机两台压机持续运行。没有温度或故障退出条件。
- 恢复首次观察为{c['recovery_elapsed_at_idle_ms']/1000:.3f}秒，满60秒后释放授权。所有DO/AO变化见CSV，EEV及原始输入见JSONL。

## 结论与保留项

负环温手动进入后按时长自动退出功能通过。严格完整180秒时序仍单列：既有全局秒脉冲计时可能提前不足1秒，本轮差值{180-elapsed:.3f}秒，未修改固件，不以功能通过覆盖此缺陷。

结束后正常停机，模拟输入撤除、参数及保存影子恢复、三块板镜像校验通过，1300=0、正式档0、所有外机DO关闭。物理触点、电压和机械阀位未测。
'''
    (DAY/'补测结论.md').write_text(text,'utf8')
    print(json.dumps({k:v for k,v in r.items() if k!='boards'},ensure_ascii=False))

if __name__=='__main__':main()
