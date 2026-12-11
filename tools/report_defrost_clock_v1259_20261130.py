"""Independent board-stream deadline/DO audit, preserving finite sampling limits."""
import csv,json
from pathlib import Path
from build_defrost_clock_v1259_20261130 import DAY,OUT
from report_defrost_supplement_20261127 import analyze

def load(path):return [json.loads(l) for l in path.read_text('utf8').splitlines()]

def clock_acceptance():
    q=json.loads((DAY/'补测结果.json').read_text('utf8'))
    assert q.get('sequence_completed') and q.get('restored') and q.get('finished')
    assert not q.get('error') and not q.get('cleanup_error')
    assert len(q['manual_commands'])==2 and all(x['value']==1 and x['acknowledged'] for x in q['manual_commands'])
    boards=[analyze(p) for p in DAY.glob('316*_原始采样.jsonl')];cases=[]
    for b in boards:
        assert len(b['cycles'])==1 and not b['fault_edges'] and not any(b['last']['gpio'])
        c=b['cycles'][0];u=c['station'];duration=120 if u==1 else 180
        assert c['observed_phase_sequence']==[1,2,0]
        assert c['active_outputs_passed'] and c['recovery_outputs_passed'] and c['full60s_recovery_passed']
        assert c['max_runtime']==[duration,duration]
        allrows=load(DAY/b['file']);active=[z for z in allrows if z['symbols']['PSC316DefrostState'][0] in (1,2)
            and c['entry']['t']<=z['t']<=c['last_recovery']['t']]
        assert all(not any(z['faults']) and z['published'][11:13]==[100,100] for z in active)
        per=[]
        for i in range(2):
            on=[z for z in active if z['gpio'][i] and z['symbols']['PSC316DefrostRunTiming'][i]
                and z['symbols']['PSC316DefrostRunMs'][i]>0]
            assert on
            origin=on[0]['symbols']['PSC316DefrostRunTick'][i]-on[0]['symbols']['PSC316DefrostRunMs'][i]
            first_ended=next(z for z in active if z['symbols']['PSC316DefrostEnded'][i])
            # Fields are separate probe reads. An end flag can be read after
            # the deadline while runtime was read just before it in that row.
            ended=next(z for z in active if z['symbols']['PSC316DefrostEnded'][i]
                and z['symbols']['PSC316DefrostRunMs'][i]>=duration*1000)
            off=next(z for z in active if z['t']>=on[0]['t'] and not z['gpio'][i])
            ms=ended['symbols']['PSC316DefrostRunMs'][i]
            assert ms>=duration*1000 and off['tick_after']-origin>=duration*1000
            per.append(dict(circuit=i+1,defrost_start_tick=origin,
                ended_at=ended['at'],ended_accumulated_ms=ms,first_observed_DO_off=off['at'],
                first_observed_DO_off_elapsed_ms=off['tick_after']-origin,
                previous_ON_elapsed_ms=max(z['tick']-origin for z in on),full_deadline_passed=True,
                first_ended_observation=dict(at=first_ended['at'],tick_before=first_ended['tick'],
                    tick_after=first_ended['tick_after'],runtime_ms=first_ended['symbols']['PSC316DefrostRunMs'][i],
                    fields_read_nonatomically=True)))
        partner=None
        if u==1:
            initially=c['entry']['gpio'][:2];assert sum(initially)==1,initially
            i=initially.index(0)
            edge=next(e for e in b['edges'] if e['signal']==('Y00压机1' if i==0 else 'Y01压机2')
                and e['after']==1 and c['entry']['t']<=e['t']<=c['last_active']['t'])
            first=c['entry']['symbols']['PSC316DefrostFirstStartTick']
            on=next(z for z in active if z['gpio'][i])
            partner=dict(circuit=i+1,at=edge['at'],first_start_tick=first,first_observed_ON_elapsed_ms=on['tick_after']-first)
            assert partner['first_observed_ON_elapsed_ms']>=30000
        else:
            assert all(z['published'][2]==-10 for z in active)
            assert any(125<=z['t']-c['entry']['t']<=130 and z['gpio'][:2]==[1,1] for z in active)
        cases.append(dict(unit=u,seconds=duration,entry=c['entry']['at'],recovery=c['recovery_entry']['at'],
            observed_group_phase_seconds=c['recovery_entry']['t']-c['entry']['t'],per_circuit=per,partner=partner,
            recovery_first_observed_elapsed_ms=c['recovery_elapsed_at_idle_ms'],
            active_outputs_passed=True,recovery_outputs_passed=True))
    assert json.loads((DAY/'最终恢复及保存核对.json').read_text('utf8'))['passed']
    r=dict(passed=True,scope='Actual two316 V12.59 formal-profile rawNTC/COM6 bench; GPIO latches/softwareAO/EEV, no physical contact/voltage measurement',
        cases=sorted(cases,key=lambda c:c['unit']),manual_exit_commands=0,restored=True,boards=boards,
        timing_precision='DO edges are bracketed by adjacent probe samples; timer milliseconds and captured clock origins prove full deadlines. First observed state-to-state intervals alone are not exact physical edge intervals.')
    (DAY/'独立验收.json').write_text(json.dumps(r,ensure_ascii=False,indent=2),'utf8')
    with (DAY/'全部DO及AO变化.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,['station','signal','before','after','previous_at','at','interval_lo_t','interval_hi_t','state'],extrasaction='ignore');w.writeheader()
        for b in boards:w.writerows(b['edges'])
    print('DURATION BOARD PASS',json.dumps(r['cases'],ensure_ascii=False))
    return r

def hold_acceptance():
    folder=DAY.parent/'化霜条件完整计时_V1259_20261130_第2轮'
    q=json.loads((folder/'补测结果.json').read_text('utf8'))
    assert q.get('sequence_completed') and q.get('restored') and q.get('finished') and not q.get('error') and not q.get('cleanup_error')
    result=[]
    for path in folder.glob('316*_原始采样.jsonl'):
        rows=load(path)
        assert all(not any(z['faults']) and not any(z['gpio'][i] for i in (0,1,2,3,4,5,7)) for z in rows)
        for name,count,tick,timing,seconds,indices in (
            ('ambient','NormalEnvLowCount','NormalEnvLowTick','NormalEnvLowTiming',60,[None]),
            ('fin','FinLowCount','FinLowTick','FinLowTiming',30,[0,1])):
            for i in indices:
                groups={}
                for z in rows:
                    s=z['symbols'];valid=s[timing][0 if i is None else i]
                    if not valid:continue
                    origin=s[tick] if i is None else s[tick][i]
                    n=s[count][0 if i is None else i]
                    if n==seconds:
                        assert z['tick_after']-origin>=seconds*1000
                        groups.setdefault(origin,z)
                # Initial setup segments may exist; two completed explicit trial origins required.
                after=q['marks'][next(k for k,m in enumerate(q['marks']) if m['label']=='TRIAL0 all holds zero')]['t']
                completed=[(origin,z) for origin,z in groups.items() if z['t']>=after and origin>=
                    next(z0['tick'] for z0 in rows if z0['t']>=after)-500]
                assert len(completed)==2,(path,name,i,len(completed))
                result.extend(dict(unit=rows[0]['station'],condition=name,circuit=None if i is None else i+1,
                    seconds=seconds,origin_tick=origin,first_full_at=z['at'],elapsed_ms=z['tick_after']-origin)
                    for origin,z in completed)
    assert len(result)==12
    assert json.loads((folder/'最终恢复及保存核对.json').read_text('utf8'))['passed']
    r=dict(passed=True,scope='Stopped-board condition counters and rawNTC; does not claim complete automatic15/20minute-entry board retest',cases=result,restored=True)
    (folder/'独立验收.json').write_text(json.dumps(r,ensure_ascii=False,indent=2),'utf8')
    print('CONDITION HOLD BOARD PASS',len(result));return r

def main():
    a=clock_acceptance();h=hold_acceptance();arm=json.loads((DAY/'ARM_regression.json').read_text('utf8'))
    pending=json.loads((DAY/'其他时序审计_未改动.json').read_text('utf8'))
    assert arm['passed']
    cases=a['cases'];lines=['# V12.59 化霜完整计时修复及验收（2026-11-30）','',
        '330保持V10.83，两台316升级V12.59，正式档；真实台号1/2。只改316 DefAction.c及版本定义，无新增寄存器。',
        '', '## 原因与修改', '',
        '旧实现收到全局uc1s脉冲即加一，不区分条件刚成立还是已满一秒；首次脉冲若在进入后很快到来，会提前不足1秒。',
        '已改四项：逐压机化霜运行时长、化霜补开另一压机30秒、正常自动化霜环温确认60秒、翅片确认30秒。均以毫秒时间戳计算完整时长；条件中断清除保持计时，压机实际输出OFF不消耗化霜运行时长。温度/高压/故障/手动提前退出原规则保留。',
        '', '## 验证结果', '',f'- Keil编译0错误、0警告；实际ARM执行{len(arm["checks"])}项通过。',
        '- 两台316已烧录并逐字节校验；330镜像不变，烧录前后设置一致。烧录后Y06预热输出合法，首次验收脚本误把它当成全部输出应为0，已保留失败并纠正判据，只读复核通过，未重复烧录。']
    for c in cases:
        lines.append(f'- {c["unit"]}号：设{c["seconds"]}秒，逐路首次观察DO关闭距计时起点分别为'+
            '、'.join(f'{p["first_observed_DO_off_elapsed_ms"]/1000:.3f}秒' for p in c['per_circuit'])+
            '；退出累计毫秒均达到设定值。')
        if c['partner']:lines.append(f'  未运行压机首次观察补开在{c["partner"]["first_observed_ON_elapsed_ms"]/1000:.3f}秒；未提前30秒。')
        lines.append(f'  恢复首次观察为{c["recovery_first_observed_elapsed_ms"]/1000:.3f}秒，风机/四通阀/AO化霜及恢复输出校验通过。')
    lines.extend(['- 首次保持补测第二轮因计数中途清零而超时，保留原始失败记录；复测将模拟温度由−3℃改为−10℃、环温由8℃改为5℃并加采实际FinTemp，固件未改。',
        '- 两台板分别两轮60/30秒保持与条件中断重计，共12个完成时刻均达到完整设定时长；在停机状态验证计时，不冒充完整自动15/20分钟入口复测。',
        '- 正/负环温板测均仅发送进入命令，未发送手动结束；翅片10℃低于40℃退出点，无故障导致的退出。',
        '- 全部DO/AO顺序见CSV，EEV与计时原始数据见JSONL；采样为离散时刻，不能将首次观测时间当作触点精确动作时间。',
        '- 结束正常停机，输入模拟撤除，原参数及保存影子、固件镜像复核通过；1300=0，正式档，外机输出已关闭。',
        '', '## 其他时序审计：未混入本次修复', '',
        '- 普通制热四通阀得电请求：离线ModuleCompAction中，设30秒可在29.001秒置位；尚未执行该项最终GPIO/完整链路专项修复复测。',
        '- 压机最低停机诊断：离线ModuleCompCount在119.001秒可计为120秒；是否导致实际提前启动，还受330指令、EEV、风机等门禁影响，尚不能仅凭计数认定整机提前启动。',
        '- 其他仍使用uc1s的风机温度保持、分钟间隔、保护计数未逐项重验；不宣称整套时序全部无偏差。',
        '', '## 证据与边界', '',
        '本轮为真实板、原始NTC输入模拟、COM6命令和GPIO锁存状态采集。没有测量实体触点、电压、压力或机械阀位；完整自动/故障定时入口本轮由当前ARM验证，板测自然退出为手动进入的共用持续时间分支。'])
    (DAY/'修复与测试结论.md').write_text('\n'.join(lines)+'\n','utf8')
    p=OUT/'PRODUCTION/manifest.json';m=json.loads(p.read_text('utf8'));m['hardware_tested']=True
    m['hardware_test_scope']='manual-entry positive120/negative180 natural timeout, partner30, full recovery60; stopped-board normal-entry condition holds60/30 x2; not all firmware timing acceptance'
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(m,indent=2),'utf8')

if __name__=='__main__':main()
