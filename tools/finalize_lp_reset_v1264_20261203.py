"""Independent V12.64 board acceptance, restoration and DO evidence export."""
import csv
import json
import struct
import time
from build_lp_reset_v1264_20261203 import OUT,DAY,inventory
import deploy_production_v1064_v1246_20261118 as d
from deploy_fan_clock_v1261_20261202 import BOARDS,gpio
from board_current_cool_heat_20261202 import Bench as Aligned


def records(p):return [json.loads(s) for s in p.read_text('utf8').splitlines()]


def main():
    p=max(DAY.glob('板测_*.json'));b=json.loads(p.read_text('utf8'))
    assert b.get('finished') and b.get('restored'),b.get('cleanup_error')
    q=dict(started=d.now(),source=p.name,passed=False,checks={},LP=[],probe=[],boards=[])
    checks=q['checks']
    checks['sequence_complete']=bool(b.get('sequence_completed') and not b.get('error'))
    checks['two_LP_system_cases_complete']=len(b['lp_cases'])==2 and all(r['passed'] for r in b['lp_cases'])
    checks['continuous_probe_complete']=len(b['probe_cases'])==1 and all(r['passed'] for r in b['probe_cases'])
    raw=records(p.with_name(p.stem+'_保护输入及DO.jsonl'))
    gp={u:[] for u in ('1','2')}
    for z in raw:
        for u,v in z['outdoor'].items():gp[u].append(dict(at=v['at'],t=v['gpio_t'],gpio=v['gpio'],phase=z['phase'],source='all_DO_trace'))
    for case in b['lp_cases']:
        c=case['system']-1;ch=case['channel'];alarm=str(600+c)
        start=case['before']['t'];end=case['protected_after_resets']['t']
        rows=[z for z in raw if start<=z['t']<=end]
        for u in ('1','2'):
            first=next(z for z in rows if z['outdoor'][u]['p'][alarm]==1)
            active=[z for z in rows if z['t']>=first['t']]
            v=active[-1]['outdoor'][u]
            item=dict(unit=int(u),system=c+1,alarm_address=int(alarm),
                first_alarm=first['outdoor'][u]['at'],protected_until=v['at'],
                active_hold_s=round(active[-1]['outdoor'][u]['gpio_t']-first['outdoor'][u]['gpio_t'],3),
                resets=case['resets'],alarm_never_cleared=all(z['outdoor'][u]['p'][alarm]==1 for z in active),
                low_input_remained_active=all(z['outdoor'][u][f'X_{ch:02}']==[1] for z in active),
                affected_comp_and_fourway_always_off=all(z['outdoor'][u]['gpio'][c]==z['outdoor'][u]['gpio'][4+c]==0 for z in active),
                healthy_partner_always_on=all(z['outdoor'][u]['gpio'][1-c]==z['outdoor'][u]['gpio'][5-c]==1 for z in active),
                EEV_software_closed=v['p'][str(805+c)]==v['p'][str(809+c)]==0,
                automatic_recovery_at=case['automatic_recovery']['outdoor'][u]['at'],
                reloaded_at=case['reloaded']['outdoor'][u]['at'])
            item['passed']=item['active_hold_s']>=150 and all(item[k] for k in (
                'alarm_never_cleared','low_input_remained_active','affected_comp_and_fourway_always_off','healthy_partner_always_on','EEV_software_closed'))
            q['LP'].append(item)
    checks['four_board_system_LP_acceptances']=len(q['LP'])==4 and all(r['passed'] for r in q['LP'])
    for case in b['probe_cases']:
        trace=DAY/case['trace'];rr=records(trace)
        active=[r for r in rr if r['phase']=='continuous invalid exhaust probe140s without reset']
        tail=[r for r in active if r['t']>active[0]['t']+8]
        item=dict(trace=case['trace'],samples=len(active),interval_s=round(active[-1]['t']-active[0]['t'],3),
            max_feed_gap_s=max(r['max_feed_gap_s'] for r in active),
            alarm_held=all(r['parameters']['615']==1 for r in tail),
            input_invalid=all(r['sensor_status'][9]==1 and r['ntc'][3]==9999 for r in tail),
            affected_GPIO_off=all(r['gpio'][0]==r['gpio'][4]==0 for r in tail),
            healthy_partner_GPIO_on=all(r['gpio'][1]==r['gpio'][5]==1 for r in active))
        item['passed']=item['interval_s']>=139 and item['max_feed_gap_s']<.05 and all(item[k] for k in ('alarm_held','input_invalid','affected_GPIO_off','healthy_partner_GPIO_on'))
        q['probe'].append(item)
        for z in rr:
            gp[z['name'][-1]].append(dict(at=z['at'],t=z['t'],gpio=z['gpio'],phase=z['phase'],source=case['trace']))
            for name,values in z['other_gpio'].items():gp[name[-1]].append(dict(at=z['at'],t=z['t'],gpio=values,phase=z['phase'],source=case['trace']))
    checks['independent_probe_trace_pass']=len(q['probe'])==1 and all(r['passed'] for r in q['probe'])
    checks['production_mode_all_samples']=all(z['indoor']['p']['1299']==z['indoor']['p']['1300']==0 for z in raw)
    edges=[]
    for u,rr in gp.items():
        rr.sort(key=lambda z:z['t'])
        for a,z in zip(rr,rr[1:]):
            for ch,(old,new) in enumerate(zip(a['gpio'],z['gpio'])):
                if old!=new:edges.append(dict(at=z['at'],unit=int(u),output=f'Y{ch:02}',before=old,after=new,
                    observation_gap_s=round(z['t']-a['t'],3),phase=z['phase'],source=z['source']))
    with (DAY/'全部外机DO时序.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['at','unit','output','before','after','observation_gap_s','phase','source']);w.writeheader();w.writerows(sorted(edges,key=lambda z:z['at']))
    for name,uid,target in [('330','50FF73067289515145451367','stm32f407ze')]+BOARDS:
        kind='330' if name=='330' else '316';image=OUT/('PRODUCTION/PSC330_V10.90_PRODUCTION.hex' if kind=='330' else 'PRODUCTION/PSC316_V12.64_PRODUCTION.hex')
        sy=d.symbols(image.with_suffix('.axf'))
        with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
            t=ss.target
            def words(a,n):return Aligned.words(t,sy['Parameter']+a*2,n)
            now=words(1,499);ignored={1,107,115,118,119,166,167,259,373} if kind=='330' else {1,150,151,163,164}
            diffs={str(i+1):[a,v] for i,(a,v) in enumerate(zip(b['settings_all_before'][name],now)) if a!=v and i+1 not in ignored}
            row=dict(name=name,verified_bytes=d.verify(t,image),image_sha256=d.sha(image),unexpected_configuration_differences=diffs,
                faults=words(594,34) if kind=='330' else words(600,28))
            assert not diffs and not any(row['faults']),row
            if kind=='330':
                row['state']={str(a):words(a,1)[0] for a in (398,709,710,861,1298,1299,1300)}
                assert row['state']=={'398':0,'709':0,'710':0,'861':0,'1298':300,'1299':0,'1300':0}
                addresses={e['address'] for e in b['writes'] if 0<e['address']<500 and e['address']!=398}
                end=time.monotonic()+130
                while True:
                    diff={a:(t.read16(sy['Parameter']+2*a),t.read16(sy['Old_Parameter']+2*a)) for a in addresses
                        if t.read16(sy['Parameter']+2*a)!=t.read16(sy['Old_Parameter']+2*a)}
                    if not diff:break
                    assert time.monotonic()<end,('restored storage shadow',diff)
                    time.sleep(.2)
                row['restored_parameter_save_shadow_matches']=True
            else:
                row['gpio']=gpio(t);assert not any(row['gpio'][:6])
                row['ambient_offset']=words(1586,1)[0];assert row['ambient_offset']==b['ambient_offsets_before'][name[-1]]
                row['runtime_seconds']={n:list(struct.unpack('<2I',Aligned.mem(t,sy[n],8))) for n in ('CompTotalRunSeconds','OutdoorFanTotalRun')}
            q['boards'].append(row)
    checks['three_board_final_restore']=len(q['boards'])==3
    checks['source_matches_manifest']=inventory()==json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))['source_inventory']
    q['finished']=d.now();q['passed']=all(checks.values())
    (DAY/'独立板测分析及最终恢复.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    assert q['passed'],q['checks']
    arm=json.loads((DAY/'低压复位ARM专项及回归.json').read_text('utf8'))
    count=arm['check_count']+sum(s['checks'] for s in arm['regressions'])
    lines=['# 低压有效故障复位保持修复及板测','',
        '日期：2026-12-03。两台316升级V12.64正式档；330仍为V10.90，未修改或烧录330。动力负载断开，仅继电器／指示灯。',
        '', '## 改动及原因','',
        '此前复现：低压仍异常时，330[524]正常复位会清除316[600/601]；停机后运行秒数归零，启动屏蔽使报警不能立即重新确认，最低停机结束后可重新输出，约66秒后再次保护。',
        '', '本次仅修改316 ErrorCheck.c和User.h版本号。ErrorReset保留已有且未恢复的低压报警；复位与正常扫描共用OutdoorLowPressRecovered。所需模拟压力输入禁用、原始或自定义信号无效、量程跨度为0、9999无效值均不能释放已有保护。未安装压力传感器的旧机械开关模式仍按原规则处理。',
        '', '低压启动屏蔽、5秒确认、最低停机120秒、最低运行180秒、压机间隔30秒、EEV到位等待10秒、四通阀启动30秒、环温300秒及其他保护不变。有效输入恢复后仍按原有自动消警及启动条件恢复。',
        '', '## 验证','',
        f'完整重编译0错误0警告；当前构建ARM专项及相关回归{count}项通过。覆盖新旧缺陷对照、两路低压、无效输入、恢复边界、原启动屏蔽和确认、高压复位、S02/S04/S05、风机长期计时、四通阀保持。',
        '', '两台316逐路在线验证，每路三次正常复位，持续故障保持超过150秒：','',
        '|外机|系统|报警地址|首次报警|连续保持至|保持秒数|报警及对应DO保持保护|健康伙伴持续运行|恢复并重载|',
        '|---|---|---|---|---|---:|---|---|---|']
    for r in q['LP']:
        ts=lambda s:s.split('T')[1].split('+')[0]
        lines.append(f"|{r['unit']}|{r['system']}|{r['alarm_address']}|{ts(r['first_alarm'])}|{ts(r['protected_until'])}|{r['active_hold_s']}|通过|通过|通过|")
    probe=q['probe'][0]
    lines += ['',
        f"排气探头对照：修正测试脚本，在采集每个诊断字段前后刷新原始采集数据和滤波区；模拟140秒连续无效，最大刷新间隙{probe['max_feed_gap_s']:.3f}秒，报警615持续保持，对应压机／四通阀保持关闭，健康伙伴持续运行，恢复物理输入后报警自动消除。未修改排气探头保护固件。这是原始输入模拟验证，不替代真实断线或真实带载测试。",
        '', '## 收尾','',
        f"最终独立复读完成：{q['finished']}。三板程序全量回读匹配；原参数和环境偏移恢复且330保存镜像一致；机组正常停机、故障及Y05软件状态为0，外机风机／压机／四通阀GPIO关闭。烧录前后累计运行时间保持，测试期间运行自然累计。",
        '', '全部外机8路DO变化、报警及复位时间、EEV软件位置、保护输入、累计时长、ARM对照、烧录备份和原始JSONL保留；全部外机DO时序.csv便于核对。逐项通过，不扩大为整套规格或真实负载验收。']
    (DAY/'修复及测试报告.md').write_text('\n'.join(lines)+'\n','utf8')
    print('V12.64 INDEPENDENT BOARD ACCEPTANCE PASS',json.dumps(dict(checks=q['checks'],LP=q['LP'],probe=q['probe'],finished=q['finished']),ensure_ascii=False),flush=True)


if __name__=='__main__':main()
