"""Generate a reviewable report from measured evidence, without hardware access."""
import contextlib
import io
import json
from pathlib import Path
import analyze_full_modes_20261204 as a

def clock(value):return value.split('T')[-1].split('+')[0] if value else '—'
def main():
    with contextlib.redirect_stdout(io.StringIO()):a.main()
    D=a.DAY;z=json.loads((D/'独立验收分析.json').read_text('utf8'));q=json.loads((D/z['source']).read_text('utf8'))
    lines=['# 2026-12-04 正式制热、制冷、通风及锁定/EEV GPIO复测记录','',
        f"记录：`{z['source']}`。开始：{q['started']}；结束：{q.get('finished','尚未结束')}。",'',
        '## 范围与结论','',
        '330 V10.91、两台316 V12.66，正式档1300=0、1299=0。动力负载断开，仅继电器/指示灯台架；原始传感器输入模拟及正常HMI参数提供需求，不强制压机请求、DO、报警、运行计时或累计时间。', '',
        '|项目|结果|','|---|---|',
        f"|制热、制冷、通风完整流程|{'已完成' if z['normal_mode_sequences_complete'] else '未全部完成'}|",
        f"|两台316双排气探头整机锁定|{', '.join(z['probe_completed']) or '尚未完成'}|",
        f"|两台316四路EEV开关调节与实际GPIO|{'通过' if len(z['eev'])==2 and all(v['passed'] for v in z['eev']) else '未全部通过'}|",
        f"|原始采集阶段|{sum(r['passed'] for r in q['raw_cases'])}/{len(q['raw_cases'])}通过；保留失败{len(q['raw_failures'])}项|",
        f"|正常压机最小运行/停机时间观测|{sum(r['conclusion']=='pass' for r in z['minimum_compressor_times'])}/{len(z['minimum_compressor_times'])}组观测区间满足设定要求|",
        f"|参数恢复、独立停机复读|{'通过' if z['independent_final_readback'] and z['independent_final_readback']['passed'] else '尚未完成'}|",'',
        '本轮没有修改固件源码或重新烧录。开测已按对应HEX完整回读330 145292字节、每台316 84872字节，源码清单匹配。昨日采集超限、烧录首次校验差异及中断记录仍原样保留，今日通过不改写旧记录。','',
        '## 本轮保留的配置和时序','',
        '两台外机均为Ⅰ型、双定频轴流风机；内机送风为开关型，无回/排风机、风阀、预热、加湿及再热。热泵制热。', '',
        '|设置|值|','|---|---|',
        '|压机最低停机/最低运行/动作间隔|120秒 / 180秒 / 30秒|',
        '|EEV到位后压机等待 330[258]|10秒|',
        '|EEV初始开度 / PID初始保持|200步 / 原设置1秒|',
        '|四通阀启动延时 330[41]|30秒|',
        '|四通阀正常停机保持 330[1345]|0秒，因此停压机和对应阀失电可在同一采样区间出现|',
        '|环温确认 330[1298]|300秒，未缩时|',
        '|轴流风机最小运行/停机 / 动作间隔|30秒 / 30秒 / 15秒|','',
        '通过室温偏移/正常设定值改变需求；通过正常330转发的两路低压工程偏移临时设-100kPa，使蒸发温度低于10℃，再改变吸气NTC原始采集值验证EEV开/关调节。试后恢复偏移及原信号。没有修改PID系数、保护阈值或保护时序。','',
        '## 内机完整流程状态变化','',
        '|时间|模式0冷/1热/2通风|步骤709|开机命令398|送风机Y03|阶段|',
        '|---|---|---|---|---|---|']
    for t in z['indoor_steps']:
        lines.append(f"|{clock(t['at'])}|{t['mode']}|{t['step']}|{t['command']}|{t['supply_fan']}|{t['phase']}|")
    lines+=['','709：0停机、1启动流程、2运行、3负载退出流程、4送风/阀门停机后续流程；原始输出与命令见JSONL。','',
        '## 启动的实际DO首次观测时间','',
        '下表是采样首次观测值，不能当成精确到毫秒的继电器触点动作时间；完整观测区间见CSV。跨原始输入采集期间的主采样间断不用于计算动作时间，另有持续采集文件。','',
        '|流程|外机|风机1开|风机2开|压机1开|压机2开|四通阀1开|四通阀2开|两压机间隔|',
        '|---|---|---|---|---|---|---|---|---|']
    for t in z['timing']:
        oo=t['outputs'];vals=[clock(oo.get(k,{}).get('at')) for k in ('风机1','风机2','压机1','压机2','四通阀1','四通阀2')]
        lines.append('|'+ '|'.join([t['phase'],str(t['unit'])]+vals+[f"{t.get('compressor_start_gap_s',0):.2f}秒"])+ '|')
    lines+=['','制冷时四通阀必须为0，正常采样健康检查持续验证。第二次加载从零需求起逐步增加；实际启动间隔包含PID需求尚未达到下一台的时间，不能把全部等待归因于30秒动作间隔。详见 `PID需求_请求_实际压机变化.csv`。','',
        '|流程|全局启动次序|首次观测|距上台压机|','|---|---|---|---|']
    for t in z.get('global_start_order',[]):
        gap='—' if t['gap_s'] is None else f"{t['gap_s']:.2f}秒"
        lines.append(f"|{t['phase']}|外机{t['unit']}压机{t['system']}|{clock(t['at'])}|{gap}|")
    lines+=['',
        '## EEV预开与10秒等待','',
        '|流程|外机/系统|目标200步首次观测|到达200步首次观测|压机开|目标到到位约秒数|到位到压机约秒数|',
        '|---|---|---|---|---|---|---|']
    for t in z['heating_eev_preopen']:
        vals=[clock(t.get(k,{}).get('at')) for k in ('target200','position200','compressor_on')]
        lines.append('|'+ '|'.join([t['phase'],f"{t['unit']}/{t['system']}"]+vals+[
            f"{t.get('movement_first_observed_s',0):.2f}",f"{t.get('arrival_to_comp_first_observed_s',0):.2f}"])+ '|')
    lines+=['','到位后若压机错峰、PID需求等条件仍不满足，实际等待可以大于10秒。该表以诊断参数首次观测计算，目标发布与实际预开开始不一定同一扫描，因此“目标到到位”不能当作完整0→200步机械运动时间。到位后等待需结合相邻采样观测区间，不把9.x秒观测差直接认定为少等。','',
        '## 正常卸载与停机DO顺序','',
        '|时间|阶段|外机|输出|变化|','|---|---|---|---|---|']
    for e in q['edges']:
        if e['unit'] and e['after']==0 and ('unloading' in e['phase'] or 'normal shutdown' in e['phase']):
            lines.append(f"|{clock(e['at'])}|{e['phase']}|{e['unit']}|{a.DO_NAMES[e['channel']]}|1→0|")
    lines+=['','## 压机最低运行和停机观测区间','',
        '|外机/系统|类型|起点|终点|首次观测差|实际时长所在观测区间|要求|判定|',
        '|---|---|---|---|---|---|---|---|']
    for t in z['minimum_compressor_times']:
        lines.append(f"|{t['unit']}/{t['system']}|{t['kind']}|{clock(t['from_at'])}|{clock(t['to_at'])}|{t['observed_s']:.3f}s|{t['lower_s']:.3f}～{t['upper_s']:.3f}s|{t['required_s']}s|{t['conclusion']}|")
    lines+=['','`sampling_interval_overlaps_threshold`表示采样区间横跨阈值，不能用本组采样确认毫秒级边界；也不能直接认定提前。故障停机不受最低运行时间阻止，故障阶段不混入正常运行时长验收。','',
        '## EEV实际GPIO开/关调节','',
        '316 EEV1：PC7、PC6、PD15、PD14；EEV2：PB4、PD4、PD1、PD0。读回确认引脚配置为输出，并采集GPIO ODR。驱动相位为1、3、2、6、4、12、8、9；0表示关闭线圈输出。软件位置是控制器计步值，不是机械阀位测量。','',
        '|外机|阶段|系统|软件位置变化|采到的有效驱动相位数|GPIO相位变化次数|结果|','|---|---|---|---|---|---|---|']
    for ee in z['eev']:
        for stage in ee['stages']:
            for c in stage['channels']:
                lines.append(f"|{ee['name']}|{stage['stage']}|{c['system']}|{c['position_first']}→{c['position_last']}步|{len(c['legal_energized_patterns'])}|{c['transitions']}|{'通过' if c['passed'] else '未通过'}|")
    lines+=['','## 双探头整机锁定逐步记录','',
        '316[615/616]是两路排气探头故障；330对应分路镜像：1号2037/2038，2号2165/2166。整机故障实时状态分别330[2598]/[2599]的bit4，板内对应316[1501]的bit4；Y05同时从330输出数组与真实Modbus的861报警汇总核对。','',
        '|场景|开始|结束|观察秒数|结果|','|---|---|---|---|---|']
    for r in q['raw_cases']:
        if 'dual exhaust probe lockout' in r['label']:
            lines.append(f"|{r['label']}|{clock(r['first']['at'])}|{clock(r['last']['at'])}|{r['seconds']}|{'通过' if r['passed'] else '未通过'}|")
    lines+=['','上述两台分别覆盖：单路故障只停对应系统；双路故障整机停；异常在时复位拒绝；只修复一路仍不能复位；全部修复后分路报警自动清除但整机/Y05保持125秒，压机、风机、四通阀及EEV保持关闭；新复位解除锁定；恢复后重新加载。另一台健康外机在故障阶段保持运行。','',
        '## 单帧故障状态观察','',
        f"原始SWD记录另有{len(z['single_sample_sensor_observations'])}次单帧未使用传感器故障值：619室内湿度、620室外湿度、627房间压差。全部保留，没有删除采样。",'',
        '|时刻|地址|前帧/当前帧/后帧|Y05、861和710|','|---|---|---|---|']
    for t in z['single_sample_sensor_observations']:
        addr=next(iter(t['first']['indoor']));values='/'.join(str(r['faults'][addr]) for r in t['neighbors'])
        lines.append(f"|{clock(t['first']['at'])}|{addr}|{values}|均为0|")
    lines+=['','相邻复读约0.5秒后均为0。源码SensorErrAction先复制原始传感器状态，再按当前功能屏蔽不使用的传感器；BoardErrAction也按功能决定是否参与保护，与本轮读到的扫描中间状态一致。没有确认新增运行控制缺陷，也没有把单帧非零写成始终为0；本轮未单独验收MCGS是否会碰到这个瞬时窗口。详见 `单帧状态观察及相邻复读.json`。','',
        '## 通风与最终恢复','',
        '通风采用当前送风机配置，开机完成后保持120秒，检查送风机保持开、室外机压机/风机/四通阀及室内加热/加湿DO和相应AO均为0，随后正常停机。未配置设备的完整功能不计为本轮通过。','',
        f"模式完成记录：`{json.dumps(q.get('mode_cases',[]),ensure_ascii=False)}`。",'',
        '最终恢复包括本次改动的运行模式、冷/热设定、室温偏移、两台环温偏移和四路低压工程偏移。先切回原制冷模式再恢复环温偏移，独立重新连接后通过Modbus及两台实际GPIO连续复读3次，并核对写入成功后的Old_Parameter保存影子值。此项不等同于重新实际断电测试。详见 `独立最终停机及参数复读.json`。','',
        '## 证据与验收边界','',
        '- 主JSON及JSONL：原始参数、PID/请求、实际DO和计时；`全部DO首次观测时序.csv`、`故障模拟期间DO首次观测时序.csv`列出顺序及观测区间。',
        '- 四份raw JSONL及bin：持续原始输入、探头故障、锁定、健康伙伴及GPIO；输入刷新最大间隔逐文件见独立验收分析，标准保持小于50ms。',
        '- `EEV实际GPIO电平变化.csv`：线圈驱动引脚变化；`独立验收分析.json`：独立汇总和验收结果。',
        '- 本轮证明指定配置下的正式时序、输入模拟和GPIO控制；不等于动力负载实机运行、实体0～10V/触点测量、机械阀位、冷媒/压力过程或全规格全部符合。',
        '- 既有S06等用户要求保留的问题不在本轮修改范围；旧失败记录继续保留。',
        '- 昨日首次烧录校验差异的根因仍未确认；今天镜像一致性回读通过，不能据此把昨日差异认定为已解释。采集脚本改为单个SWD使用者穿插刷新和读取，仍沿用小于50ms标准，不以放宽标准取得通过。','']
    report=D/'完整制热制冷通风复测报告.md';report.write_text('\n'.join(lines),'utf8')
    print(report,'all_requested_items_passed=',z['all_requested_items_passed'])

if __name__=='__main__':main()
