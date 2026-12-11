"""Final read-only image/settings audit and evidence-backed delivery report."""
import json
import time
from contextlib import ExitStack
from pathlib import Path
import deploy_production_v1064_v1246_20261118 as d
from build_factory_fix_v1080_20261126 import R,OUT,DAY,inventory
from diagnose_manual_do_20261126 import BOARDS,read_params

def main():
    load=lambda n:json.loads((DAY/n).read_text('utf8'))
    arm=load('ARM_regression.json');guards=load('normal_HMI_guards_ARM.json');ui=load('monitor_UI_tests.json');deploy=load('deployment_revision2.json');board=load('板测_2/结果.json');online=load('缺席后恢复在线/结果.json');package=load('monitor_package.json')
    assert all(x['passed'] for x in (arm,guards,ui,deploy,board,online,package))
    manifest=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'));assert manifest['source_inventory']==inventory()
    assert all(d.sha(OUT/'PRODUCTION'/n)==h for n,h in manifest['artifacts'].items())
    final=dict(at=d.now(),passed=False,boards=[])
    with ExitStack() as stack:
        for name,uid,target,_ in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=OUT/('PRODUCTION/PSC330_V10.80_PRODUCTION.hex' if name=='330' else 'PRODUCTION/PSC316_V12.58_PRODUCTION.hex');sy=d.symbols(image.with_suffix('.axf'));t=ss.target
            row=dict(board=name,verified_bytes=d.verify(t,image),image_sha256=d.sha(image),gate=read_params(t,sy,1300,1)[0],profile=read_params(t,sy,1299,1)[0]);assert row['gate']==0 and row['profile']==0
            if name=='330':
                row.update(count=read_params(t,sy,388,1)[0],request=read_params(t,sy,398,1)[0],state=read_params(t,sy,709,1)[0],commands=read_params(t,sy,1300,19)+read_params(t,sy,2892,16),comm_faults=read_params(t,sy,594,4),alarmY05=t.read8(sy['output']+5))
                assert row['count']==4 and row['request']==row['state']==0 and not any(row['commands'])
            else:
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                row.update(station=read_params(t,sy,197,1)[0],blocked=t.read8(sy['FactoryIOBlocked']),GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)])
                assert row['blocked']==0 and not any(row['GPIO']) and row['station'] in (3,4)
            final['boards'].append(row)
    final['passed']=True;(DAY/'final_readonly_audit.json').write_text(json.dumps(final,ensure_ascii=False,indent=2),'utf8')
    manifest['hardware_tested']=True;manifest['validated_revision']=2;manifest['test_reports']=['ARM_regression.json','normal_HMI_guards_ARM.json','板测_2/结果.json','缺席后恢复在线/结果.json','final_readonly_audit.json'];(OUT/'PRODUCTION/manifest.json').write_text(json.dumps(manifest,indent=2),'utf8')
    before=json.loads((OUT/'source_before.json').read_text('utf8'));changed=[n for n,h in inventory().items() if h!=before.get(n)]
    hold=board['continuous_hold'];leases={u:r['elapsed_after_lastframe_s'] for u,r in board['linklease'].items()}
    report=f'''# 点检通讯及快速重入修复与验收

配套：330 V10.80 PRODUCTION（最终修订2）、316 V12.58 PRODUCTION、监控 FFP-2026.11.26c。

## 根因与修改

1. 原点检轮询连续等待缺席1／2号应答，使在线3／4号的有效应答间隔超过330的3秒通讯判据。通讯故障分支清空IO缓存，随后的写应答又先恢复“在线”，于是HMI可能短时显示“在线但DO全关”；探针确认当时316实际GPIO始终导通。修复仅在点检期间优先刷新在线台号，缺席台号间隔重试，并保留真实离线故障判定。
2. 原1300快速0→1会清掉尚未完成的逐台退出计数，3／4号收不到0，316阻塞状态无法解除。现各HMI端口收到0边沿时即锁存逐台退出，1边沿不能取消；每台须先写0应答成功，并读回1300=0，才允许新的1和DO命令。旧代应答、错误站号、错误CRC及非零读回均不能确认退出。
3. 缺席台号的退出请求会保留；1300=0时，在线台号完成退出后立即归还正常轮询。缺席台号恢复应答后补做退出确认；主门禁为0就继续正常控制，为1则确认退出后加入新的点检。
4. 新增只读反馈有效字：330[2908／2909／2910／2911]分别对应外机1／2／3／4，1表示已取得新鲜IO回读，0为未刷新／无效。新字不保存EEPROM。原DO命令、IO反馈字、EEV地址保持原值。监控与MCGS说明要求同时满足在线=1和反馈有效=1才显示开／关；本轮HMI读块失败也会将界面反馈判为无效。

## 最终版本验证

- Keil编译0错误0警告；Flash逐字节读回校验。只烧录330，316两块固件保持V12.58。
- 实际ARM运输／轮询回归{len(arm['checks'])}项；正常HMI门禁{len(guards['checks'])}项；监控按钮、反馈与失败块处理{len(ui['checks'])}项，全部通过。
- 当前两块真实316拨码站号3／4，330[388]=4；快速0→1重复5遍，加断链阻塞后的快速重入，均恢复实际GPIO及有效反馈。
- 外机3／4全部16路DO逐点开、关，核对GPIO及330真实回读，全部通过。
- 最终版本真实300秒保持：{hold['samples']}次同步采样，实际GPIO掉输出0次、3／4通讯误报0次、反馈误归零0次、反馈失效0次。330门禁退出实测{board['master300_elapsed_s']:.3f}秒（1秒计时边界与采样误差）。观测应答最大间隔{hold['max_observed_response_gap_ms']}毫秒，低于3秒判据。
- 暂停330 CPU造成真实UART静默（非拔线），316保持运行，末帧后退出分别{leases}秒。恢复通讯且仍维持1时不自动重启；显式快速0→1后正常重新点检。
- 临时暂停站号3的CPU（各输出已关闭），制造3号缺席；4号实际GPIO继续按命令保持，3号真实通讯故障置位。3号恢复通讯后，在主1300=0和=1两种情况下均完成补发0／回读0，分别保持正常停机及加入新的点检，全部通过。暂停期间仅临时冻结对应调试看门狗，结束后恢复；未改拨码、站号、故障、输出或计时RAM。
- 结束时1300=0、330运行请求及状态0、所有点检命令0、两台316的Y00～Y07全部关闭、阻塞状态0；站号3／4、外机数量4和原设置保持。330的594／595仍反映缺席1／2号通讯故障，Y05会据此报警；这不属于3／4号点检误报。

## 范围及保留说明

1300=0保持原有正常启停、过程保护、环温许可、EEV预开及控制时序。正常轮询以原版本逐帧对比通过；没有在缺席1／2号的台面上宣称完成整机正常加载回归。316的300秒点检上限、10秒断链退出及双速互锁均未修改。

实际只有两块316：3／4号板测；四台同时在线及不同缺席组合为实际ARM代码模拟RTU应答验证。GPIO是MCU管脚回读，本轮没有测触点电压或动力负载。现场MCGS MCP工程未改写／下载，仅交付地址表与绑定说明。

初版ARM已暴露“跳过缺席轮询时漏掉通讯故障判定”，在交付前修正，并对最终版本重新编译、烧录、回归和板测。此前失败、首轮300秒及旧包全部保留。二次烧录首次因备份文件重名主动中止，未开始编程，改用独立备份名后完成；记录未覆盖。

## 修改文件

'''+''.join('- '+n+'\n' for n in changed)+'''
另更新监控app.py、MCGS地址表／说明及构建、测试、报告脚本。未提交或推送Git。

## 交付

- 固件与清单：`.codex-tmp/factory_fix_v1080_20261126/PRODUCTION/`
- 监控包：`监控工具_FFP-2026.11.26c.zip`
- 原始采样：`板测_2/同步原始采样.jsonl`、`缺席后恢复在线/原始同步采样.jsonl`
- 原故障复现：`测试证据/外机34点检_V1079_20261126/两处问题再次复测/`
'''
    (DAY/'修复及测试结论.md').write_text(report,'utf8')
    print('FINAL AUDIT AND REPORT PASS',flush=True)

if __name__=='__main__':main()
