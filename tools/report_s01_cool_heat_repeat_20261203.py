"""Analyze four repetitions using their actual unchanged four-way30s/hold0."""
import json
import report_three_findings_20261203 as report
from board_s01_cool_heat_repeat_20261203 import DAY


def main():
    report.DAY=DAY
    report.FOURWAY_START_OVERRIDE=30
    report.FOURWAY_STOP_OVERRIDE=0
    report.main()
    path=DAY/'独立验证分析.json'
    q=json.loads(path.read_text('utf8'))
    q['checks']['fourway_stop_current_hold0']=q['checks'].pop('fourway_stop_hold0_and30')
    q['checks']['all16_eev_ready_and_wait10s']=len(q['eev_startup_observations'])==16 and all(
        r['ready']==1 and r['observed_wait_ms']>=10000 for r in q['eev_startup_observations'])
    q['passed']=all(q['checks'].values())
    path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('S01 FOUR NORMAL ROUNDS INDEPENDENT ANALYSIS',q['passed'],flush=True)


if __name__=='__main__':main()
