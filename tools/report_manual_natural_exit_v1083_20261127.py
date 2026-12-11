"""Independent review: no exit command, time/fin stimuli and actual outputs."""
import csv
import json
from build_manual_defrost_v1083_20261127 import DAY
from report_defrost_supplement_20261127 import analyze

DAY=DAY/'手动进入自动退出补测'
def main():
    q=json.loads((DAY/'补测结果.json').read_text('utf8'))
    assert q.get('finished') and q.get('restored') and q.get('sequence_completed')
    assert not q.get('error') and not q.get('cleanup_error')
    assert len(q['manual_commands'])==2 and all(v['value']==1 and v['acknowledged'] for v in q['manual_commands'])
    bs=[analyze(p) for p in DAY.glob('316*_原始采样.jsonl')]
    cs={b['last']['station']:b['cycles'][0] for b in bs}
    assert all(len(b['cycles'])==1 and not b['fault_edges'] for b in bs)
    for c in cs.values():
        assert c['observed_phase_sequence']==[1,2,0]
        assert c['active_outputs_passed'] and c['recovery_outputs_passed'] and c['full60s_recovery_passed']
    timed=cs[4];temp=cs[1]
    actual=timed['recovery_entry']['t']-timed['entry']['t']
    assert 118.5<actual<121.5 and timed['max_runtime']==[120,120]
    assert all(v==100 for v in timed['last_active']['published'][11:13])
    assert not any(timed['recovery_entry']['gpio'][:2])
    relevant=[e for e in q['input_events'] if e['station']==1 and any(v==410 for v in e['requested_temperature10'].values())]
    assert len(relevant)==2
    first=next(m for m in q['marks'] if m['label']=='fin1 above40C stops circuit1 only')
    assert first['outdoor']['1']['gpio'][:2]==[0,1]
    assert temp['recovery_entry']['t']-temp['entry']['t']<60
    audit=json.loads((DAY/'最终恢复及保存核对.json').read_text('utf8'));assert audit['passed']
    rows=[]
    with (DAY/'330同步采样.jsonl').open(encoding='utf8') as f:
        for l in f:rows.append(json.loads(l))
    feedback={}
    for u,c in cs.items():
        four=[z for z in rows if c['entry']['t']<=z['t']<c['recovery_entry']['t'] and z['unit_mirrors'][str(u)][5:7]==[4,4]]
        zero=[z for z in rows if c['recovery_entry']['t']<=z['t']<=c['idle']['t']+10 and z['unit_mirrors'][str(u)][5:7]==[0,0]]
        assert four and zero
        feedback[u]=dict(first_both4=four[0]['at'],first_both0=zero[0]['at'])
    r=dict(functional_passed=True,strict_full120s_accepted=actual>=120,
        retained_timing_issue='Existing global1s pulse can end duration less than1s early; not modified in this task',
        timeout=dict(configured_seconds=120,observed_seconds=actual,entry=timed['entry']['at'],
            recovery=timed['recovery_entry']['at'],max_counter=timed['max_runtime']),
        temperature=dict(first_stopped=first['at'],group_recovery=temp['recovery_entry']['at'],
            active_duration_s=temp['recovery_entry']['t']-temp['entry']['t'],threshold10=400,stimuli=relevant),
        manual_exit_commands_sent=0,feedback=feedback,boards=bs,restored=True,
        limitations='Probe GPIO latches/software AO/EEV; no physical contact/voltage/mechanical position measurements')
    (DAY/'独立验收.json').write_text(json.dumps(r,ensure_ascii=False,indent=2),'utf8')
    with (DAY/'全部DO及AO变化.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,['station','signal','before','after','previous_at','at','interval_lo_t','interval_hi_t','state'],extrasaction='ignore');w.writeheader()
        for b in bs:w.writerows(b['edges'])
    text=f'''# 手动进入后的自动退出补测

330 V10.83 / 316 V12.58，PRODUCTION正式档，实际1/4号外机。未修改固件或计时状态；仅通过COM6手动进入和模拟原始温度输入。

两次进入命令均得到应答；本轮没有发送任何化霜退出命令（值2）。

- 4号时间退出：环温8℃，两路翅片10℃，1398设2分钟，1397设40℃。{timed['entry']['at']}进入；{timed['recovery_entry']['at']}两路自动停止并恢复，首次观测间隔{actual:.3f}秒，运行计数均达到120。温度一直低于退出阈值，无故障，确认由时间退出。
- 1号温度退出：先保持两路翅片10℃，再将1路升至41℃，观察到[0,1]，另一台继续化霜；随后将2路升至41℃，两路均退出，进入恢复。化霜总时长{r['temperature']['active_duration_s']:.3f}秒，未达到120秒，确认由温度逐路退出。
- 两轮完整60秒恢复、330反馈4及退出后0、跨机互斥、原始DO/AO记录均核对。
- 正常停机后恢复测试前参数与真实输入，读回三块板镜像、正式档、门禁及保存影子通过。

结论：手动进入后，温度与时间自动结束功能存在且在板上生效。严格120秒时序仍需与既有“全局1秒脉冲导致可能提前不足1秒”问题分开看待，本次不修改此缺陷，不能宣布全部时序无问题。

原始波形为探针GPIO和软件反馈，不代表实体触点、电压或机械阀位测量。
'''
    (DAY/'补测结论.md').write_text(text,'utf8')
    print(json.dumps({k:v for k,v in r.items() if k!='boards'},ensure_ascii=False))

if __name__=='__main__':main()
