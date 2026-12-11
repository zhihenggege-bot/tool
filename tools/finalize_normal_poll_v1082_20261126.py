"""Summarize raw GPIO edges and communication evidence after real bench run."""
import json
from pathlib import Path
from build_normal_poll_v1082_20261126 import OUT,DAY,inventory
from deploy_production_v1064_v1246_20261118 import sha

def main():
    folder=DAY/'板测_2'
    q=json.loads((folder/'结果.json').read_text('utf8'))
    assert q['passed'] and q['restored']
    rows=[json.loads(s) for s in (folder/'原始同步采样.jsonl').read_text('utf8').splitlines()]
    steady=[z for z in rows if z['t']>=q['recovered']['t']]
    bad=[z for z in steady if z['boards'][0]['gate']!=0 or z['boards'][0]['comm'][2:]!=[0,0] or z['boards'][0]['settings'][2:]!=[1,1]]
    assert not bad,('normal comm/settings dropout',bad[:2])
    summary=dict(passed=True,normal_samples=len(steady),normal_seconds=steady[-1]['t']-steady[0]['t'],false_comm_or_settings_samples=0,units={})
    for u in (3,4):
        times=[];ages=[];edges=[];last=None;ao_edges=[];last_ao=None
        for z in steady:
            a=z['boards'][0];tick=a['last_response'][u-1]
            if not times or times[-1]!=tick:times.append(tick)
            ages.append(a['tick']-tick)
            r=next(r for r in z['boards'][1:] if r['station']==u)
            if z['t']<q['start_written']['t']:continue
            if last is not None:
                for i,(old,new) in enumerate(zip(last,r['GPIO'])):
                    if old!=new:edges.append(dict(at=z['at'],t=z['t'],after_start_seconds=z['t']-q['start_written']['t'],after_stop_seconds=z['t']-q['stop_written']['t'] if z['t']>=q['stop_written']['t'] else None,output=f'Y{i:02}',value=new))
            if last_ao is not None and last_ao!=r['AO']:ao_edges.append(dict(at=z['at'],after_start_seconds=z['t']-q['start_written']['t'],value=r['AO']))
            last=r['GPIO'];last_ao=r['AO']
        starts=[e for e in edges if e['output'] in ('Y00','Y01') and e['value']==1]
        stops=[e for e in edges if e['output'] in ('Y00','Y01') and e['value']==0]
        assert len(starts)==2 and len(stops)==2,(u,starts,stops)
        assert not any(e['output'] in ('Y04','Y05') and e['value'] for e in edges),(u,'cooling fourway ON')
        summary['units'][str(u)]=dict(max_observed_valid_response_gap_ms=max(b-a for a,b in zip(times,times[1:])),max_observed_response_age_ms=max(ages),
            compressor_start_gap_seconds=starts[1]['t']-starts[0]['t'],compressor_stop_gap_seconds=stops[1]['t']-stops[0]['t'],GPIO_edges=edges,AO_edges=ao_edges)
        assert summary['units'][str(u)]['max_observed_valid_response_gap_ms']<3000
    (DAY/'板测汇总及DO时序.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
    lines=['# V10.82 制冷外机DO实测时序','', '时间为首次SWD观测到GPIO变化的时刻，约0.1～0.2秒采样；不是继电器触点电气测量。','',f"开机指令：{q['start_written']['at']}；正常停机指令：{q['stop_written']['at']}。",'']
    for u,s in summary['units'].items():
        lines.extend([f'## 外机{u}', '', '| 时间 | 输出 | 动作 | 开机后秒数 | 停机指令后秒数 |','|---|---|---|---:|---:|'])
        for e in s['GPIO_edges']:
            off='' if e['after_stop_seconds'] is None else f"{e['after_stop_seconds']:.2f}"
            lines.append(f"| {e['at'][11:23]} | {e['output']} | {'开' if e['value'] else '关'} | {e['after_start_seconds']:.2f} | {off} |")
        lines.extend(['',f"两台压机启动间隔{s['compressor_start_gap_seconds']:.2f}秒，卸载间隔{s['compressor_stop_gap_seconds']:.2f}秒。",''])
    (DAY/'制冷外机DO动作顺序.md').write_text('\n'.join(lines),'utf8')
    arm=json.loads((DAY/'ARM_regression.json').read_text('utf8'))
    assert arm['passed'] and inventory()==q['source_inventory']
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
    assert m['source_inventory']==inventory() and all(sha(OUT/'PRODUCTION'/n)==v for n,v in m['artifacts'].items())
    m.update(hardware_tested=True,board_evidence=str(DAY/'板测汇总及DO时序.json'))
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(m,indent=2),'utf8')
    p=DAY/'修复及测试结论.md';text=p.read_text('utf8').replace('（进行中）','（已完成本轮板测）')
    text+='\n## 最终验收\n\n'
    text+=f"- 正式档编译0错误0警告，{len(arm['checks'])}项当前ARM检查通过；原保护120/180秒边界通过。\n"
    text+='- 仅330烧录V10.82，逐字节校验Flash；316 V12.58未改、未重烧，站号3/4及4台配置保留。\n'
    text+='- 板上1300快速退出/重入3次通过；3号CPU暂停无应答时596报警、4号保持在线；恢复后自动补齐参数。\n'
    text+=f"- 恢复后正常模式连续{summary['normal_seconds']:.1f}秒、{summary['normal_samples']}组同步采样，3/4无通讯故障或设置无效样本；120秒停机观察完整通过。\n"
    text+='- 制冷四台压机GPIO均实际开启，正常卸载停机完成；四通阀在制冷中未得电。DO顺序及AO变化见独立时序记录。\n'
    for u,s in summary['units'].items():text+=f"- 外机{u}最大有效应答间隔{s['max_observed_valid_response_gap_ms']}毫秒，压机启动间隔{s['compressor_start_gap_seconds']:.2f}秒、卸载间隔{s['compressor_stop_gap_seconds']:.2f}秒。\n"
    text+='- 最终正常停机、1300=0，设置核对恢复一致。未进行新的2小时稳定性及端子电压/触点测量。\n'
    p.write_text(text,'utf8')
    print(json.dumps({k:v for k,v in summary.items() if k!='units'},ensure_ascii=False))
    print('FINAL EVIDENCE AND DO SEQUENCE SAVED',flush=True)

if __name__=='__main__':main()
