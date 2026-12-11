"""Independent analysis of real-time GPIO intervals, preserving uncertainty."""
import csv
import json
import sys
from pathlib import Path

R=Path(__file__).resolve().parents[1]
DAY=R/'测试证据/当前配置冷热全流程_20261202'
NAMES=['压缩机1','压缩机2','风机1','风机2','四通阀1','四通阀2','曲轴箱加热','高速/备用']
LABELS={
    'four_starts_per_sequence':'制冷、制热各两轮均完成四路加载',
    'no_compressor_run_confirmed_below180':'未发现压机运行不足180秒',
    'no_compressor_stop_confirmed_below120':'未发现压机停机不足120秒即重启',
    'no_loading_interval_confirmed_below30':'未发现加载动作间隔不足30秒',
    'no_unloading_interval_confirmed_below30':'未发现卸载动作间隔不足30秒',
    'cooling_fourway_all_off':'制冷期间四通阀全部断电',
    'normal_gate_and_production_throughout':'全程正常模式及正式时序',
    'two_boards_online_in_capture':'持续采集到两台外机',
    'original_settings_restored':'脚本结束时临时参数已恢复、完全停机',
    'fan_run_stop_not_confirmed_below30':'未发现风机最低开停时间被突破（含采样误差）',
    'fan_actions_not_confirmed_below15':'未发现风机动作间隔不足15秒（含采样误差）',
    'fourway_stop_matches_configured_hold0':'四通阀按当前0秒停机保持关闭',
    'no_confirmed_fan_handover_defect':'双风机预启动交接无额外停开',
    'fourway_delay_full30s':'四通阀启动得电延时完整达到30秒',
    'stable_actual_count119_matches_gpio':'稳定运行期间119台数与实际GPIO一致',
}


def phase_name(s):
    for key,value in [('cooling1','制冷第1轮'),('cooling2','制冷第2轮'),
                       ('heating1','制热第1轮'),('heating2','制热第2轮')]:
        if s.startswith(key):return value
    return s


def system_name(s):return f'{s[0]}号-{s[1]}'


def signed(v):return v-65536 if v>=32768 else v


def intervals(first,second):
    return dict(observed_s=round(second['t']-first['t'],3),
                lower_s=round(second['previous_t']-first['t'],3),
                upper_s=round(second['t']-first['previous_t'],3))


def main():
    p=Path(sys.argv[1]) if len(sys.argv)>1 else max(DAY.glob('板测_*.json'))
    q=json.loads(p.read_text('utf8'))
    raw=[]
    with p.with_suffix('.jsonl').open(encoding='utf8') as f:
        for line in f:
            try:raw.append(json.loads(line))
            except json.JSONDecodeError:pass
    assert raw
    edges=q['edges']
    out=[e for e in edges if e['unit']]
    result=dict(source=p.name,started=q['started'],finished=q.get('finished'),scope=q.get('scope'),
                sequence_completed=q.get('sequence_completed',False),restored=q.get('restored',False),
                errors={n:q[n] for n in ('error','cleanup_error') if q.get(n)},
                source_inventory_matches=q.get('source_inventory_matches'),snapshots=len(raw),
                max_snapshot_gap_s=max(b['t']-a['t'] for a,b in zip(raw,raw[1:])),
                compressor_runs=[],compressor_stops=[],load_intervals=[],unload_intervals=[],
                fourway_delays=[],fan_intervals=[],fan_runs=[],fan_stops=[],fourway_stops=[],eev_prestart=[],suspect_samples=q.get('suspect_samples',[]),
                changes=q['writes'],checks={},findings=[])
    with (DAY/'外机全部DO动作与延时.csv').open('w',encoding='utf-8-sig',newline='') as f:
        fields=['时刻','外机','端子','用途','输出','阶段','观测间隔下限秒','观测间隔上限秒','距同点上次动作秒']
        w=csv.DictWriter(f,fields);w.writeheader();last={}
        for e in out:
            k=(e['unit'],e['channel']);old=last.get(k)
            w.writerow(dict(zip(fields,[e['at'],e['unit'],e['output'],NAMES[e['channel']],e['after'],e['phase'],
                round(e['previous_t']-raw[0]['t'],3),round(e['t']-raw[0]['t'],3),
                '' if old is None else round(e['t']-old['t'],3)])))
            last[k]=e
    for u in (1,2):
        for c in (0,1):
            prev=None;last_on=None
            for e in [e for e in out if e['unit']==u and e['channel']==c]:
                if prev:
                    row=dict(unit=u,compressor=c+1,from_at=prev['at'],to_at=e['at'],phase=e['phase'],**intervals(prev,e))
                    threshold=120 if e['after'] else 180
                    row['minimum_required_s']=threshold
                    row['below_minimum_confirmed']=row['upper_s']<threshold
                    row['at_least_minimum_confirmed']=row['lower_s']>=threshold
                    row['boundary_within_sampling_uncertainty']=row['lower_s']<threshold<=row['upper_s']
                    result['compressor_stops' if e['after'] else 'compressor_runs'].append(row)
                if e['after']:
                    last_on=e
                    # Find latest samples around observed actual startup. The
                    # matching controller's64-bit arrival stamp gives elapsed
                    # wait, while sample bounds preserve the GPIO uncertainty.
                    candidates=[z for z in raw if z['t']<=e['t']+1 and z['t']>=e['previous_t']-2]
                    controller='indoor' if 'cooling' in e['phase'] else 'outdoor'
                    if candidates:
                        z=min(candidates,key=lambda z:abs(z['outdoor'][str(u)]['gpio_t']-e['t']))
                        row=z['indoor'] if controller=='indoor' else z['outdoor'][str(u)]
                        n=(u-1)*2+c if controller=='indoor' else c
                        stamps=row['symbols'].get('EEVPreopenTick',[])
                        if len(stamps)>=8*(n+1):
                            tick=int.from_bytes(bytes(stamps[n*8:n*8+8]),'little')
                            flags=row['symbols'].get('EEVPreopenReadyFlag',[])
                            result['eev_prestart'].append(dict(unit=u,compressor=c+1,phase=e['phase'],at=e['at'],
                                controller=controller,arrival_tick=tick,controller_tick=row['tick'],
                                elapsed_at_controller_sample_ms=row['tick']-tick,
                                ready_at_sample=flags[n] if n<len(flags) else None,
                                sample_t=row['t'],gpio_interval=[e['previous_t'],e['t']]))
                prev=e
            for e in [e for e in out if e['unit']==u and e['channel']==4+c and e['after']]:
                on=[x for x in out if x['unit']==u and x['channel']==c and x['after'] and x['t']<=e['t']]
                if on:
                    result['fourway_delays'].append(dict(unit=u,compressor=c+1,phase=e['phase'],
                        compressor_on=on[-1]['at'],valve_on=e['at'],**intervals(on[-1],e)))
            for e in [e for e in out if e['unit']==u and e['channel']==4+c and not e['after']]:
                off=[x for x in out if x['unit']==u and x['channel']==c and not x['after'] and abs(x['t']-e['t'])<5]
                if off:
                    result['fourway_stops'].append(dict(unit=u,compressor=c+1,phase=e['phase'],
                        compressor_off=off[-1]['at'],valve_off=e['at'],**intervals(off[-1],e)))
        for c in (2,3):
            prev=None
            for e in [e for e in out if e['unit']==u and e['channel']==c]:
                if prev:
                    row=dict(unit=u,fan=c-1,phase=e['phase'],from_at=prev['at'],to_at=e['at'],**intervals(prev,e))
                    row['below_minimum_confirmed']=row['upper_s']<30
                    result['fan_stops' if e['after'] else 'fan_runs'].append(row)
                prev=e
        fan=[e for e in out if e['unit']==u and e['channel'] in (2,3)]
        for a,b in zip(fan,fan[1:]):
            result['fan_intervals'].append(dict(unit=u,from_output=a['output'],to_output=b['output'],
                from_state=a['after'],to_state=b['after'],phase=b['phase'],**intervals(a,b)))
    for prefix in ('cooling1','cooling2','heating1','heating2'):
        for state,key in [(1,'load_intervals'),(0,'unload_intervals')]:
            actions=[e for e in out if e['channel'] in (0,1) and e['after']==state and e['phase'].startswith(prefix)]
            for a,b in zip(actions,actions[1:]):
                result[key].append(dict(phase=prefix,from_system=[a['unit'],a['channel']+1],
                    to_system=[b['unit'],b['channel']+1],**intervals(a,b)))
    result['checks']['four_starts_per_sequence']=all(sum(e['after']==1 and e['channel']<2 and e['phase'].startswith(prefix)
        for e in out)==4 for prefix in ('cooling1','cooling2','heating1','heating2'))
    result['checks']['no_compressor_run_confirmed_below180']=not any(x['below_minimum_confirmed'] for x in result['compressor_runs'])
    result['checks']['no_compressor_stop_confirmed_below120']=not any(x['below_minimum_confirmed'] for x in result['compressor_stops'])
    result['checks']['no_loading_interval_confirmed_below30']=not any(x['upper_s']<30 for x in result['load_intervals'])
    result['checks']['no_unloading_interval_confirmed_below30']=not any(x['upper_s']<30 for x in result['unload_intervals'])
    result['checks']['cooling_fourway_all_off']=all(not any(v['gpio'][4:6]) for z in raw
        if z['indoor']['p']['236']==0 for v in z['outdoor'].values())
    result['checks']['normal_gate_and_production_throughout']=all(z['indoor']['p']['1299']==z['indoor']['p']['1300']==0 for z in raw)
    result['checks']['two_boards_online_in_capture']=all(set(z['outdoor'])=={'1','2'} for z in raw)
    result['checks']['original_settings_restored']=q.get('restored',False)
    result['checks']['fan_run_stop_not_confirmed_below30']=not any(x['below_minimum_confirmed'] for x in result['fan_runs']+result['fan_stops'])
    result['checks']['fan_actions_not_confirmed_below15']=not any(x['upper_s']<15 for x in result['fan_intervals'])
    result['checks']['fourway_stop_matches_configured_hold0']=all(abs(x['observed_s'])<=1.5 for x in result['fourway_stops'])
    handover=DAY/'风机交接ARM六组对照.json'
    if handover.exists() and json.loads(handover.read_text('utf8')).get('phase_dependency_reproduced'):
        result['findings'].append(dict(id='F01',status='confirmed_not_fixed',
            title='Ⅰ型双定频风机预启动交接后不必要停开',
            board_times=['16:43:50.766 ON','16:44:21.087 OFF','16:44:50.991 ON'],
            source='OutdoorFanTypeI handover requires positive debounce counter before firstuc1s pulse',
            evidence='已确认异常_双定频风机交接.md'))
    result['checks']['no_confirmed_fan_handover_defect']=not any(x['id']=='F01' for x in result['findings'])
    fourway=DAY/'四通阀启动延时ARM五组对照.json'
    if fourway.exists() and json.loads(fourway.read_text('utf8')).get('fractional_first_second_counted_as_full'):
        result['findings'].append(dict(id='F03',status='confirmed_not_fixed',
            title='四通阀启动得电延时按整秒脉冲累计，实际可不足设定30秒',
            source='ModuleCompAction FourDelayTime += uc1s then >= FourWayValveDelaySet',
            board_delays=result['fourway_delays'],evidence='四通阀启动延时ARM五组对照.json'))
    result['checks']['fourway_delay_full30s']=not any(x['id']=='F03' for x in result['findings'])
    comp_edges=[e['t'] for e in out if e['channel']<2]
    mismatches=[]
    for z in raw:
        actual=sum(sum(v['gpio'][:2]) for v in z['outdoor'].values())
        shown=z['indoor']['p']['119']
        if actual==shown:continue
        distance=min((abs(z['t']-t) for t in comp_edges),default=1e9)
        if distance<=5:continue
        mismatches.append(dict(at=z['at'],gpio_count=actual,count119=shown,seconds_from_nearest_edge=distance,
            outdoor_status={u:[v['p']['1425'],v['p']['1426']] for u,v in z['outdoor'].items()},
            comm_bytes=z['indoor']['symbols']['UnitCommErr'][:10]))
    result['stable_count_mismatches']=mismatches
    if mismatches:
        root=DAY/'119台数回跳ARM定位.json'
        established=root.exists() and json.loads(root.read_text('utf8')).get('reproduced')
        result['findings'].append(dict(id='F02',status='confirmed_not_fixed' if established else 'observed_root_pending',
            title='119实际台数短时与GPIO不一致',count=len(mismatches),
            source='persistent parameter max119 remains2; storage validation rolls back count3/4 to saved shadow',
            note='排除压机边沿前后5秒；实际GPIO没有对应停机。不把显示跳变当作压机实际停机，也不宣称接口完全通过。'))
    result['checks']['stable_actual_count119_matches_gpio']=not mismatches
    result['passed']=bool(result['sequence_completed'] and not result['errors'] and all(result['checks'].values()))
    (DAY/'独立时序分析.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    lines=['# 当前配置制冷、制热台架测试','',f"记录开始：{result['started']}；结束：{result['finished'] or '尚在测试'}。",'',
        '正常模式1300=0，正式时序；动力负载断开。使用正常设定值及温度偏移建立输入条件，不修改固件、保护参数或输出。',
        '本报告证明GPIO及软件状态；不代替触点、电压、风量、冷媒和带压缩机负载的整机验收。','',
        f"完整流程：{result['sequence_completed']}；参数恢复并停机：{result['restored']}。",'',
        f"采样{len(raw)}组，最大组间隔{result['max_snapshot_gap_s']:.3f}秒。时刻为首次观测，延时具有一组采样间隔的不确定度。",'',
        '|检查|结果|','|---|---|']
    lines += [f'|{LABELS.get(k,k)}|{"已核对" if v else "未通过"}|' for k,v in result['checks'].items()]
    lines += ['','## 异常及保留项','']
    for finding in result['findings']:
        lines.append(f"- {finding['id']}：{finding['title']}。{'已确认，未修复' if finding['status']=='confirmed_not_fixed' else finding['status']}。")
    if result['findings']:
        lines += ['', '流程执行结束不等于全部验收通过；上述异常未修复，本轮总体验收不能记为通过。']
    lines += ['','## 压机加载间隔','','|阶段|前一路→后一路|观测秒|可能范围秒|','|---|---|---:|---|']
    for x in result['load_intervals']:
        lines.append(f"|{phase_name(x['phase'])}|{system_name(x['from_system'])}→{system_name(x['to_system'])}|{x['observed_s']}|{x['lower_s']}～{x['upper_s']}|")
    lines += ['','## 制热四通阀得电延时','','|阶段|系统|观测秒|可能范围秒|','|---|---|---:|---|']
    for x in result['fourway_delays']:
        lines.append(f"|{phase_name(x['phase'])}|{x['unit']}-{x['compressor']}|{x['observed_s']}|{x['lower_s']}～{x['upper_s']}|")
    lines += ['','## 压机卸载间隔','','|阶段|前一路→后一路|观测秒|可能范围秒|','|---|---|---:|---|']
    for x in result['unload_intervals']:
        lines.append(f"|{phase_name(x['phase'])}|{system_name(x['from_system'])}→{system_name(x['to_system'])}|{x['observed_s']}|{x['lower_s']}～{x['upper_s']}|")
    lines += ['','## 运行与停机保护观测','','|项目|完整区间数|最短观测秒|确认低于设定的区间数|','|---|---:|---:|---:|']
    for label,key in [('压机连续运行，设定180秒','compressor_runs'),('压机连续停机，设定120秒','compressor_stops'),
                      ('风机连续运行，设定30秒','fan_runs'),('风机连续停机，设定30秒','fan_stops')]:
        records=result[key]
        lines.append(f"|{label}|{len(records)}|{min((x['observed_s'] for x in records),default=0)}|{sum(x['below_minimum_confirmed'] for x in records)}|")
    lines += ['','## 记录边界','',
        '- 全部外机DO动作见同目录CSV；首次观测时间及原始快照见JSONL。',
        '- GPIO间隔跨越阈值时，须结合对应ARM计时变量和源码判断，不能强称精确到毫秒。',
        '- PID目标台数逐步增长时，加载间隔可以大于30秒；30秒是动作最小间隔，不是强制每30秒增开一台。',
        '- 当前四通阀停机保持1345=0，同路压机和阀同步关闭符合该配置；本轮没有改成延时保持。',
        '- 已知保留问题S06未在本次复现或修改；未做通讯破坏、全部故障注入、断电和长期稳定性验收。',
        '- 仅当前Ⅰ型双定频风机、恒温制冷/热泵制热配置；不扩大到恒湿、辅热、其它机型或风机类型。']
    if result['errors']:lines += ['', '## 执行异常','', '```',json.dumps(result['errors'],ensure_ascii=False,indent=2),'```']
    independent=DAY/'最终独立恢复核对.json'
    unavailable=DAY/'结束后独立复读受限.json'
    lines += ['', '## 恢复核对状态','']
    if independent.exists() and json.loads(independent.read_text('utf8')).get('passed'):
        lines.append('脚本内恢复检查及结束后的独立复读均完成，见最终独立恢复核对.json。')
    elif unavailable.exists():
        lines += ['脚本于17:12:31完成恢复回读，临时参数无差异、330步骤709=0、总报警861=0，两台外机全部DO为0。',
                  '随后独立检查时，电脑未识别到COM6或三只ST-Link；结束后的独立复读尚未完成，见结束后独立复读受限.json。',
                  '不能将脚本内恢复回读扩写成结束后独立复读、EEPROM影子核对或真实断电保存验收。']
    else:lines.append('脚本内恢复检查已完成；结束后的独立复读状态尚未记录。')
    (DAY/'测试报告.md').write_text('\n'.join(lines)+'\n','utf8')
    print(json.dumps({k:result[k] for k in ('source','sequence_completed','restored','snapshots','max_snapshot_gap_s','checks','passed')},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
