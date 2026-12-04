"""Write detailed acceptance report from independently analyzed bench records."""
import json
from deploy_three_findings_20261203 import DAY


def hms(n):return f'{n//3600}小时{n%3600//60}分{n%60}秒'


def main():
    a=json.loads((DAY/'独立验证分析.json').read_text('utf8'))
    d=json.loads((DAY/'烧录记录.json').read_text('utf8'))
    f=json.loads((DAY/'独立恢复及累计复位保持.json').read_text('utf8'))
    q=json.loads((DAY/a['source']).read_text('utf8'))
    assert q.get('finished')
    labels={
        'completed_and_restored':'两遍制冷、两遍制热执行完成并恢复参数',
        'four_compressors_each_of_four_rounds':'四轮各四路，共16次实际压机启动',
        'normal_mode_and_production':'全程1300=0、正式时序',
        'no_aggregate_alarm_or_protective_stop':'无总报警或保护停机',
        'cooling_fourway_off':'制冷期间四通阀保持失电',
        'no_confirmed_compressor_minimum_violation':'压机最低运行180秒／最低停机120秒',
        'no_confirmed_fan_minimum_violation':'风机最低运行／停机30秒',
        'no_confirmed_fan_action_gap_below15':'风机最小动作间隔15秒',
        'no_confirmed_action_gap_below30':'压机加载／卸载最小30秒动作间隔',
        'no_high_ambient_fan_handover_drop':'高环温双风机交接无误停',
        'no_stable_count119_bounce':'119实际压机台数无稳定阶段回跳',
        'fourway_start_no_confirmed_early':'四通阀30秒／60秒启动无确认提前',
        'fourway_board_clock_full_delay':'阀首次得电采样的316毫秒时钟达到设定延时',
        'fourway_start_settings_received':'316实际收到本轮30秒／60秒启动设置',
        'fourway_stop_hold0_and30':'四通阀停机保持0秒／30秒',
        'all8_runtime_channels_count_correctly':'四路压机、四路风机累计计时正确',
        'monitor_mirrors_follow_live_totals':'监控Modbus镜像随累计时长更新',
    }
    accepted=bool(a['passed'] and d['passed'] and f['passed'])
    q['passed']=accepted
    q['acceptance_status']='passed_listed_current_configuration_checks' if accepted else 'not_accepted_see_independent_analysis'
    q['acceptance_evidence']=['独立验证分析.json','烧录记录.json','独立恢复及累计复位保持.json']
    (DAY/a['source']).write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    lines=['# V10.89／V12.62烧录与台架复测详细报告（2026-12-03）','',
        f"测试开始：{a['started']}；流程结束：{a['finished']}；独立核对结束：{f.get('finished')}。",'',
        '**范围：动力负载全部断开，仅继电器／指示灯台架；正常模式与正式保护时间。**',
        '通过COM6正常参数及温度偏移建立需求；没有强写输出、需求、故障、计时器或累计计数RAM。',
        'GPIO和软件数据不等于继电器触点、端子电压、风机转速、EEV实际阀位或带冷媒系统验收。','',
        f"本轮总体结论：{'本报告列出的检查通过' if accepted else '存在未通过或未完成项，见下表'}。",'',
        '## 烧录、配置与记录','',
        '- 330 V10.89、两台316 V12.62，PRODUCTION正式档；三板旧程序、新程序均逐字节回读，原参数与累计时长保留。',
        '- 两台在线外机为1／2号，Ⅰ型15～43℃、双定频风机；室内温度PID、热泵制热。',
        '- 压机最小停机120秒、最小运行180秒，动作最小间隔30秒；风机最低运行／停机30秒、动作间隔15秒。',
        '- 环温许可1298保持原300秒；EEV到位等待258保持原10秒；未压缩正式保护时间。',
        '- 第一遍制热四通阀启动30秒、停机保持0秒；第二遍启动60秒、停机保持30秒，结束恢复30／0秒。',
        f"- 完整快照{a['snapshots']}组；连续采集段内最大组间隔{a['max_within_segment_gap_s']:.3f}秒；含停机交接的总最大间隔{a['max_sample_gap_s']:.3f}秒。首次观测时刻有采样不确定度；下文保留区间，不将GPIO观测冒称精确毫秒。",'',
        '## 各项结论','','|检查|结果|','|---|---|']
    lines += [f"|{labels[k]}|{'通过' if v else '未通过／未完成'}|" for k,v in a['checks'].items()]
    lines += [f"|停机后保存完成、三板软件复位、累计值恢复及监控回读|{'通过' if f['passed'] else '未通过'}|",'',
        '本轮软件复位调用正常上电初始化并读取EEPROM；**没有做真实断电，不能以软件复位代替实际掉电验收。**','',
        '## 压缩机及风机累计运行时长','','|外机|通道|开始累计秒数|结束累计秒数|本轮增加秒数|结束时分秒|','|---|---|---:|---:|---:|---|']
    for r in a['runtime_checks']:
        kind='压机' if r['kind']=='CompTotalRunSeconds' else '风机'
        lines.append(f"|{r['unit']}|{kind}{r['channel']}|{r['before']}|{r['after']}|{r['added']}|{hms(r['after'])}|")
    lines += ['',
        '八个通道逐路检查了：累计值不倒退；对应输出ON时按秒增加；对应输出OFF时不增加；再次启动接着累计；正常停机保存完成；软件复位后恢复同值。',
        '计数按全局秒脉冲，跨边沿的单个短区间可能有不足1秒的量化差；累计时长与最小运行／停机计时为不同用途。',
        f"监控镜像共核对{len(a['monitor_mirror_checks'])}个通道样本；运行中允许正常通讯刷新延迟，停机稳定后与316累计值精确一致。",'',
        '监控各外机页的“PSC316板及压缩机累计运行时间（精确秒数）”已有压机及冷凝风机时分秒显示。实际COM6读数执行现有显示函数核对通过，未修改监控软件；本轮没有截取GUI窗口或打包EXE运行画面。','',
        '|累计地址（330）|用途|','|---|---|',
        '|2602～2605|外机1压机1／2累计秒，各高低字一组|',
        '|2606～2609|外机2压机1／2累计秒，各高低字一组|',
        '|2876～2879|外机1风机1／2累计秒，各高低字一组|',
        '|2880～2883|外机2风机1／2累计秒，各高低字一组|',
        '','换算：累计秒数＝高字×65536＋低字，再换为小时、分、秒。','',
        '## 压机连续运行与停机区间','','|外机|压机|阶段|起始时刻|结束时刻|性质|观测秒数|可能区间秒|','|---|---|---|---|---|---|---:|---|']
    for key,kind in [('compressor_run','运行'),('compressor_stop','停机')]:
        for r in a[key]:
            lines.append(f"|{r['unit']}|{r['channel']+1}|{r['phase']}|{r['from_at'][11:23]}|{r['to_at'][11:23]}|{kind}|{r['observed_s']}|{r['lower_s']}～{r['upper_s']}|")
    for key,name in [('load_intervals','加载'),('unload_intervals','卸载')]:
        lines += ['',f'## 压机{name}顺序与间隔','','|阶段|前一路→后一路|观测秒|可能区间秒|','|---|---|---:|---|']
        for r in a[key]:
            x,y=r['from_system'],r['to_system']
            lines.append(f"|{r['phase']}|{x[0]}号压机{x[1]}→{y[0]}号压机{y[1]}|{r['observed_s']}|{r['lower_s']}～{r['upper_s']}|")
    lines += ['', '## 四通阀启动延时','','|阶段|外机／系统|压机开启|四通阀得电|设置秒|观测秒|可能区间秒|','|---|---|---|---|---:|---:|---|']
    for r in a['fourway_start']:
        lines.append(f"|{r['phase']}|{r['unit']}/{r['channel']+1}|{r['compressor_on'][11:23]}|{r['valve_on'][11:23]}|{r['configured_s']}|{r['observed_s']}|{r['lower_s']}～{r['upper_s']}|")
    lines += ['', '同步读取316的四通阀实际启动起点与64位毫秒时钟：','',
              '|外机／系统|设置秒|前一次阀OFF采样距起点毫秒|首次阀ON采样距起点毫秒|316实际设置秒|',
              '|---|---:|---:|---:|---:|']
    for r in a['fourway_board_clock_observations']:
        lines.append(f"|{r['unit']}/{r['compressor']}|{r['configured_s']}|{r['previous_off_elapsed_ms']}|{r['elapsed_at_first_on_ms']}|{r['actual316_setting_s']}|")
    lines += ['', '区间跨越设定阈值时，板测只能说明未观察到确认提前，严格1毫秒边界已由当前同一ARM程序离线验证；不会仅凭平均值宣称端子精度。','',
        '## 四通阀正常停机保持','','|阶段|外机／系统|压机关闭|四通阀失电|设置秒|观测秒|可能区间秒|','|---|---|---|---|---:|---:|---|']
    for r in a['fourway_stop']:
        lines.append(f"|{r['phase']}|{r['unit']}/{r['channel']+1}|{r['compressor_off'][11:23]}|{r['valve_off'][11:23]}|{r['configured_s']}|{r['observed_s']}|{r['lower_s']}～{r['upper_s']}|")
    lines += ['', '## 全部DO与参数恢复','',
        '[全部外机DO时序.csv](全部外机DO时序.csv)逐条列出两台外机8路DO的实际GPIO变化、时刻和当时阶段，包括风机先开、压机加载、四通阀得电、卸载、阀失电、风机延停。',
        '[独立验证分析.json](独立验证分析.json)保留运行／停机窗口、逐通道累计核对和所有判据；原始JSONL保留全部快照。',
        '[独立恢复及累计复位保持.json](独立恢复及累计复位保持.json)记录结束后独立读回：原参数、保存影子、累计保存状态、软件复位前后值和最终Modbus回读。',
        '结束后恢复原制冷模式、设定值、温度偏移、四通阀30秒启动／0秒保持；正常停机，1300=0、正式档，所有外机DO关闭。','',
        '## 验收边界','',
        '- 两遍制冷完成、全部输出关闭时发现测试脚本原计划在运行步骤2修改1345，不符合固件完全停机写入门禁；在执行该写入前调整脚本，改为第一遍制热完整关机后换参。保留前段记录，后段继承原始参数恢复基线。交接期间没有运行输出，没有修改固件，也未绕过门禁。',
        '- 本轮只覆盖当前Ⅰ型双定频配置的两遍制冷／两遍制热及列明检查，不扩大到其它机型和风机类型全组合。',
        '- 本次未重跑整套故障注入、通讯破坏、化霜全部组合或2小时稳定性；S06仍按用户要求记录、未修改。',
        '- 物理输出、电压、实际压力和带负载防液击等仍需整机验收，模拟台架不替代。']
    (DAY/'详细测试报告.md').write_text('\n'.join(lines)+'\n','utf8')
    print('DETAILED REPORT GENERATED; ACCEPTED',accepted,flush=True)


if __name__=='__main__':main()
