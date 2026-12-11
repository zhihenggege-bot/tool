"""Actual ARM reproduction:119 runtime count rolled back by save bound2."""
import json
from test_defrost_lifecycle_arm import Firmware
from build_di_faults_v1076_20261124 import OUT
from board_room_PID_v1076_20261124 import DAY


def main():
    f=Firmware(OUT/'PRODUCTION/PSC330_V10.76_PRODUCTION.axf')
    f.uc.mem_map(0x22000000,0x100000);f.call('ParameterInit')
    f.p(214,3)
    for m in (1,2):
        for c in (0,1):
            f.p(250+2*(m-1)+c,1)
            f.field(False,m,'CompStatus',c,2)
    f.call('IndoorRefreshRunningCompNum');before=f.p(119)
    assert before==4 and f.var('Parameter_max',index=119,width=2)==2
    f.var('Old_Parameter',2,index=119,width=2)
    f.var('IndoorParameterSaveIndex',119,width=2);f.var('IndoorParameterSaveState',1,width=1)
    f.call('WriteParamaterEEprom')
    after=f.p(119);assert after==2
    f.call('IndoorRefreshRunningCompNum');recomputed=f.p(119);assert recomputed==4
    result=dict(passed=True,hardware_access=False,actual_running_four_count=before,
        legacy_max119=2,save_shadow119=2,after_save_validation119=after,
        after_refresh119=recomputed,
        cause='119 is a runtime count inside persistent parameter range. Its max remains2. Save validation treats a correct count3/4 as out of range and restores prior shadow (often2). Next scan recomputes correct count; repeated rollback yields inconsistent monitor snapshots.',
        distinction='Target-vs-actual may differ while safety/timing gates execute;this separate119 rollback is a confirmed code defect,not a legitimate waiting condition.',
        firmware_changed=False)
    (DAY/'119台数显示根因_ARM.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    print('ARM ROOT CAUSE PASS:four running->1194->save validation restores2->next refresh4',flush=True)


if __name__=='__main__':main()
