"""Independent capture analysis and final read-only restoration verification."""
import json
import struct
from pathlib import Path
import reproduce_two_protection_findings_20261203 as run
from build_s01_ntc_20261203 import OUT,inventory
from deploy_fan_clock_v1261_20261202 import BOARDS,gpio


def records(p):return [json.loads(s) for s in p.read_text('utf8').splitlines()]


def main():
    day=run.DAY;p=max(day.glob('板测_*.json'));q=json.loads(p.read_text('utf8'))
    assert q.get('finished') and q.get('restored'),q.get('cleanup_error')
    z=dict(source=p.name,sequence_completed=q.get('sequence_completed',False),error=q.get('error'),
        firmware_modified=False,actual_loaded_machinery=False,boards=[],LP=[],probe=[])
    rows=records(p.with_name(p.stem+'_保护输入及DO.jsonl'))
    if q['findings']:
        f=q['findings'][0];on=f['onset']['t'];end=f['retripped']['t']
        reset=next(r for r in q['normal_resets'] if r['at']>=f['onset']['at'])
        for unit in ('1','2'):
            rr=[r for r in rows if f['before']['t']<=r['t']<=end]
            def first(pred,after=0):return next(r for r in rr if r['t']>=after and pred(r['outdoor'][unit]))
            alarm=first(lambda v:v['p']['600']==1)
            clear=first(lambda v:v['p']['600']==0 and v['X_01']==[1],on)
            restart=first(lambda v:v['gpio'][0]==1 and v['X_01']==[1],clear['t'])
            retrip=first(lambda v:v['p']['600']==1 and v['gpio'][0]==0,restart['t'])
            off=first(lambda v:v['gpio'][0]==0)
            z['LP'].append(dict(unit=int(unit),alarm_at=alarm['outdoor'][unit]['at'],
                gpio_off_at=off['outdoor'][unit]['at'],
                reset_at=reset['at'],cleared_at=clear['outdoor'][unit]['at'],
                restart_at=restart['outdoor'][unit]['at'],retrip_at=retrip['outdoor'][unit]['at'],
                actual_off_s=round(restart['outdoor'][unit]['gpio_t']-off['outdoor'][unit]['gpio_t'],3),
                restart_to_retrip_s=round(retrip['outdoor'][unit]['gpio_t']-restart['outdoor'][unit]['gpio_t'],3),
                still_active_on_restart=restart['outdoor'][unit]['X_01']==[1],
                healthy_partner_always_on=all(r['outdoor'][unit]['gpio'][1]==1 for r in rr),
                observation_gap_s=max(b['t']-a['t'] for a,b in zip(rr,rr[1:]))))
    for trial in q['probe_trials']:
        trace=day/trial['trace'];raw=records(trace)
        micro=records(trace.with_name(trace.stem+'_高速保护链.jsonl'))
        start=raw[0]['t'];observed=[r for r in raw if r['phase']==trial['label']]
        active=[r for r in micro if start+8<r['t']<observed[-1]['t']]
        drops=[(a,b) for a,b in zip(active,active[1:]) if a['count9']>b['count9']]
        healthy=[r for r in active if r['status9']==0]
        z['probe'].append(dict(label=trial['label'],dense=trial['dense'],trace=trial['trace'],
            held=trial['held'],alarm_falls=len(trial['alarm_falls']),
            normal_status_samples=len(healthy),normal_status_examples=healthy[:12],
            counter_drops=[dict(before=a,after=b) for a,b in drops[:12]],
            all_reset_commands_zero=all(r['reset1402']==0 for r in active),
            max_injection_gap_s=max(r['stimulus_gap_s'] for r in observed),
            affected_GPIO_off_after8s=all(r['gpio'][0]==r['gpio'][4]==0 for r in observed if r['t']>start+8),
            healthy_partner_GPIO_on=all(r['gpio'][1]==r['gpio'][5]==1 for r in observed),
            micro_trace=trace.with_name(trace.stem+'_高速保护链.jsonl').name))
    d=run.base.d
    for name,uid,target in [('330','50FF73067289515145451367','stm32f407ze')]+BOARDS:
        kind='330' if name=='330' else '316';image=OUT/('PRODUCTION/PSC330_V10.90_PRODUCTION.hex' if kind=='330' else 'PRODUCTION/PSC316_V12.63_PRODUCTION.hex')
        sy=d.symbols(image.with_suffix('.axf'))
        with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
            options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
            t=ss.target
            def words(a,n):return run.Bench.words(t,sy['Parameter']+a*2,n)
            now=words(1,499)
            dynamic={1,107,115,118,119,166,167,259,373} if kind=='330' else {1,150,151,163,164}
            differences={str(i+1):[a,b] for i,(a,b) in enumerate(zip(q['settings_all_before'][name],now)) if a!=b and i+1 not in dynamic}
            row=dict(name=name,verified_image_bytes=d.verify(t,image),image_sha256=d.sha(image),
                unexpected_setting_differences=differences,faults=words(594,34) if kind=='330' else words(600,28))
            assert not differences and not any(row['faults']),row
            if kind=='330':
                row['state']={str(a):words(a,1)[0] for a in (398,709,710,861,1298,1299,1300)}
                assert row['state']=={'398':0,'709':0,'710':0,'861':0,'1298':300,'1299':0,'1300':0}
            else:
                row['gpio']=gpio(t);assert not any(row['gpio'][:6])
            z['boards'].append(row)
    z['sources_match_image_manifest']=inventory()==json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))['source_inventory']
    assert z['sources_match_image_manifest']
    z['final_independent_readback_at']=d.now()
    z['conclusions']={
        'LP_RESET':'confirmed firmware defect: reset clears active LP, restarted DO while low input remains active; detection reasserts after startup mask',
        'EXHAUST_PROBE':'alarm clearing reproduced with transient valid raw input/status and confirmation counter reset; ADC simulation continuity caused the observed discrepancy; no new firmware hold defect established',
        'continuous_invalid_board_acceptance':False,
        'note':'Both sampled input methods had interruptions. Dense capture is not counted as a continuous-invalid board acceptance pass. Current ARM continuously-invalid100s comparison is separate.'}
    (day/'独立复现分析及最终恢复.json').write_text(json.dumps(z,ensure_ascii=False,indent=2),'utf8')
    lines=['# 两项保护问题复现及根因记录','',
        '日期：2026-12-03。330 V10.90、两台316 V12.63，PRODUCTION正式档，1300=0。动力负载断开，仅继电器／指示灯。未修改、未烧录固件源码。',
        '', '## 低压未解除时复位','',
        '**确认为固件缺陷。** 两台316一号系统均再次复现：保持低压开关报警输入，普通330[524]复位清除316[600]，随后压机实际GPIO重新输出；输入未解除，运行约66秒后再次低压保护。',
        '', '| 外机 | 首次保护停机 | 复位清报警 | DO重新启动 | 再次保护停机 | 实际停机秒数 | 重启至再保护秒数 |',
        '|---|---|---|---|---|---:|---:|']
    for r in z['LP']:
        ts=lambda s:s.split('T')[1].split('+')[0]
        lines.append(f"|{r['unit']}|{ts(r['gpio_off_at'])}|{ts(r['cleared_at'])}|{ts(r['restart_at'])}|{ts(r['retrip_at'])}|{r['actual_off_s']}|{r['restart_to_retrip_s']}|")
    lines += ['',
        '根因链：316 ErrorCheck.c:210的ErrorReset只保留尚未解除的高压保护，随后清除600～727，未保留仍异常的低压保护；CompErrAction:548又要求CompRunTime大于启动检测屏蔽时间。保护停机后运行秒数归零，报警被复位清掉也不能立即重新确认。再次开机后仍重新经历制热60秒屏蔽及5秒确认，才重新保护。',
        '', '最低停机120秒仍执行；本轮重启并非绕过最低停机。两台健康二号系统在低压专项期间持续保持输出。故障保护停机优先于正常最低运行180秒。',
        '', '当前ARM另完成两路14项对照，见低压未解除复位缺陷_当前ARM对照.json。本轮在线为两台一号系统，不扩大为两台全部四路在线验证。',
        '', '## 排气探头报警闪清','',
        '**本轮确认模拟输入不连续导致所观察的报警闪清，未确认新增排气保护固件缺陷。** 两轮均从外机2一号系统制热运行开始，只写原始采集数据模拟探头失效；测试段不发复位。',
        '', '|采集方式|报警1→0次数|8秒后抓到短时正常状态次数|最大模拟刷新间隙秒数|测试段复位命令均为0|',
        '|---|---:|---:|---:|---|']
    for r in z['probe']:
        lines.append(f"|{r['label']}|{r['alarm_falls']}|{r['normal_status_samples']}|{r['max_injection_gap_s']:.3f}|{r['all_reset_commands_zero']}|")
    lines += ['',
        '明确证据：第一轮13:20:21.135，原始NTC_AD[3]=1564，SensorStatus[9]=0，SensorErrCount[9]=0，SensorErr[9]=0，615=0，1402=0；13:20:21.166，原始值重新为0、SensorStatus[9]=1，但615仍为0，计数重新累计。13:20:27.008及13:20:46.668也抓到相同有效原始输入／清零链路。',
        '', '第二轮只直接采到计数50→0和报警清除，没有直接采中短时正常状态，故不将其写成第二次直接抓到有效原始值的证据。第一轮的直接输入证据、两轮计数变化和当前ARM对照分别保留。',
        '', '原因：SWD跨板采集和本板诊断读取期间，原始模拟刷新存在间隙，真实正常采样进入20点滤波。Get_temp16按有效原始数据把探头状态改为正常，SensorErrAction:462～475随即自动清探头报警和确认计数；模拟恢复无效后，又必须连续确认5秒。只看约0.2秒一次且位于重新注入之后的温度记录，会漏掉短时恢复。',
        '', '当前ARM对照：从已报警状态开始，滤波20点中混入6点正常采样即可产生有效温度并清615；随后恢复无效又重新确认。持续无效100秒时报警始终保持。见排气探头采样间隙_当前ARM对照.json。',
        '', '**两轮模拟保持均有间隙，不能把密集采集那一轮算作“连续断线板测通过”。** 若继续验收真实持续断线，应采用物理断开对应NTC，或先修正原始输入模拟的连续性。原失败记录保留，不将本轮工具执行完成等同于保护全部验收通过。',
        '', '## 收尾及证据边界','',
        f"最终独立复读：{z['final_independent_readback_at']}。三板Flash全量与原构建HEX一致，源码清单与构建清单一致，原配置无非预期差异；机组正常停机，压机／风机／四通阀GPIO关闭，故障和Y05软件状态为0，环温1298仍为300秒。",
        '', '本轮没有修改固件，也未验证真实带载压缩机、制冷剂或物理传感器断线。所有原始JSONL、计数高速记录、外机DO变化和最终独立复读保留在本目录。',
        '', '低压项应单独修复有效故障的复位保持；排气项应先修正测试模拟方式，不能据此扩大修改保护逻辑。']
    (day/'复现报告.md').write_text('\n'.join(lines)+'\n','utf8')
    print(json.dumps(z,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
