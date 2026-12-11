"""Summarize finalboard tests without treating reproducedissues asaccepted."""
import json
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from build_factory_io34_20261126 import OUT,DAY,inventory
from diagnose_manual_do_20261126 import BOARDS,read_params

def main():
    folder=DAY/'当前3和4号补测';audit=folder/'补测收尾核对.json';assert not audit.exists()
    ui=json.loads((folder/'监控实操及双速互锁_GPIO_attempt2.json').read_text('utf8'))
    run=json.loads((folder/'GPIO保持及真实断链.json').read_text('utf8'))
    assert ui['passed'] and run['passed']
    manifest=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'));assert inventory()==manifest['source_inventory']
    q=dict(at=d.now(),passed=False,firmware_changed=False,boards=[])
    c=d.client()
    try:
        q['registers']={str(a):c.read_holding_registers(1,a,n) for a,n in ((2622,30),(388,1),(398,1),(709,1),(1300,19),(2892,16),(1319,1),(1343,2),(1926,42),(1974,42),(594,4),(819,1))}
        for key in ('388','398','1319','1343','1926','1974'):assert q['registers'][key]==run['before'][key],key
        assert q['registers']['388']==[4] and not any(q['registers']['1300']+q['registers']['2892']) and q['registers']['709']==[0]
    finally:c.close()
    with ExitStack() as stack:
        for label,uid,target,_ in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=OUT/('PRODUCTION/PSC330_V10.79_PRODUCTION.hex' if label=='330' else 'PRODUCTION/PSC316_V12.58_PRODUCTION.hex');sy=d.symbols(image.with_suffix('.axf'));t=ss.target
            row=dict(board=label,verified_bytes=d.verify(t,image))
            if label!='330':
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                row.update(station=read_params(t,sy,197,1)[0],dip502_503=read_params(t,sy,502,2),gate=read_params(t,sy,1300,10),
                    GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],faults=read_params(t,sy,600,28),type_fan=read_params(t,sy,165,2),blocked=t.read8(sy['FactoryIOBlocked']))
                assert not any(row['GPIO']+row['gate']) and row['blocked']==0,row
            q['boards'].append(row)
    assert sorted(r['station'] for r in q['boards'][1:])==[3,4]
    q['passed']=True;audit.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    rows=[json.loads(s) for s in (folder/'GPIO保持及断链采样.jsonl').read_text('utf8').splitlines()]
    hold=[z for z in rows if z['label']=='continuous GPIO hold plusfeedbackcomparison' and z['boards'][0]['gate']==1]
    mismatches=[];comm=[]
    for z in hold:
        master=z['boards'][0]
        for b in z['boards'][1:]:
            u=b['station'];gpio=sum(v<<(8+i) for i,v in enumerate(b['GPIO']))
            if gpio and master['IO'][u-3]&0xff00==0:mismatches.append(dict(at=z['at'],unit=u,GPIO=b['GPIO'],sourceIO1470=b['IO1470'],masterIO=master['IO'][u-3],master_comm_flag=master['unit_comm'][u],lastframe_age_s=(b['tick']-b['frame_at'])/1000))
            if master['unit_comm'][u]:comm.append(dict(at=z['at'],unit=u,GPIO=b['GPIO']))
    analysis=dict(samples=len(hold),GPIOon_masterIOzero_samples=len(mismatches),communication_fault_samples=len(comm),mismatches=mismatches,comm_faults=comm,
        mechanism='LiveGPIO and3161470 stayon while330IOzero; currentfourconfigured/twoonlinestation3/4 scheduler givesseveral-second responsegaps. Existing3303s offlinecheck clearsUnitReadStatus.InStatus1. ARM reproduces clearcache andonlinebeforefreshIO. Notacompressorphysicalstop.')
    (folder/'长保持反馈归零分析.json').write_text(json.dumps(analysis,ensure_ascii=False,indent=2),'utf8')
    prior=json.loads((folder/'真实300秒退出_feedback_check.json').read_text('utf8'))
    issue=bool(run.get('confirmed_issues'))
    lease=run['lease_exit'];details='；'.join(f'{u}号 {(row["elapsed_after_lastframe_s"]):.3f}秒' for u,row in sorted(lease.items()))
    report=f'''# 当前3／4号机：今日改动补充板测

日期2026-11-26。当前330 V10.79、两块316 V12.58，全部Flash回读一致；本轮没有修改或烧录固件。当前两块板实际为3／4号，本轮没有修改拨码或197站号，330[388]保持4。

## 已执行及结果

| 项目 | 证据与结果 |
|---|---|
| 新版监控实际按钮 | 通过：真实Tk按钮→COM6→330→316，3／4各8路开、关、另一台隔离、实际GPIO和330反馈核对 |
| 双速电气互锁 | 通过：类型0 Y02／Y07，类型3 Y03／Y07；两台各随3遍“低→高→低→关”，没有同时高低输出。类型／风机仅作为SWD测试配置165／166设置，非DO／故障／计时强制；已恢复原[0,1] |
| 1300=0正常控制边界 | 通过：退出后4个新增DO代表地址的写1均拒绝，读回0，实际输出保持关。此项不等于完整正常整机启动时序验收 |
| 300秒自动退出 | 第一轮纯通讯复核：主站约{prior['elapsed_to_master_gate0_s']:.3f}秒清门禁／命令，全部输出反馈约{prior['checks'][-1]['elapsed_since_request_s']:.3f}秒归零。带探针复测主站{run['master300_elapsed_s']:.3f}秒退出，两台GPIO及门禁全部关闭在{run['allGPIOoff_elapsed_s']:.3f}秒首次确认；实际输出在许可期间保持 |
| 真实通讯中断 | 通过：暂停330CPU使UART实际无持续发送，316继续运行；按各自最后一帧计，{details}关闭GPIO。仅冻结330调试看门狗，结束恢复原调试寄存器、继续运行，无板复位；不是物理拔线 |
| 断链恢复禁止自行重开 | 通过：恢复330发送后，旧1300=1持续20秒，两台GPIO保持关；完整下发0，再1可重新点检 |
| 收尾 | 通过：330[388]=4，实际3／4号保留，1300及全部点检命令0、两块316 GPIO全关、门禁／阻塞清除，机型／风机及共享开关恢复测试前值 |

监控／互锁阶段{len(ui['checks'])}个检查通过。数据来自实际GPIO、316软件状态和330镜像；不替代继电器触点、电压验收。现场仍只有两块316，未宣称四块板同时在线通过。

## 确认的问题，不能算全部通过

1. **点检期间330输出反馈瞬时归零。** 带探针长保持捕获{len(mismatches)}个“GPIO保持开、316[1470]为开、330反馈为0”的样本，另捕获3／4通讯故障标志{len(comm)}个样本。当前四台配置、仅3／4在线时，轮询间隔与原3秒通讯判离线条件冲突；ErrorCheck清IO缓存，后续心跳先恢复在线，IO回读后才恢复显示。已有ARM代码复现支持并保留原始采样；这些样本不是实际DO停机，显示／通讯判定仍需修复复测。
2. **快速退出再进入会取消后续退出帧。** ARM已复现，板测复现状态：{'已在断链阻塞后的快速0→1专项复现，后续3／4保持阻塞；完整0后再1可恢复' if issue else '本轮未成功建立完整板测判据，ARM复现保留，不宣称板测通过'}。330当前重入分支会重置尚未完成的四台退出队列，316未收到0就不能解除断链阻塞。需完成退出序列后再授权，属于点检转发需要修复的边界。

另保留一次逐台配置网关状态3／错误10（任务超时）：测试时未等到写入回读完成，本轮没有把它算配置写入通过。互锁试验改用明确标记的SWD配置准备，点检输出仍全部经普通330Modbus链路。该网关超时需要结合仅3／4在线时的轮询进一步处理，不能用SWD配置成功掩盖。

本轮已保存首轮300秒遇单次反馈零而中止、纯通讯复核、界面4号启动未响应、采集器接口错误、基线在线抖动、后续GPIO复核等全部文件。后续通过不覆盖原失败。

## 尚未完成的验收

- 当前1／2未接、388=4存在对应通讯报警；保持用户当前3／4站号配置，本轮未建立无通讯故障的完整正常开机、EEV预开及正式启停时序条件，不能将1300=0拒写点检DO代替这些流程验收。
- 现场MCGS工程尚未按新表下载，从MCGS实体屏按钮的操作未验收；本轮完成的是配套Python监控的真实按钮及标准Modbus链路。
- 四块316同时在线、实体触点／端子电压仍受现场条件限制。

## 文件

- 监控实操及双速互锁_GPIO_attempt2.json、监控互锁采样_GPIO_attempt2.jsonl：实际按钮、GPIO、互锁及恢复。
- GPIO保持及真实断链.json、GPIO保持及断链采样.jsonl：真实300秒、暂停主站发送、恢复及重新授权。
- 长保持反馈归零分析.json、反馈归零代码复核_ARM.json：反馈差异和代码机制。
- 快速重入丢失退出帧_ARM.json：快速重入复现。
- 补测收尾核对.json：最终镜像、站号、参数、GPIO、报警状态。
'''
    (folder/'补测结果与问题.md').write_text(report,'utf8')
    print('SUPPLEMENT REPORT SAVED; finalGPIO/config PASS; issuesremain',flush=True)

if __name__=='__main__':main()
