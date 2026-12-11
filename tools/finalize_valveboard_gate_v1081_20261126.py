"""Bind final read-only board audit to source/HEX and focused acceptance evidence."""
import json
from contextlib import ExitStack
from build_valveboard_gate_v1081_20261126 import R,OUT,OLD,DAY,inventory
import deploy_production_v1064_v1246_20261118 as d
from diagnose_manual_do_20261126 import BOARDS,read_params

def main():
    load=lambda n:json.loads((DAY/n).read_text('utf8'))
    arm=load('ARM_regression.json');chain=load('ARM_start_and_guards.json');deploy=load('deployment.json');board=load('板测/结果.json');old=load('old_start_failure.json')
    assert all(q['passed'] for q in (arm,chain,deploy,board)) and old['reproduced']
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'));assert m['source_inventory']==inventory()
    assert all(d.sha(OUT/'PRODUCTION'/n)==h for n,h in m['artifacts'].items())
    q=dict(passed=False,at=d.now(),boards=[])
    with ExitStack() as stack:
        for name,uid,target,_ in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            t=ss.target;image=OUT/('PRODUCTION/PSC330_V10.81_PRODUCTION.hex' if name=='330' else 'PRODUCTION/PSC316_V12.58_PRODUCTION.hex');sy=d.symbols(image.with_suffix('.axf'))
            row=dict(board=name,verified_bytes=d.verify(t,image),sha256=d.sha(image),gate=read_params(t,sy,1300,1)[0],profile=read_params(t,sy,1299,1)[0]);assert row['gate']==row['profile']==0
            if name=='330':
                row.update(count=read_params(t,sy,388,1)[0],reheat=read_params(t,sy,304,1)[0],request=read_params(t,sy,398,1)[0],status=read_params(t,sy,700,11),faults=read_params(t,sy,594,18),commands=read_params(t,sy,1300,19)+read_params(t,sy,2892,16),output=list(t.read_memory_block8(sy['output'],16)))
                assert row['count']==4 and row['reheat']==row['request']==row['status'][9]==row['status'][10]==row['faults'][16]==0 and not any(row['commands'])
            else:
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                row.update(station=read_params(t,sy,197,1)[0],GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)])
                assert row['station'] in (3,4) and not any(row['GPIO'][:6]+row['GPIO'][7:])
            q['boards'].append(row)
    q['passed']=True;(DAY/'final_readonly_audit.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    m['hardware_tested']=True;m['reports']=['ARM_regression.json','ARM_start_and_guards.json','板测/结果.json','final_readonly_audit.json'];(OUT/'PRODUCTION/manifest.json').write_text(json.dumps(m,indent=2),'utf8')
    run=board['normal_run']['boards'][0];stop=board['normal_stop']['boards'][0]
    text=f'''# 21号扩展板启用条件修复与验收

330 V10.81 PRODUCTION，316 V12.58 PRODUCTION。本轮只烧录330，当前两块316实际拨码站号3／4，330[388]=4；没有21号板，动力负载此前已确认断开。

## 原因

旧代码用“外机数量≥3”或“冷凝再热开启”决定是否要求21号阀控扩展板。当前330的MT1～MT8已由本板GPIO驱动，室内EEV控制遍历8路，相关传感器由当前本板采集流程提供。因而仅增加外机台数不应强制新增21号硬件。

旧版实际复现：330[304]=0、388=4、1300=0时，610=1；经正常HMI写398=1，开机指令被故障流程清回0，700=2（故障停机）。原始记录见old_start_failure.json。

## 修改范围

- modulecontrol.c去掉扩展板启用和610判定里的外机数量条件。304=0时跳过21号事务并清除它的不适用通讯故障、超时累计；本板EEV1～8继续原有驱动。
- 304=1（冷凝再热启用）时，保留21号请求、连续无应答报警610、恢复匹配应答清除，以及610进入原有全机保护链。没有直接屏蔽610或修改保护函数。
- User.h仅更新330版本号至10.81。未新增寄存器；316、PID、EEV预开、最低启停、正常风机／压机／四通阀时序、点检门禁未修改。

## 验证证据

- Keil 0错误0警告，烧录前备份330 Flash/SRAM，烧录后及最终三板Flash逐字节回读一致，原有设定保留。
- 当前ARM轮询与阀驱动回归{len(arm['checks'])}项通过：外机1／2／3／4台且304=0均不请求21、不产生610；304=1时旧新RTU帧逐帧一致；模拟21应答、丢失、恢复、再次丢失及禁用均符合保护；MT5～MT8实际步进与原版一致；点检快速重入回归通过。
- 当前ARM故障→开关机→启动链及六个HMI端口写入保护{len(chain['checks'])}项通过：610有效时仍禁止启动；解除后接受本地开机并进入正常启动步骤；1300=0不能执行工厂DO。
- 板测保持停机，临时将388设为2后启用304=1（未接21）：610置1，全机故障位置1；写398开机仍被拒绝，保护保持。
- 板测恢复304=0及388=4：610和全机故障位清0；按原配置、正式秒数写398=1，开机请求保留，运行步骤从0进入1再到2，排风及风阀按原配置动作；送风机DA7及Y03受现有配置互锁未投入，回风机配置为无，详见下述限制。到达运行时700={run['status'][0]}、709={run['status'][9]}、710={run['status'][10]}，610={run['faults'][16]}，398={run['request']}。
- 连续运行观察35秒，{board['normal_sustain']['samples']}次采样，未再因21号未接而拒绝开机／退出运行，未观察到21号在途事务。全程记录330输出及两台316GPIO与运行请求。
- 正常写398=0后等待原停机流程结束：709={stop['status'][9]}、398={stop['request']}，原模式、304、外机数量4、环温等待300秒及两台316全部165～197设置恢复／保留，1300=0。

## 边界

这轮证明“未配置21号板导致正常开机受阻”已修复，并验证启用功能后的通讯保护。真实21号板未接入，其应答／恢复为当前ARM模拟RTU验证；真实台架验证的是无板报警和停机保护。原W5070Disp会在外机数量≥3时强制304=0，这条限制未修改；因此启用后的真实保护测试使用原本支持的2台配置（站号仍3／4，各输出停机），测试完成恢复4台。ARM中4台且304=1仅用于验证通讯分支不被此修改改变，不宣称完整扫描允许该组合。

正常开机达到运行步骤2及风机输出不等于整机能力验收；压机实际是否加载另受当前室温需求、冷热源配置、外机故障及启动条件约束。本轮不修改这些条件来强开压机，也不宣称完成满载制冷／制热、全部风机启动或实体电压验收。当前128=3为电热分级制热，当前启动未要求外机压机加载。原始输出时序见板测/原始同步采样.jsonl。

当前另有原配置限制：329=3（送风机0～10V自动）与336=2（送风阀0～10V）同时占用DA7。原互锁会关闭送风机AO及Y03；当前940=36，其中0x04为该冲突，0x20为排风阀AO跟随条件冲突。V10.80／V10.81实际ARM分别验证同一配置均关闭DA7和Y03，未因本次修复改变。供风机没有启动不能作为本次整机全部通过；须按实际接线选择DA7用途，不能靠屏蔽互锁解决。详细证据见现有送风DA7配置冲突核对.json，本轮未修改这些配置。

1／2号外机缺席仍可能由594／595报警并使Y05吸合，这是保留的通讯报警，不是610。未修改站号来清除此报警。

监控FFP-2026.11.26c仍兼容本次地址及版本，无需改地址或重新打包。未提交／推送Git。

首次板测在4台配置写304=1，受原W5070Disp限制被清0，测试条件未成立；已保留板测_首次条件未成立和原始采样，并在停机状态结束该夹具，改用2台配置重新测试，未为此扩大固件改动。

初次离线测试脚本将EEVCtrlNum宏当作符号查找，脚本中止；已修正测试夹具，并保留ARM_fixture_macro_lookup_failure.json。此项不是固件运行失败，最终回归已重新通过。

交付：`.codex-tmp/valveboard_gate_v1081_20261126/PRODUCTION/`，源码差异`source_changes.diff`，原始板测`板测/原始同步采样.jsonl`。
'''
    (DAY/'修复及测试结论.md').write_text(text,'utf8');print('V10.81 FINAL AUDIT AND REPORT PASS',flush=True)

if __name__=='__main__':main()
