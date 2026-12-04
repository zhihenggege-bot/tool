"""Write the verified four-round and fault report from recorded evidence."""
import json
from board_s01_cool_heat_repeat_20261203 import DAY


def main():
    a=json.loads((DAY/'独立验证分析.json').read_text('utf8'))
    final=json.loads((DAY/'最终独立恢复及故障验收.json').read_text('utf8'))
    q=json.loads(max(DAY.glob('板测_*.json')).read_text('utf8'))
    f=json.loads(max((DAY/'故障模拟').glob('板测_*.json')).read_text('utf8'))
    prior=json.loads((DAY/'故障模拟'/f['prior_fault_segment']).read_text('utf8'))
    fault_cases=prior['fault_cases']+f['fault_cases']
    assert a['normal_rounds_operational_passed'] and a['restore_alarm_cause_verified'] and final['acceptance_completed'] and final['covered_checks_passed'] and q['passed']
    lines=['# S01修复后：制冷、制热各两轮及故障模拟','',
        f"开始：{q['started']}；最终复核：{final['finished']}。330 V10.90、两台316 V12.63，PRODUCTION正式档；本轮未修改或重新烧录固件。",'',
        '**结论：制冷两轮、制热两轮的正常时序通过；追加故障模拟确认1处低压未解除时复位清报警缺陷，另有1项运行中排气探头报警保持待复核。因此本轮故障验收没有全部通过。**','',
        '## 条件与范围','',
        '- 用户已确认动力负载断开，仅继电器／指示灯。通过ST-Link读取实际GPIO并记录软件EEV位置；不扩大为触点、电压、阀实际机械位置或带冷媒运行验收。',
        '- 使用当前Ⅰ型双定频风机、室温PID制冷／热泵制热；1300=0，1299=0。保护参数保持：压机最小停机120秒、最小运行180秒、动作间隔30秒，EEV到位后等待10秒，四通阀得电延时30秒、正常停机保持0秒。',
        '- 正常设定值及±10℃内的温度偏移建立冷热需求；制热环境许可完整等待300秒。故障使用正常共享DI极性切换及原始NTC采样模拟，不写故障位、输出、PID需求、计时或累计值。',
        '', '## 四轮正常启停','',
        f"四轮均完成四路加载，共16次实际压机GPIO启动；连续记录{a['snapshots']}组快照，最大组间隔{a['max_within_segment_gap_s']:.3f}秒。记录时刻是首次观测，延时区间包含采样不确定度。",'',
        '|检查|结果|','|---|---|']
    labels={
        'four_compressors_each_of_four_rounds':'制冷两轮、制热两轮各四路加载',
        'no_aggregate_alarm_or_protective_stop':'正常流程无总报警、无保护停机',
        'cooling_fourway_off':'制冷四通阀全部保持断电',
        'no_confirmed_compressor_minimum_violation':'未发现压机最小运行／停机被突破',
        'no_confirmed_action_gap_below30':'未发现压机动作间隔不足30秒',
        'fourway_board_clock_full_delay':'制热四通阀完整达到30秒得电延时',
        'fourway_stop_current_hold0':'四通阀按本轮正常停机保持0秒关闭',
        'all16_eev_ready_and_wait10s':'16次启动均满足EEV预开到位后10秒等待',
        'no_high_ambient_fan_handover_drop':'未见预启动交接造成风机误停',
        'no_stable_count119_bounce':'稳定运行119实际台数与GPIO一致',
        'all8_runtime_channels_count_correctly':'八路压机／风机累计运行计时正确',
        'monitor_mirrors_follow_live_totals':'监控累计值跟随板载计时'}
    lines += [f'|{labels.get(k,k)}|通过|' for k,v in a['normal_rounds_operational_checks'].items() if v]
    lines += ['', '## 恢复参数时的Y05脉冲（保留）','',
        '四轮运行均无总报警；恢复结束时出现约2秒Y05脉冲，原始“整个采集过程零报警”检查保留为未通过，没有删除失败记录。',
        '原因已由原始板上模式、环温、禁止/等待位和当前ARM回放核对：脚本先恢复18.7/19.0℃环温、后切制冷，316收到模式广播前仍制热，停机启动温度不低于RWS18℃，属于环境禁止而非许可等待；收到制冷许可反馈后自行清除。未修改固件。',
        '结论分别记录：四轮正常运行及时序通过；恢复操作引起的短时环境禁止报警已解释。不能将本轮写成从头至尾从未报警。']
    lines += ['','## 压机加载／卸载间隔','','|动作|阶段|前系统→后系统|观测秒|可能范围秒|','|---|---|---|---:|---|']
    for title,key in [('加载','load_intervals'),('卸载','unload_intervals')]:
        for r in a[key]:lines.append(f"|{title}|{r['phase']}|{r['from_system']}→{r['to_system']}|{r['observed_s']}|{r['lower_s']}～{r['upper_s']}|")
    lines += ['','## 故障模拟','','八个DI点覆盖高压、低压、压机过载、风机过载，在两台板各验证一次；另有三项排气高温／探头故障。19个主要场景中18个通过，外机2排气探头报警保持未通过；另保留两台板“低压仍故障时复位”的失败场景。',
        '', '|故障组|外机/系统|验证结果|','|---|---|---|']
    for r in fault_cases:
        target='两台外机' if 'channel' in r else f"{r['name']}/系统{r['system']}"
        conclusion='报警、对应压机／四通阀关闭、EEV软件位置归零、恢复通过' if r['passed'] else '**未通过：低压仍故障时复位清报警；压机当时仍关闭**'
        lines.append(f"|{r['label']}|{target}|{conclusion}|")
    lines.append('|unit2 system1 exhaust probe failure|外机2/系统1|**报警保持未通过；对应压机、四通阀及EEV关闭通过，原因待复核**|')
    probe=final['pending_probe_finding']
    lines += ['', '## 运行中排气探头报警保持待复核','',
        f"外机2一号排气输入模拟期间，{probe['rows']}个样本均为9999／探头无效，615先报警后清除；对应压机及四通阀持续关闭、EEV归零。最大注入间隔{probe['max_stimulus_gap_s']:.3f}秒，尚不能排除样本之间采集覆盖或复位链影响；未确认固件根因。",
        f"停机下单探针密集注入复核结果：{probe['dense_stopped_result']['passed']}，详见{probe['dense_stopped_result']['source']}。停机复核不替代运行中报警保持验收，原运行失败保留。"]
    lines += ['','单系统故障时，健康伙伴压机及四通阀持续保持；风机故障按整台外机停机处理。故障停机可以优先于最小运行，不能将这一保护动作误判成普通停机时序缺陷。',
        '', '## 已确认、未修改：低压异常未解除时复位清报警','',
        '- 板测：两台316一号系统均先正确触发600并关闭压机；X01保持故障，330[524]执行正常复位后600变为0。伙伴压机持续运行，故障路在本段观察时仍受最小停机限制，未记录到带故障重启。',
        '- 根因：316 ErrorReset清除600起的故障区，只为高压保留专门保持判断；低压无相同保持。压机停止使CompRunTime归零，CompErrAction又要求运行时间超过启动屏蔽，因此低压输入未解除时不能立即重新置位。',
        '- 当前V12.63 ARM两路各自对照复现；不复位时报警保持，复位后清除，停机状态下继续扫描也不恢复，重新满足运行检测门槛后才再次检测。未修改固件。',
        '- 后续剩余低压常规保持／恢复测试未在异常持续时执行复位，不以这部分通过覆盖上述失败。',
        '', '|DI故障组|外机|首次有效输入|首次报警|首次压机GPIO关闭|输入至报警秒|','|---|---|---|---|---|---:|']
    for r in final['fault_analysis']:
        lines.append(f"|{r['label']}|{r['unit']}|{r['active_input'][11:23]}|{r['alarm'][11:23]}|{r['gpio_off'][11:23]}|{r['input_to_alarm_s']}|")
    lines += ['', 'DI生效时间取316首次读到极性处理后输入为1的时刻，不拿330写入时刻代替316收到时刻。低压包含原3秒DI确认及5秒低压确认，机械高压走现有同扫描快速保护。',
        '', '## 结束恢复','',
        '- 独立比对两阶段原设置与三块板当前设置；温度偏移、室温目标值、工作模式及DI极性均恢复，保存影子一致。',
        '- 398=0、709/710=0、119=0、861=0、1300=0、1299=0；1298仍为300秒，1345仍为0。内机设备输出及两台外机所有负载DO关闭，故障清零。',
        '- 完整Flash回读、版本、当前源码清单匹配；累计运行值保留。未做真实断电、真实压力开关动作、触点测量或带负载测试。',
        '- 只确认本轮当前配置和列出的场景；保留的S06等其它问题未在本轮修改，不将本轮通过写成全部机型或整机安全均已验收。',
        '', '## 证据','',
        '- [正常四轮独立时序分析](独立验证分析.json)',
        '- [正常四轮全部外机DO时间顺序](全部外机DO时序.csv)',
        '- [故障模拟全部外机DO时间顺序](故障模拟全部外机DO时序.csv)',
        '- [最终独立恢复及故障验收](最终独立恢复及故障验收.json)',
        '- [恢复Y05原因：板上记录与当前ARM对照](恢复期间Y05原因ARM与原始记录对照.json)',
        '- [包含恢复阶段的原始失败判据](独立验证分析_含恢复阶段原始失败.json)',
        '- [低压未解除复位缺陷：当前ARM对照](低压未解除复位缺陷_当前ARM对照.json)',
        f"- [首段故障失败原始记录](故障模拟/{f['prior_fault_segment']})",
        f"- [正常流程原始记录索引]({max(DAY.glob('板测_*.json')).name})",
        f"- [故障流程及原始NTC输入轨迹索引](故障模拟/{max((DAY/'故障模拟').glob('板测_*.json')).name})",'']
    (DAY/'测试报告.md').write_text('\n'.join(lines),'utf8')
    print('VERIFIED FOUR-ROUND/FAULT REPORT WRITTEN',DAY/'测试报告.md',flush=True)


if __name__=='__main__':main()
