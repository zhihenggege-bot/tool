"""Execute current ARM with different phase offsets to the global1s pulse."""
import json
from board_defrost_supplement_20261127 import DAY
from test_defrost_parameters_current_20261127 import fixture


def main():
    rows=[]
    for seconds in (120,180,240):
        for first_pulse_ms in (100,500,900):
            f=fixture(50);f.p(191,seconds//60);f.p(1409,1);f.p(1410,1)
            base=100000;f.var('Systick_1ms',base);f.var('uc1s',0);f.call('DefrostProcess')
            assert f.var('PSC316DefrostState')==1
            for pulse in range(1,seconds+1):
                elapsed=first_pulse_ms+1000*(pulse-1)
                f.var('Systick_1ms',base+elapsed);f.var('uc1s',1);f.call('DefrostProcess')
                if f.var('Comp',index=0,width=1)==0:break
            row=dict(configured_seconds=seconds,first_global_pulse_after_entry_ms=first_pulse_ms,
                observed_exit_ms=elapsed,defrost_counter=f.var('PSC316DefrostRunTime',index=0,width=4),
                recovery_state=f.var('PSC316DefrostState'),short_by_ms=seconds*1000-elapsed)
            row['phase_effect_reproduced']=row['defrost_counter']==seconds and row['recovery_state']==2 and 0<row['short_by_ms']<1000
            rows.append(row)
    q=dict(scope='Current actual ARM DefrostProcess with isolated valid heat inputs; global pulse phase varied, not hardware wall time',
        cases=rows,reproduced=all(r['phase_effect_reproduced'] for r in rows),
        cause='PSC316DefrostRunTime += uc1s includes first global pulse without measuring elapsed ms since circuit entered active defrost',
        fix_direction='Use per-participant actual defrost-running timestamp for timeout; preserve published seconds, protection/temperature exits, shared recovery, normal modes and original minimum stop/EEV gates. Not implemented in this testing task.')
    (DAY.with_name(DAY.name+'_第2轮')/'化霜整秒提前_当前ARM根因复现.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(q,ensure_ascii=True))


if __name__=='__main__':main()
