"""Continue only after main bench has closed all ports and restored."""
import json,subprocess,sys,time
from pathlib import Path
from build_defrost_clock_v1259_20261130 import DAY
end=time.monotonic()+650
while True:
    q=json.loads((DAY/'补测结果.json').read_text('utf8'))
    if q.get('finished'):break
    assert time.monotonic()<end,'main bench did not finish'
    time.sleep(1)
assert q.get('sequence_completed') and q.get('restored') and not q.get('error') and not q.get('cleanup_error')
for script,args in (
    ('board_defrost_holds_v1259_20261130.py',[]),
    ('audit_defrost_clock_v1259_20261130.py',[]),
    ('audit_defrost_clock_v1259_20261130.py',['--folder',str(DAY.parent/'化霜条件完整计时_V1259_20261130')]),
    ('report_defrost_clock_v1259_20261130.py',[])):
    print('NEXT',script,*args,flush=True)
    subprocess.run([sys.executable,str(Path(__file__).with_name(script)),*args],check=True)
print('ALL DEFROST TIMING FIX ACCEPTANCE COMPLETE',flush=True)
