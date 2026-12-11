"""Summarize the fully sampled Nov27 cycle; keep measured timing exceptions."""
import json
import argparse
from pathlib import Path

R=Path(__file__).resolve().parents[1]
DAY=R/'测试证据/完整启停补测_20261127'

def main():
    global DAY
    ap=argparse.ArgumentParser();ap.add_argument('--attempt',default='1');args=ap.parse_args()
    if args.attempt!='1':DAY=DAY.with_name(DAY.name+'_第'+args.attempt+'轮')
    q=json.loads((DAY/'结果.json').read_text('utf8'))
    rows=[json.loads(s) for s in (DAY/'原始同步采样.jsonl').read_text('utf8').splitlines()]
    assert q['passed'] and q['restored']
    start=q['start_written']['t'];stop=q['stop_written']['t']
    summary=dict(start=q['start_written'],stop=q['stop_written'],last_sample=rows[-1]['at'],samples=len(rows),
        elapsed_seconds=rows[-1]['t']-rows[0]['t'],capture_complete=True,units={},indoor_edges=[],timing_exceptions=[],
        final_state=q['cleanup']['boards'][0]['state'],final_EEV=rows[-1]['boards'][0]['EEV_current'])
    lines=['# 2026-11-27 完整制冷启停补测','',f"开机指令：{q['start_written']['at']}；正常停机指令：{q['stop_written']['at']}。",'',
        '330 V10.82／316 V12.58正式档，两块外机板站号1、4，配置4台。只通过330写398=1／0，未修改保护、温度、机型、站号或固件。', '',
        'DO为板上GPIO寄存器观测，AO和EEV步数为软件量，不能代替端子电压、触点或实际阀位。时间为首次观测，约0.1～0.2秒采样；各板使用各自read_t，仍存在顺序读取误差。','']
    for u in (1,4):
        edges=[];last=None;times=[];faults=[];comm=[];eev=[];previous_eev=[None,None]
        for z in rows:
            a=z['boards'][0];r=next(b for b in z['boards'][1:] if b['station']==u)
            stamp=r.get('read_t',z['t']);at=r.get('read_at',z['at'])
            if last is not None:
                for i,(old,new) in enumerate(zip(last,r['GPIO'])):
                    if old!=new:edges.append(dict(at=at,t=stamp,output=f'Y{i:02}',value=new,after_start_s=stamp-start,after_stop_s=stamp-stop if stamp>=stop else None))
            last=r['GPIO']
            tick=a['last_response'][u-1]
            if not times or times[-1]!=tick:times.append(tick)
            if any(r['faults']):faults.append(dict(at=z['at'],faults=r['faults']))
            if a['comm'][u-1]:comm.append(z['at'])
            for c in (0,1):
                i=(u-1)*2+c
                val=(a['EEV_target'][i],a['EEV_current'][i],a['preopen_ready'][i])
                old=previous_eev[c]
                if old is not None:
                    event=None
                    if val[0]==200 and old[0]!=200:event='预开目标200步'
                    elif val[1]==200 and old[1]!=200:event='首次观测到200步'
                    elif val[2]==1 and old[2]!=1:event='到位等待完成'
                    elif z['t']>=stop and val[1]==0 and old[1]!=0:event='停机后归零'
                    if event:eev.append(dict(at=z['at'],t=z['t'],comp=c+1,event=event,current=val[1],preopen_tick=a['preopen_tick'][i]))
                previous_eev[c]=val
        on={e['output']:e for e in edges if e['value'] and e['output'] in ('Y00','Y01')}
        off={e['output']:e for e in edges if not e['value'] and e['output'] in ('Y00','Y01','Y02','Y03','Y07')}
        assert set(on)=={'Y00','Y01'} and 'Y00' in off and 'Y01' in off,(u,'missing comp edge')
        fanoffs=[e for e in edges if not e['value'] and e['output'] in ('Y02','Y03','Y07')]
        lastoff=max(off['Y00']['t'],off['Y01']['t'])
        fan_delta=min(e['t'] for e in fanoffs)-lastoff if fanoffs else None
        s=dict(GPIO_edges=edges,EEV_events=eev,compressor_start_gap_s=abs(on['Y01']['t']-on['Y00']['t']),
            compressor_stop_gap_s=abs(off['Y01']['t']-off['Y00']['t']),last_comp_to_first_fan_off_s=fan_delta,
            fourway_always_off=not any(any(next(b for b in z['boards'][1:] if b['station']==u)['GPIO'][4:6]) for z in rows),
            nonzero_fault_samples=faults,comm_fault_samples=comm,max_observed_response_gap_ms=max(b-a for a,b in zip(times,times[1:])))
        s['start_preopen_checks']=[]
        for c,key in ((0,'Y00'),(1,'Y01')):
            edge=on[key];prior=[z for z in rows if z['t']<=edge['t']]
            a=prior[-1]['boards'][0];i=(u-1)*2+c
            wait_elapsed=(a['tick']-a['preopen_tick'][i])/1000
            s['start_preopen_checks'].append(dict(comp=c+1,current=a['EEV_current'][i],ready=a['preopen_ready'][i],seconds_since_preopen_timing=wait_elapsed))
        if fan_delta is not None and fan_delta<15:
            summary['timing_exceptions'].append(dict(unit=u,item='末台压机实际关闭后风机未满15秒即关',measured_seconds=fan_delta,scope='current uncompensated second-pulse counter, source+previousARM evidence; timestamps have sampling tolerance'))
        summary['units'][str(u)]=s
        lines += [f'## 外机{u} DO顺序','', '| 首次观测时间 | 输出 | 动作 | 开机后秒数 | 停机后秒数 |','|---|---|---|---:|---:|']
        for e in edges:
            after='' if e['after_stop_s'] is None else f"{e['after_stop_s']:.3f}"
            lines.append(f"| {e['at'][11:23]} | {e['output']} | {'开' if e['value'] else '关'} | {e['after_start_s']:.3f} | {after} |")
        lines += ['',f"压机启动间隔{s['compressor_start_gap_s']:.3f}秒；卸载间隔{s['compressor_stop_gap_s']:.3f}秒；末台压机关→首个风机输出关{fan_delta:.3f}秒。",'',
            '| EEV事件 | 压机 | 时间 |','|---|---:|---|']
        lines += [f"| {e['event']} | {e['comp']} | {e['at'][11:23]} |" for e in eev]
        lines += ['',f"有效应答最大观测间隔{s['max_observed_response_gap_ms']}毫秒；通讯故障样本{len(comm)}；外机保护故障非零样本{len(faults)}；制冷四通阀始终失电：{s['fourway_always_off']}。",'']
    last=None
    for z in rows:
        a=z['boards'][0];v=(a['state'][9],a['AO'][7],a['AO'][4],a['output'][4],a['output'][7])
        if last is not None and v!=last:
            summary['indoor_edges'].append(dict(at=z['at'],t=z['t'],step=v[0],supplyAO=v[1],returnAO=v[2],Y04=v[3],Y07=v[4]))
        last=v
    lines+=['## 室内启停及最终状态','','| 时间 | 步骤 | 送风AO | 回风AO | Y04 | Y07 |','|---|---:|---:|---:|---:|---:|']
    lines += [f"| {e['at'][11:23]} | {e['step']} | {e['supplyAO']} | {e['returnAO']} | {e['Y04']} | {e['Y07']} |" for e in summary['indoor_edges']]
    lines+=['',f"最终330[709]={summary['final_state'][9]}，398=0，1300=0；室内8路EEV软件步数={summary['final_EEV']}；设置核对无意外变化。",'', '## 验收边界','',
        '完整捕获开机至最终步骤0；是否符合每项秒数以实测表为准。若末台压机至风机关闭不足15秒，单列为未解决差异，不把“流程跑完”写成全部时序符合。无新增固件修改；本轮不证明物理电压、实际阀位或2小时稳定性。']
    summary['all_timing_accepted']=not summary['timing_exceptions']
    (DAY/'时序汇总.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
    (DAY/'完整启停时序与结论.md').write_text('\n'.join(lines),'utf8')
    print(json.dumps({k:v for k,v in summary.items() if k not in ('units','indoor_edges')},ensure_ascii=False))
    for u,s in summary['units'].items():print(u,{k:v for k,v in s.items() if k not in ('GPIO_edges','EEV_events','nonzero_fault_samples','comm_fault_samples')})

if __name__=='__main__':main()
