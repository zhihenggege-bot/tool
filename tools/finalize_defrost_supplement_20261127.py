"""Build the concise reviewable report from independently checked evidence."""
import json
from board_defrost_supplement_20261127 import DAY


def main():
    p2=DAY.with_name(DAY.name+'_第2轮');p3=DAY.with_name(DAY.name+'_第3轮')
    a=json.loads((p2/'逐项验收.json').read_text('utf8'))
    final=json.loads((p3/'最终恢复及保存核对.json').read_text('utf8'))
    assert final['passed'] and a['functional_checks_passed']
    allcycles=[];rows=[]
    for folder in (p2,p3):
        q=json.loads((folder/'独立输出时序核对.json').read_text('utf8'))
        for b in q['boards']:
            for c in b['cycles']:
                allcycles.append(c)
                entry=c['entry'];end=c['recovery_entry'];last=c['last_active'];previous=c['entry_previous']
                timed=bool(entry['symbols']['PSC316DefrostTimedMode'][0]);setting=entry['settings']
                rows.append(dict(unit=c['station'],entry=entry['at'],exit=end['at'],
                    idle=c['idle']['at'],type='定时降级' if timed else '普通/手动',
                    ambient10=entry['published'][2],fin_end10=setting[25],duration_counter=c['max_runtime'],
                    active_phase_interval_s=[last['t']-entry['t'],end['t']-previous['t']],
                    recovery_bracket_ms=c.get('recovery_exit_elapsed_bracket_ms'),
                    gpio_sample_limit_s=b['max_sample_gap_s']))
    summary=dict(cycles=rows,checks=len(a['checks']),functional_checks_passed=a['functional_checks_passed'],
        strict_duration_accepted=a['strict_defrost_duration_accepted'],manual_modbus_interface_accepted=False,
        final_restoration_passed=True,firmware_modified=False,firmware_flashed=False)
    (DAY/'补测汇总.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
    lines=['# 当前正式档化霜补测结果（2026-11-27）','',
        '**计划场景已执行并恢复，但不能判为全部通过：确认一处不足1秒的化霜时长计时差异，另有手动化霜普通Modbus命令入口受限。**','',
        '330 V10.82、316 V12.58 PRODUCTION，实际外机1、4。三板Flash与构建逐字节一致、源码未改。保留4台配置及未接2、3号的通讯报警。软件GPIO、AO和EEV反馈不等于端子电压、继电器触点或机械阀位。','',
        f'本轮完成{len(rows)}次化霜/恢复循环，独立功能检查{len(a["checks"])}项通过；严格时长和命令接口另列，不以功能通过数覆盖。','',
        '| 项目 | 实际覆盖及结论 |','|---|---|',
        '|手动进入/退出|330确认制热运行后发旧HMI命令输入，进入、伙伴补开、逐路退出和恢复流程完成；不是普通Modbus按钮验收|',
        '|结束翅片温度|30℃：29.9℃保持，30℃只停对应压机；改60℃：59.9℃保持，60℃另一压机退出；均核对实际发布值|',
        '|自动第一组|正/负间隔15/16分钟真实累计；开始−2℃、温差10℃；正温2分钟、负温3分钟按计数自然退出|',
        '|自动第二组|正/负间隔16/15分钟真实累计；开始−4℃、温差15℃；正温4分钟、负温2分钟按计数自然退出|',
        '|连续条件|翅片等于−2℃不累计；低于但不足30秒不进入；回到等号清零。环温固定正常入口仍需连续60秒|',
        '|跨机互斥|两台同时合格，第二台等待第一台完整恢复、释放授权才进入；健康外机保持运行|',
        '|定时第一组|非环境探头故障后仅对应系统停机；阈值15℃，等于/高于不进入，降12℃进入；设2分钟，>6℃按减1分钟、计数60退出|',
        '|定时第二组|阈值5℃，等于/高于不进入，降3℃进入；设3分钟，<4℃按完整计数180退出|',
        '|恢复/重新加载|各轮60秒毫秒恢复及互斥，恢复期负载保持关闭；重新加载执行原最低停机、EEV和错峰条件|','',
        '## 确认问题与边界','',
        '1. 化霜持续时间按全局`uc1s`累计，首脉冲可能在进入后马上计入，故达到设定计数不代表经过完整秒数。板测3分钟约179.1秒、4分钟约239.3秒；定时减为1分钟的一轮约59.6秒、定时3分钟一轮约179.7秒。GPIO边沿上下界见逐项验收。当前ARM改变首脉冲相位9组均复现提前0.1～0.9秒，根因已定位。本轮未修改固件。',
        '2. 当前330写入校验拒绝普通Modbus写570/572/573；540台号选择可写。本轮通过仅模拟旧HMI输入字执行真实后续链路，不能宣称MCGS手动化霜按钮已可用。',
        '3. 状态及GPIO连续读并非原子快照，切换交界帧单列，保留前后时刻和恢复起点。60秒边界按包围区间核对，不以首次读取时钟冒充准确切换时刻。',
        '4. 原文“超过/大于”与代码分钟计数`>=`的等号口径仍单列；0℃正负分支和4～6℃定时时长继承未指定，不擅自判为符合。全部参数极值组合、真实结霜/压力/负载未覆盖。','',
        '## 每次循环时序','',
        '|外机|首次观测进入|首次观测恢复|首次观测回待机|累计秒数（两系统）|','|---|---|---|---|']
    for r in sorted(rows,key=lambda x:x['entry']):
        lines.append(f'|{r["unit"]}|{r["entry"][11:23]}|{r["exit"][11:23]}|{r["idle"][11:23]}|{r["duration_counter"]}|')
    lines.extend(['','## 恢复与证据','',
        '最终330正常停机、1300=0；温度模拟全部撤除。三块板Flash未变化；本轮修改的HMI值、316化霜参数及保存影子一致，保存忙标志和写错误均核对。当前连接外机无故障，未接2、3号报警保留。未做新的断电或复位。',
        '第1轮入口条件不足和第2轮Windows记录文件占用错误均保留，分别正常停机并恢复后继续。第3轮仅补剩余定时化霜；没有重复填报已通过。',
        '详细数据：相邻第2轮/第3轮的全部DO及AO变化.csv、独立输出时序核对.json、各316原始采样.jsonl、330同步采样.jsonl；第2轮逐项验收.json及化霜整秒提前_当前ARM根因复现.json；第3轮最终恢复及保存核对.json。'])
    (DAY/'补测结果与问题.md').write_text('\n'.join(lines),'utf8')
    print('FINAL REPORT',DAY/'补测结果与问题.md','cycles',len(rows),'checks',len(a['checks']))


if __name__=='__main__':main()
