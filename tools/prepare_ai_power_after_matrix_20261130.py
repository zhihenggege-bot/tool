"""Sequential continuation after matrix has released all connections."""
import json,sys,time,subprocess
from pathlib import Path
DAY=Path(__file__).resolve().parents[1]/'测试证据/AI禁用量程偏移与断电保存_20261130'
end=time.monotonic()+1800
while True:
    q=json.loads((DAY/'在线检查.json').read_text('utf8'))
    action=q['actions'][-1]
    if action['action']=='matrix' and action.get('finished'):
        assert q.get('matrix_completed'),'matrix did not complete'
        break
    assert time.monotonic()<end,'matrix continuation limit'
    time.sleep(1)
subprocess.run([sys.executable,str(Path(__file__).with_name('online_ai_config_power_20261130.py')),'prepare_power'],check=True)
print('REAL POWER CYCLE READY; waiting user confirmation; no automatic reset',flush=True)
