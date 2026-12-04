"""Wait for closed normal capture, analyze it, then run authorized fault cases."""
import json
import time
from pathlib import Path
from board_s01_cool_heat_repeat_20261203 import DAY


def main():
    p=max(DAY.glob('板测_*.json'))
    end=time.monotonic()+5400
    while True:
        q=json.loads(p.read_text('utf8'))
        if q.get('execution_completed'):break
        if q.get('finished'):
            assert not q.get('error') and not q.get('cleanup_error'),q
        assert time.monotonic()<end,'normal sequences did not complete'
        time.sleep(3)
    import report_s01_cool_heat_repeat_20261203 as analysis
    analysis.main()
    assert json.loads((DAY/'独立验证分析.json').read_text('utf8'))['passed']
    print('NORMAL FOUR ROUNDS PASSED; STARTING MANUAL FAULT SIMULATION',flush=True)
    import board_s01_fault_repeat_20261203 as faults
    faults.main()
    import finalize_s01_coolheat_faults_20261203 as final
    final.main()
    import write_s01_coolheat_fault_report_20261203 as report
    report.main()


if __name__=='__main__':main()
