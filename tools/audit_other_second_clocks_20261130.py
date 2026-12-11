"""Read-only source/ARM audit of OTHER clocks; does not touch physical boards."""
import json
from test_defrost_clock_v1259_20261130 import fixture
from build_defrost_clock_v1259_20261130 import DAY

def main():
    f=fixture();f.p(99,1);f.p(193,30);f.p(1400,1);f.p(1403,1)
    f.var('Systick_1ms',100000);f.var('uc1s',0);f.call('ModuleCompAction')
    rows=[]
    for n in range(30):
        f.var('Systick_1ms',100001+n*1000);f.var('uc1s',1);f.call('ModuleCompAction')
        if f.var('Four',index=0,width=1):
            rows.append(dict(elapsed_ms=1+n*1000,setting_s=30,
                request=[f.var('Four',index=i,width=1) for i in range(2)],
                scope='isolated ModuleCompAction request, downstream final GPIO gating not executed'))
            break
    f=fixture(running=(0,0));f.var('Systick_1ms',100000);f.var('uc1s',0);f.call('ModuleCompCount')
    for n in range(120):
        f.var('Systick_1ms',100001+n*1000);f.var('uc1s',1);f.call('ModuleCompCount')
    q=dict(unchanged_source=True,fourway_start_request=rows,
        minimum_stop_counter=dict(elapsed_ms=119001,counter_s=f.var('CompStopTime',index=0,width=4),
            scope='counter only; does not establish actual early startup through330/EEV/fan gates'),
        source_review=dict(already_millisecond_clocks=['EEV到位后等待','四通阀正常停机保持','风机最低开停时间','330压机动作30秒','化霜退出60秒恢复'],
            not_fully_audited=['风机各温度条件保持','自动化霜分钟间隔/压机运行分钟门槛','保护检测秒计数'],
            limitation='No broad claim of all timing correct or all uc1s counters defective'))
    (DAY/'其他时序审计_未改动.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(q,ensure_ascii=False))

if __name__=='__main__':main()
