"""Independent four-channel exhaust reset evidence, restore readback and report."""
import csv
import json
import struct
import time
from build_exhaust_reset_v1265_20261203 import OUT,DAY,inventory
import deploy_production_v1064_v1246_20261118 as d
from deploy_fan_clock_v1261_20261202 import BOARDS,gpio
from board_current_cool_heat_20261202 import Bench as Aligned


def records(p):return [json.loads(s) for s in p.read_text('utf8').splitlines()]


def main():
    path=max(DAY.glob('板测_*.json'));b=json.loads(path.read_text('utf8'))
    assert b.get('finished') and b.get('restored') and not b.get('error'),(b.get('error'),b.get('cleanup_error'))
    q=dict(started=d.now(),passed=False,source=path.name,cases=[],boards=[],checks={})
    checks=q['checks'];checks['sequence_completed']=b.get('sequence_completed',False)
    checks['four_cases_complete']=len(b['exhaust_cases'])==4
    points={u:[] for u in ('1','2')}
    raw=records(path.with_name(path.stem+'_保护输入及DO.jsonl'))
    for z in raw:
        for u,v in z['outdoor'].items():points[u].append(dict(at=v['at'],t=v['gpio_t'],gpio=v['gpio'],phase=z['phase'],source='full_DO'))
    for case in b['exhaust_cases']:
        rr=records(DAY/case['trace']);c=case['system']-1
        item=dict(name=case['name'],system=c+1,alarm=case['alarm'],trace=case['trace'],stages=[],resets=case['resets'])
        for stage in case['stages']:
            # The worker records one in-flight sample after the main thread
            # snapshots its last row. Select the immutable raw phase, retaining
            # that final sample instead of truncating by the summary snapshot.
            rows=[r for r in rr if r['phase']==case['label']+' '+stage['stage']]
            assert rows
            tail=[r for r in rows if r['t']>=rows[-1]['t']-2]
            r=dict(stage=stage['stage'],first_at=rows[0]['at'],last_at=rows[-1]['at'],sample_count=len(rows),
                span_s=round(rows[-1]['t']-rows[0]['t'],3),max_refresh_gap_s=max(z['max_feed_gap_s'] for z in rows),
                alarm_values=sorted({z['parameters'][str(602+c)] for z in tail}),
                tail_comp_GPIO=sorted({z['gpio'][c] for z in tail}),
                tail_fourway_GPIO=sorted({z['gpio'][4+c] for z in tail}),
                healthy_partner_held=all(z['gpio'][1-c]==z['gpio'][5-c]==1 for z in rows),
                other_outdoor_held=all(all(g[:2]+g[4:6]) for z in rows for g in z['other_gpio'].values()),
                production=all(z['indoor']['1299']==z['indoor']['1300']==0 for z in rows))
            accepted=stage['stage']=='valid cooled manual reset accepted'
            r['passed']=r['alarm_values']==[0 if accepted else 1] and r['healthy_partner_held'] and r['other_outdoor_held'] and r['production'] and r['max_refresh_gap_s']<.05
            if not accepted:r['passed'] &= r['tail_comp_GPIO']==r['tail_fourway_GPIO']==[0]
            if stage['stage']=='below recovery125s without reset':
                r['passed'] &= r['span_s']>=124 and all(z['parameters'][str(602+c)]==1 and z['gpio'][c]==z['gpio'][4+c]==0 for z in rows)
            item['stages'].append(r)
        item['passed']=case['passed'] and bool(case.get('reloaded')) and all(r['passed'] for r in item['stages'])
        item['reloaded_at']=case['reloaded']['outdoor'][case['name'][-1]]['at']
        q['cases'].append(item)
        for z in rr:
            points[case['name'][-1]].append(dict(at=z['at'],t=z['t'],gpio=z['gpio'],phase=z['phase'],source=case['trace']))
            for name,values in z['other_gpio'].items():points[name[-1]].append(dict(at=z['at'],t=z['t'],gpio=values,phase=z['phase'],source=case['trace']))
    checks['four_exhaust_manual_reset_trace_pass']=len(q['cases'])==4 and all(r['passed'] for r in q['cases'])
    q['analysis_method']='Use complete immutable JSONL phase, including final in-flight sample; original truncated-summary analysis retained separately.'
    edges=[]
    for u,rr in points.items():
        rr.sort(key=lambda z:z['t'])
        for a,z in zip(rr,rr[1:]):
            for ch,(old,new) in enumerate(zip(a['gpio'],z['gpio'])):
                if old!=new:edges.append(dict(at=z['at'],unit=int(u),output=f'Y{ch:02}',before=old,after=new,observation_gap_s=round(z['t']-a['t'],3),phase=z['phase'],source=z['source']))
    with (DAY/'全部外机DO时序.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['at','unit','output','before','after','observation_gap_s','phase','source']);w.writeheader();w.writerows(sorted(edges,key=lambda z:z['at']))
    for name,uid,target in [('330','50FF73067289515145451367','stm32f407ze')]+BOARDS:
        kind='330' if name=='330' else '316';image=OUT/('PRODUCTION/PSC330_V10.90_PRODUCTION.hex' if kind=='330' else 'PRODUCTION/PSC316_V12.65_PRODUCTION.hex')
        sy=d.symbols(image.with_suffix('.axf'))
        with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
            t=ss.target
            def words(a,n):return Aligned.words(t,sy['Parameter']+2*a,n)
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
                while any(t.read16(sy['Parameter']+2*a)!=t.read16(sy['Old_Parameter']+2*a) for a in addresses):
                    assert time.monotonic()<end,'restored parameters not saved';time.sleep(.2)
                row['restored_parameter_save_shadow_matches']=True
            else:
                row['gpio']=gpio(t);assert not any(row['gpio'][:6])
                row['ambient_offset']=words(1586,1)[0];assert row['ambient_offset']==b['ambient_offsets_before'][name[-1]]
            q['boards'].append(row)
    checks['three_boards_restored']=len(q['boards'])==3
    checks['source_matches_manifest']=inventory()==json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))['source_inventory']
    q['passed']=all(checks.values());q['finished']=d.now()
    (DAY/'独立板测分析及最终恢复.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8');assert q['passed'],q['checks']
    arm=json.loads((DAY/'排气高温人工复位ARM专项及回归.json').read_text('utf8'))
    lines=['# 排气高温人工复位修复及测试','',
        '2026-12-03；316 V12.65 PRODUCTION正式档，两台均烧录并全量回读；330 V10.90未修改、未重新烧录。动力负载断开，仅继电器／指示灯。',
        '', '## 修改范围','',
        '仅修改316 ErrorCheck.c及User.h版本号。排气高温602／603一旦触发，即保持报警和对应系统停机，不再在降温后自动清除；有效的对应排气探头读数小于等于[29]恢复温度，并收到人工复位命令，才允许清除。高温、恢复温度以上、探头无效或9999时，复位均保留既有高温报警。',
        '', '触发阈值[28]、原有确认时间[25]、高低压保护、传感器故障自动恢复、EEV、风机和四通阀时序保持原值。最低停机120秒、最低运行180秒、压机间隔30秒、EEV到位等待10秒、四通阀启动30秒和环温300秒未缩短。故障保护仍可优先停机。',
        '', '## 验证','',
        f"重新编译0错误0警告。当前ARM专项及回归{arm['count']}项通过，包括新旧恢复差异、恢复温度边界、无效探头、两路独立保护，以及V12.64低压修复、高压、S02/S04/S05、风机计时和四通阀保持。S05历史脚本保留，新版本回归单独按此次人工复位要求调整降温恢复预期。",
        '', '两台四路逐路板测：135℃触发；高温复位拒绝；降到触发值与恢复值之间复位拒绝；探头无效复位拒绝；降至恢复温度以下125秒不复位，报警及停机保持；人工复位后消警并按原流程重载。每路均记录伙伴系统及另一台外机持续运行。',
        '', '|外机|系统|报警|降温后不复位保持起点|终点|记录跨度秒|各阶段判据|',
        '|---|---|---|---|---|---:|---|']
    for r in q['cases']:
        s=next(s for s in r['stages'] if s['stage']=='below recovery125s without reset')
        ts=lambda x:x.split('T')[1].split('+')[0]
        lines.append(f"|{r['name']}|{r['system']}|{r['alarm']}|{ts(s['first_at'])}|{ts(s['last_at'])}|{s['span_s']}|通过|")
    lines += ['',
        '## 恢复与限制','',
        f"最终独立复读完成：{q['finished']}。三块板程序与构建HEX全量一致、源码与构建清单一致；原参数和温度偏移恢复，保存镜像匹配；机组正常停机、外机DO关闭、故障及Y05软件状态为0。",
        '', '烧录前第一次检查发现外机1已有606高压锁存，未执行烧录。只读确认原始及确认输入已正常、全部输出关闭后，以正常330[524]复位解除，再重新检查并烧录；失败检查、输入核对及正常复位记录均保留。该原有报警的最初触发来源未在本次前置采集中确定，不将其归因于本次排气修改。',
        '', '全部原始模拟记录、复位时刻、报警及EEV软件位置、外机DO时序和独立复读保留。板测是输入模拟及GPIO验证，不替代真实带冷媒压缩机、触点、电压及阀机械位置验收。本次未修改已单列的低压约8秒确认差异、全压机故障整机复位锁定或S06。']
    lines += ['', '分析脚本初次按主线程摘要的末样本时间截断，漏掉采集线程正在完成的最后一条原始记录，使两路统计跨度低于124秒。已保留原未通过分析；改为按原始JSONL的完整阶段标记筛选，判据未放宽。阶段控制等待125秒，表内列实际首末样本跨度，采样间隔约0.66秒。']
    (DAY/'修复及测试报告.md').write_text('\n'.join(lines)+'\n','utf8')
    print('V12.65 FOUR EXHAUST CHANNELS INDEPENDENT ACCEPTANCE PASS',q['checks'],q['finished'],flush=True)


if __name__=='__main__':main()
