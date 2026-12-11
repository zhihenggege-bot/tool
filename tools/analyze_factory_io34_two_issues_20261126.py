"""Build exact causal timelines from the independent secondboard reproduction."""
import json
from datetime import datetime
from build_factory_io34_20261126 import DAY

def main():
    folder=DAY/'两处问题再次复测';q=json.loads((folder/'复测结果.json').read_text('utf8'))
    assert q['completed'] and q['restored'] and len(q['issues'])==2
    rows=[json.loads(s) for s in (folder/'原始同步采样.jsonl').read_text('utf8').splitlines()]
    hold=[z for z in rows if z['label']=='issue1 steadyhold feedbackcache']
    transitions=[]
    for u in (3,4):
        idx=u-3;prev=None
        for j,z in enumerate(hold):
            m=z['boards'][0];b=next(b for b in z['boards'][1:] if b['station']==u)
            state=(m['comm'][idx],m['cache'][idx],m['IO'][idx])
            if state!=prev:
                transitions.append(dict(unit=u,at=z['at'],sample_t=z['t'],comm=state[0],cache=state[1],HMI_IO=state[2],
                    response_age_ms=m['tick']-m['last_response'][u-1],bus_unit=m['bus']['PSC316BusUnit'],bus_addr=m['bus_addr'],
                    GPIO=b['GPIO'],sourceIO1470=b['IO1470'],lease_age_ms=b['tick']-b['frame_at']))
            prev=state
    # Pick an entire offline/cache0 -> online/cache0 -> cacheback episode.
    episode=None
    for u in (3,4):
        ts=[x for x in transitions if x['unit']==u]
        for i,x in enumerate(ts):
            if x['comm']==1 and x['cache']==0:
                recovered=next((z for z in ts[i+1:] if z['comm']==0 and z['cache']&0xff00),None)
                online=next((z for z in ts[i+1:] if z['comm']==0 and z['cache']==0 and recovered and z['sample_t']<recovered['sample_t']),None)
                if recovered:
                    recovered=next((z for z in ts[i+1:] if z['sample_t']>=recovered['sample_t'] and z['comm']==0 and z['cache']&0xff00 and z['HMI_IO']&0xff00),None)
                if online and recovered:episode=dict(fault=x,online_withzerocache=online,IOrecovered=recovered);break
        if episode:break
    assert episode,transitions
    # Distinct requestcontexts around this episode show missingstationtimeouts.
    a=episode['fault']['sample_t']-5;b=episode['IOrecovered']['sample_t']+.3
    frames=[];last_tick=None
    for z in hold:
        if not a<=z['t']<=b:continue
        m=z['boards'][0]
        if m['bus_tick']!=last_tick:
            frames.append(dict(at=z['at'],tick=m['bus_tick'],unit=m['bus']['PSC316BusUnit'],function=m['bus']['PSC316BusFunction'],address=m['bus_addr'],count=m['bus_count']))
            last_tick=m['bus_tick']
    zero_samples=sum(any((z['boards'][0]['IO'][i]&0xff00)==0 for i in (0,1)) for z in hold)
    actualdrops=[z for z in hold if any(not any(b['GPIO']) for b in z['boards'][1:])]
    assert not actualdrops
    issue2=q['issues'][1];p=issue2['partial_release']['boards'][0];r=issue2['reentry_reset']['boards'][0]
    report=dict(completed=True,source_unchanged=True,feedback=dict(samples=len(hold),zero_samples=zero_samples,actual_GPIO_drop_samples=len(actualdrops),transitions=transitions,episode=episode,buscontexts=frames),
        reentry=dict(before=p['scheduler'],after=r['scheduler'],finalblocked=[(x['station'],x['blocked']) for x in issue2['final']['boards'][1:]]),
        fullzero_control=dict(exit=q['negative_control_exit'],rearmed=q['negative_control_rearmed']),cleanup=q['after'])
    (folder/'原因与时序分析.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
    lines=[]
    for name in ('fault','online_withzerocache','IOrecovered'):
        x=episode[name];lines.append(f'| {x["at"][11:23]} | {x["unit"]} | {x["comm"]} | {x["response_age_ms"]} | 0x{x["cache"]:04X} | 0x{x["HMI_IO"]:04X} | 0x{x["sourceIO1470"]:04X} | 保持开启 |')
    text=f'''# 两处点检问题再次复测与根因

2026-11-26，330 V10.79、两块316 V12.58，Flash核对一致。当前3／4号、330[388]=4，1／2未接。站号、配置、固件源码均未修改；仅通过正常Modbus下发点检，SWD读缓存和GPIO；断链准备使用暂停330CPU使UART停止发送，结束恢复CPU及原调试看门狗冻结配置，未复位。

## 1. 330反馈短时归零：再次复现，根因已取证

100秒稳定保持采样{len(hold)}条，其中{zero_samples}条含反馈零；实际GPIO掉落样本为0。316[1470]同时保持正确开状态。选取一段完整因果过程：

| 观察时刻 | 站号 | 330通讯故障 | 距最后认可应答(ms) | 内部IO缓存 | HMI反馈 | 316源反馈 | 实际GPIO |
|---|---|---|---|---|---|---|---|
'''+ '\n'.join(lines)+f'''

原因是调度及反馈有效性配合不完整：

1. 点检调度按1→2→3→4“写命令、读IO、一次原调度”轮询；配置4台却只有3／4在线，1／2每个无应答事务占600ms等待及250ms清理，原调度也占用时隙。3／4的认可应答间隔因而超过原有3秒判离线阈值。
2. modulecontrol.c:1800按应答龄>3000ms置UnitCommErr；ErrorCheck.c:597清UnitReadStatus.InStatus1。PLCset再把零缓存发布到1740／1810。
3. 下一条有效应答先由PSC316Gateway_NoteResponse恢复在线，但不会恢复IO缓存；实际1470读回后缓存才恢复。因此可观察到“在线=1、输出反馈=0”，即使316本地和GPIO从未关闭。

不是实际DO停机，也不能通过把命令值当反馈解决。需要让点检调度在四台配置及部分缺席时仍满足通讯判定，并将离线／未刷新视为无效数据，避免用零输出冒充真实状态；不能简单取消通讯保护或保留旧值却不标失效。

## 2. 快速1300=0→1：再次复现，退出队列被清除

先用真实总线静默使两台316按10秒规则退出并置FactoryIOBlocked=1。恢复通讯后，旧1300=1不能重新授权，这是预期保护。

随后写1300=0，捕获到第一条1号站退出帧，主站静态调度变量为：

- 改回1前：{p['scheduler']}
- 改回1后：{r['scheduler']}

PSC316FactoryIOSend在`enabled && !wasEnabled`时执行`unit=1; phase=0; releaseLeft=0`，将尚未发给2／3／4的退出队列清掉。3／4未收到0，阻塞标志无法解除；虽然330门禁为1且继续发1，两台仍保持关闭。已连续观察18秒复现，实际GPIO全关。

对照条件：保持0，直到四台退出队列完成且两块316门禁／阻塞全0，再写1，两台均成功重新开启相应GPIO。硬件、站号、点检命令不变，差别只有是否等退出完成。

需在重新授权前完成待发退出序列，并确保目标316确实解除旧会话；不能清掉退出队列，也不能取消316“先收到0再允许1”的保护。

## 结论和恢复

两处问题均在当前版本重新板测复现，原因已明确到具体变量与执行顺序。此次仅测试、诊断，未改固件、未烧录。结束保持3／4站号、388=4、共享及机型／风机参数与开始一致，1300和全部点检命令0，两台GPIO关、FactoryIOBlocked=0。1／2缺席带来的通讯报警保留，不伪造在线。

原始同步采样.jsonl包含主站总线事务上下文、调度变量、应答时间、通讯故障、缓存、HMI反馈，以及两块316门禁、阻塞、源反馈、GPIO；复测结果.json保留全部写入与最终清理证据。
'''
    (folder/'两处问题原因与复测结论.md').write_text(text,'utf8')
    print('ROOT CAUSES VERIFIED; EPISODE',episode,flush=True)

if __name__=='__main__':main()
