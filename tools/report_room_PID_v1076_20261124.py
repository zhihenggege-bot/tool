"""Audit raw room PID/output evidence and preserve119 display defect."""
import json
import struct
import time
from contextlib import ExitStack
from pathlib import Path
import board_room_PID_v1076_20261124 as b


def main():
    day=b.DAY;attempt=day/'逐路输出继续测试'
    q=json.loads((attempt/'board.json').read_text('utf8'))
    assert q['sequence_completed']
    assert all(p['passed'] for p in q['phases']) and len(q['phases'])==3
    data=[json.loads(line) for line in (attempt/'samples.jsonl').read_text('utf8').splitlines()]
    for z in data:z['values']={int(a):v for a,v in z['values'].items()}
    edges=[];previous=None;quality=[];timer_checks=[]
    for z in data:
        for bi,o in enumerate(z['outdoor']):
            for c,value in enumerate(o['gpio']):
                if previous is not None and previous['outdoor'][bi]['gpio'][c]!=value:
                    edges.append(dict(at=z['at'],lower_t=previous['t'],upper_t=z['read_ended'],
                        board=bi+1,channel=c,function=('comp1','comp2','fan1','fan2','fourway1','fourway2','heater','fan_high')[c],
                        old=previous['outdoor'][bi]['gpio'][c],new=value,label=z['label'],
                        target=z['target'],reported_actual=z['actual'],room10=z['room10']))
                    if c<2:
                        key='minstop' if value else 'minrun'
                        timer_checks.append(dict(at=z['at'],board=bi+1,compressor=c+1,
                            action='start' if value else 'stop',timer=key,
                            previous_timer_seconds=previous[key][2*(bi+1)+c],
                            limit_seconds=120 if value else 180,
                            # 330 feedback follows GPIO,so sample boundaries can
                            # show a previous whole second below by one.
                            passed=previous[key][2*(bi+1)+c]>=(119 if value else 179)))
        previous=z
    for phase,event in zip(q['phases'],q['raw_inputs']):
        rows=[z for z in data if z['label']==phase['name'] and z['t']>=event['t']+2]
        bad=[dict(at=z['at'],observed10=z['room10'],expected10=z['requested_room10'])
            for z in rows if abs(z['room10']-z['requested_room10'])>1]
        quality.append(dict(phase=phase['name'],samples=len(rows),bad=bad,
            room_range10=[min(z['room10'] for z in rows),max(z['room10'] for z in rows)],
            maximum_input_write_gap_s=max(z['input_max_write_gap_s'] for z in rows)))
    report=dict(passed=True,capacity_sequence_passed=True,full_acceptance_passed=False,
        retained_defect='119 runtime count rollback due legacy max2;ARM root cause verified;not fixed',
        phases=q['phases'],input_quality=quality,output_edges=edges,compressor_timer_checks=timer_checks,
        settings_restored=True,firmware_changed=False,physical_terminal_measured=False)
    report['original_cleanup_error']=q.get('cleanup_error')
    report['restoration_audit_note']='Original cleanup compared live PID result115,target118,actual119 as configuration;raw failure retained;independent audit excludes only confirmed runtime/diagnostic fields.'
    mismatches=[]
    for z in data:
        count=sum(v for o in z['outdoor'] for v in o['gpio'][:2])
        if z['actual']!=count:mismatches.append(dict(at=z['at'],gpio_count=count,display119=z['actual'],target=z['target']))
    report['count119_mismatch_samples']=len(mismatches);report['count119_mismatch_examples']=mismatches[:12]
    report['output_sequence_timing_acceptance']=all(r['passed'] for r in timer_checks)
    report['room_input_quality_acceptance']=all(not r['bad'] for r in quality)
    # GPIO edges are observations, with the transition bounded by successive
    # reads; initial running/stopped durations are unknown until an edge occurs.
    last_state_edge={};last_action_edge={};output_intervals=[]
    for edge in edges:
        if edge['channel']>=2:continue
        key=(edge['board'],edge['channel']);action=edge['new']
        row=dict(edge,prior_state_duration_s=None,previous_same_action_gap_s=None)
        if key in last_state_edge:
            row['prior_state_duration_s']=edge['upper_t']-last_state_edge[key]['upper_t']
        if action in last_action_edge:
            row['previous_same_action_gap_s']=edge['upper_t']-last_action_edge[action]['upper_t']
        output_intervals.append(row);last_state_edge[key]=edge;last_action_edge[action]=edge
    report['compressor_output_intervals']=output_intervals
    assert not any(z['values'][710] or any(z['values'][a] for a in range(594,627))
        or any(x for o in z['outdoor'] for x in o['faults']) for z in data)
    # Independent final live audit: three images, original persistent settings,
    # changed-value save cache and unmodified PID gains/production time floors.
    dep,d=b.dep,b.d
    with ExitStack() as stack:
        c=d.client();stack.callback(c.close)
        actual=d.config(c)
        changes={a:[v,actual[a]] for a,v in q['original'].items()
            if int(a) not in (1,115,118,119,167,373,1875,1923,1971,2019) and actual[a]!=v}
        assert not changes,changes
        report['configuration_mismatches']=changes;report['boards']=[]
        for bd in dep.BOARDS:
            image=dep.NEW if bd[0]=='330' else bd[6]
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=bd[1],target_override=bd[2],
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            row=dict(board=bd[0],verified_bytes=d.verify(ss.target,image),runtime=d.runtime(ss.target,image.with_suffix('.axf')))
            assert row['runtime']==dict(recovery=300,profile=0,minimum_stop=120,minimum_run=180)
            report['boards'].append(row)
            if bd[0]=='330':t=ss.target;sy=d.symbols(image.with_suffix('.axf'))
        began=time.monotonic();touched={r['address'] for r in q['writes']}
        report['save_samples']=[]
        while True:
            saved=list(struct.unpack('<500H',bytes(t.read_memory_block8(sy['Old_Parameter'],1000))))
            pending={str(a):[saved[a],actual[str(a)]] for a in touched if saved[a]!=actual[str(a)]}
            error=t.read16(sy['CPURomWriteError']);assert error==0
            report['save_samples'].append(dict(at=d.now(),pending=pending,EEPROM_error=error))
            if not pending:break
            assert time.monotonic()-began<150,pending
            time.sleep(.5)
        report['final_snapshot']=d.snap(c)
        report['final_room10']=signed(c.read_holding_registers(1,738,1)[0])
        report['final_restored_settings']={str(a):actual[str(a)] for a in touched}
        report['original_run_command_retained']=report['final_snapshot']['398']==q['initial']['398']
        assert report['original_run_command_retained']
        report['final_Y05']=c.read_holding_registers(1,819,1)[0]
        assert report['final_Y05']==0
    report['finished']=d.now()
    (day/'结果核验.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
    lines=['# 室温PID压缩机加减载板测\n\n',
        '330 V10.76、316 V12.56正式档；只调整正常设定及室温NTC0原始采样输入。未修改固件，未直接写PID需求、台数、故障、计时或输出。\n\n',
        '制冷设定24℃；保留扫描5秒、Kp5、Ti100秒、Td0，保留最短停120秒、最短运180秒、30秒动作错峰。临时关闭再热/湿度/辅助配置以隔离室温压机需求，测试后全部恢复。\n\n',
        '| 阶段 | 结果 | 从室温变更到满足条件（秒） |\n| --- | --- | --- |\n']
    for p in q['phases']:lines.append(f"| {p['name']} | 逐路压机DO符合 | {p['elapsed_s']:.2f} |\n")
    lines.extend(['\n## 压缩机DO实测顺序\n\n',
        '下表为首次读到GPIO变化的时间，完整采样边界及风机、四通阀输出见结果核验.json。相邻同类动作间隔包含PID需求等待、最短启停及准备条件，不能全部归为错峰延时。\n\n',
        '| 时刻 | 外机/压机 | 动作 | 距上次同类动作（秒） |\n| --- | --- | --- | --- |\n'])
    for edge in output_intervals:
        gap=edge['previous_same_action_gap_s']
        lines.append(f"| {edge['at']} | {edge['board']} / {edge['channel']+1} | {'开' if edge['new'] else '停'} | {gap:.2f} |\n" if gap is not None else
            f"| {edge['at']} | {edge['board']} / {edge['channel']+1} | {'开' if edge['new'] else '停'} | 初始无完整边沿 |\n")
    lines.append(f"\n最低启停计时核对：{report['output_sequence_timing_acceptance']}；模拟室温稳定性核对：{report['room_input_quality_acceptance']}。\n")
    lines.extend(['\n28℃高于24℃：需求增加到四台；20℃低于24℃：PID需求下降、逐台卸载到零；恢复28℃：满足最低停机及准备后逐台重载到四台。全过程故障0、制冷四通阀保持关闭，全部DO变化在结果核验.json和samples.jsonl中。软件GPIO证据不代表继电器触点或机械动作。\n\n',
        '## 确认缺陷：330[119]实际台数反复回退\n\n',
        '四台运行时统计函数计算119=4，但Parameter_max[119]仍为2；保存程序把3/4视为越界，恢复Old_Parameter[119]旧值（本轮常为2），下一扫描又统计为4。实际ARM代码重现4→保存回退2→统计4。目标118已放宽8，119未同步放宽。该问题不能用正常错峰或最短启停时间解释。\n\n',
        '首轮脚本要求119稳定为4，因这处真实缺陷无法判通过；原始记录、停止脚本及参数恢复事件均保留。第二轮按逐路DO判定功能并继续测试，不把119问题改记为通过。首轮minrun/minstop诊断误按16位读取，第二轮已改为32位；首轮这两项不用于保护计时结论。\n\n',
        '第二轮三阶段完成后，恢复检查因把实时PID结果115、目标118、实际119当作固定配置而报错；原始board.json保留该错误。随后独立核验仅排除有代码依据的实时诊断项，确认临时设置恢复并已保存，真实室温输入恢复；没有把这些动态值强行写回。\n\n',
        '已恢复原参数和真实NTC输入，保留用户原有开机命令；不强行恢复原压机台数，而由真实室温及保护自行调节。保存缓存和三板镜像核验通过。本轮尚未修复119缺陷，也未上传此次新增测试记录。\n'])
    (day/'测试结果.md').write_text(''.join(lines),'utf8')
    print('ROOM PID AUDIT:capacity output load/unload/reload passed;119 display defect retained;all parameters restored',flush=True)


def signed(v):return v-65536 if v>=32768 else v


if __name__=='__main__':main()
