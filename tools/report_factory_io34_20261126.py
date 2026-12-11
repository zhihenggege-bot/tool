"""Final read-only audit and evidence-based delivery report."""
import json
import time
import difflib
from contextlib import ExitStack
from datetime import datetime
import deploy_production_v1064_v1246_20261118 as d
from build_factory_io34_20261126 import R,OUT,DAY,inventory
from diagnose_manual_do_20261126 import BOARDS,read_params

def main():
    dest=DAY/'final_audit.json';assert not dest.exists()
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'));assert m['source_inventory']==inventory()
    q=dict(passed=False,at=d.now(),boards=[])
    dep=json.loads((DAY/'deployment_readback3.json').read_text('utf8'))
    c=d.client()
    try:
        deadline=time.monotonic()+45
        while True:
            q['snapshot']=d.snap(c);q['commands']=c.read_holding_registers(1,1300,19)+c.read_holding_registers(1,2892,16)
            after=d.config(c);changes={a:[v,after[a]] for a,v in dep['config_before'].items() if v!=after[a]}
            runtime=lambda a:any(base+42<=a<base+48 for base in (1830,1878,1926,1974))
            q['configuration_changes']=changes;q['unexpected_configuration_changes']={a:v for a,v in changes.items() if int(a) not in (1,107,115,118,119,167,373,259) and not runtime(int(a))}
            if not q['unexpected_configuration_changes']:break
            assert time.monotonic()<deadline,q['unexpected_configuration_changes'];time.sleep(.5)
        assert not any(q['commands']) and q['snapshot']['700'][9]==0 and q['snapshot']['398']==[0]
        assert q['snapshot']['2622']==[330,10,79,2026,11,26]+[316,12,58,2026,11,26]*2
        q['alarm819']=c.read_holding_registers(1,819,1)[0]
        assert q['alarm819']==0,q['snapshot']
    finally:c.close()
    with ExitStack() as stack:
        for name,uid,target,_ in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=OUT/('PRODUCTION/PSC330_V10.79_PRODUCTION.hex' if name=='330' else 'PRODUCTION/PSC316_V12.58_PRODUCTION.hex');sy=d.symbols(image.with_suffix('.axf'));t=ss.target
            row=dict(board=name,verified_bytes=d.verify(t,image),image_sha256=d.sha(image))
            if name!='330':
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                row.update(GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],gate=read_params(t,sy,1300,10),station=read_params(t,sy,197,1)[0],station_pack=read_params(t,sy,90,3),faults=read_params(t,sy,600,28))
                assert not any(row['GPIO']+row['gate']+row['faults']),row
                assert row['station']==(1 if name.endswith('1') else 2)
                assert row['station_pack'][1]&255==row['station'],row
            q['boards'].append(row)
    q['passed']=True;dest.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    arm=json.loads((DAY/'ARM_regression.json').read_text('utf8'));ui=json.loads((DAY/'monitor_UI_tests.json').read_text('utf8'));board=json.loads((DAY/'board_DO_sweep_readback3.json').read_text('utf8'));pack=json.loads((DAY/'monitor_package.json').read_text('utf8'))
    assert all(x['passed'] for x in (arm,ui,board,pack,dep))
    rows=[json.loads(s) for s in (DAY/'board_DO_samples_readback3.jsonl').read_text('utf8').splitlines()]
    max_age=max((b['tick']-b['frame_at'])/1000 for r in rows for b in r['boards'][1:] if b['gate']==1 and b['active'])
    changes=[]
    for p in (OUT/'source_backup').rglob('*'):
        if p.is_file():
            name=p.relative_to(OUT/'source_backup');before=p.read_bytes();after=(R/name).read_bytes()
            changes.extend(difflib.unified_diff(before.decode('gb18030',errors='replace').splitlines(True),after.decode('gb18030',errors='replace').splitlines(True),fromfile=str(name)+' before',tofile=str(name)+' final'))
    (DAY/'final_source_changes.diff').write_text(''.join(changes).replace('\r\n','\n'),'utf8')
    times=[]
    for unit,base in ((3,2892),(4,2900)):
        for bit in range(8):
            start=next(w for w in board['writes'] if w['address']==base+bit and w['value']==1)
            output=next(t for t in board['checks'] if t['name']==f'unit{unit} Y{bit:02} ON isolated')
            mirror=next(t for t in board['checks'] if t['name']==f'unit{unit} Y{bit:02} mirrored at330')
            diff=lambda at: (datetime.fromisoformat(at)-datetime.fromisoformat(start['at'])).total_seconds()
            times.append(f'| {unit} | Y{bit:02} | {base+bit} | {start["at"][11:23]} | {output["observed"]["at"][11:23]} | {mirror["observed"]["at"][11:23]} | {diff(output["observed"]["at"]):.3f} | {diff(mirror["observed"]["at"]):.3f} |')
    text=f'''# 外机3／4工厂点检：变更与测试结果

日期2026-11-26。330 V10.79正式档已烧录、完整140792字节镜像回读一致；两块316保留V12.58，未改源码、未重新烧录。监控版本FFP-2026.11.26b。

## 修改范围

- 新增330[2892～2899]外机3、[2900～2907]外机4的Y00～Y07点检命令。原有地址无迁移，ParameterSize扩至2908，ParameterSaveSize仍500；命令只在RAM，不保存。
- HMI六个通讯口FC06／FC16均校验：完全停机、1300=1、数值0／1；非法块整包拒绝，退出／自动300秒到期清空全部32路外机命令。
- 330按台号转发至各316[1300～1309]，仅点检期间采用“该台命令→1470实际IO回读→原调度一轮”的轮流服务。点检关闭后优先向四个台号发门禁0，正常调度继续执行。316的10秒断链保护和300秒上限不变。
- 单字1470回读更新原有DO镜像1600／1670／1740／1810；高8位为Y00～Y07。命令回显与316输出反馈分开显示，离线反馈无效。
- 监控增加3／4全部按钮、轮询、0／1边界、实际反馈及整页滚动；MCGS提供地址表和绑定说明，未改写／下载现场MCP。
- 外机3的EEV原有228／229、230／231；外机4的232／233、234／235保持。本轮未新增EEV动作，也未放开EEV原有保护。

1300=0是正常运行，故障保护、环温许可、EEV预开等待、压机最低启停、错峰等原有控制保持；1300=1仅限动力负载全部断开的工厂电柜继电器／指示灯点检。AO不随DO点检产生运行电压，双速高低速电气互锁仍保留。

## 验证及限制

| 证据 | 结果 |
|---|---|
| 正式Keil编译 | 0错误、0警告；代码与RAM均在原目标容量内 |
| 实际ARM执行 | {len(arm['checks'])}项通过；六口写入校验、四台逐点隔离、非法整包拒绝、300秒清零、实际IO回读发布。1300=0时，2台／4台配置各260次完整总线帧与V10.78逐帧一致，相关正常输出回归一致 |
| Tk实际按钮／反馈 | {len(ui['checks'])}项通过，未连接串口；每路按钮正确写址、实际反馈解码、离线失效、16字轮询和定义 |
| 板测 | {len(board['checks'])}项通过，包含16路DO逐点开／反馈／关、另一台不动作、双台独立阀、关门禁清零和恢复 |
| 点检刷新 | 本轮有效会话采样到的最大帧龄{max_age:.3f}秒，小于原有10秒断链阈值；未再断链退出 |
| 打包 | EXE离线启动通过，不自动打开串口；ZIP逐文件哈希和CRC通过 |
| 最终恢复 | 330外机数量2；两块316站号1／2及低地址保存镜像一致；1300及新增／原有DO命令全0，外机GPIO全0，故障600～627全0，330 Y05软件输出0；无意外配置差异 |

**现场只有两块316，没有第三、第四台实体外机。** 本轮将现有板通讯站号临时配置为3／4后测试，完成已恢复1／2。330网关本来禁止跨台号修改站号，测试准备仅用SWD修改站号参数197；实际点检指令全部通过普通Modbus写330，再由330总线发往316，未用SWD强制DO、故障或计时。GPIO为芯片输出证据，不能代替实体触点／电压验收；四块316同时接入仍未实测。正式秒数控制未在本任务重跑。

## 保留的失败与处理

- deployment.json：第一版镜像已烧录验证，复位初期一次串口无应答使自动审计中断；后续独立审计已确认启动。该版已归档initial_build，非最终交付镜像。
- board_DO_sweep.json：采集程序使用探针不支持的64位读，基线阶段中断，未改站号或下发DO；后续改为8字节读。
- board_DO_sweep_attempt2.json：四台配置、两个在线站为3／4时，旧整轮广播刷新超过10秒，316按断链退出。保留记录，增加仅点检的轮流刷新。
- board_DO_sweep_refresh2.json：DO已动作且会话稳定，但整轮状态反馈在25秒判据内未更新；增加点检实际IO单字回读。
- 最终board_DO_sweep_readback3.json通过；中间每版AXF／HEX、源码差异和失败证据均保留，未用后续结果覆盖失败文件。

## DO开命令与观测时间

下表为本机时钟首次稳定观察和反馈确认时刻，采样及串口往返有延迟，不当作物理继电器吸合精度。

| 临时站号 | DO | 330地址 | 写开命令 | GPIO稳定确认 | 330反馈确认 | 命令至GPIO确认(s) | 命令至反馈确认(s) |
|---|---|---|---|---|---|---|---|
'''+ '\n'.join(times)+'\n'
    (DAY/'变更及板测结果.md').write_text(text,'utf8')
    m.update(hardware_tested=True,hardware_scope='two existing316 temporarily addressed3/4; notfour physicalboards',final_audit=str(dest.relative_to(R)))
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(m,indent=2),'utf8')
    print('FINAL AUDIT PASS; REPORT SAVED; max observed frame age',max_age,flush=True)

if __name__=='__main__':main()
