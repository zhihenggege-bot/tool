"""Read saved files only; does not connect to boards or affect the running test."""
import json
import argparse
from pathlib import Path
from board_defrost_supplement_20261127 import DAY

ap=argparse.ArgumentParser();ap.add_argument('--attempt',default='2');args=ap.parse_args()
p=DAY.with_name(DAY.name+'_第'+args.attempt+'轮')
q=json.loads((p/'补测结果.json').read_text('utf8'))
print('PROGRESS',q.get('progress'),'finished',q.get('finished'),'error',q.get('error','').splitlines()[-1:] or None,'cleanup',q.get('cleanup_error','').splitlines()[-1:] or None)
for path in sorted(p.glob('*采样.jsonl')):
    with path.open('rb') as f:
        f.seek(max(0,path.stat().st_size-25000));lines=f.read().splitlines()
    z=json.loads(lines[-1])
    if 'station' in z:
        s=z['symbols'];print('UNIT',z['station'],z['at'],'DO',z['gpio'],'phase',z['published'][:2],
            'env/fin',[z['published'][i] for i in (2,11,12)],'gap',s['DefGapCount'][:2],
            'runtime',s['PSC316DefrostRunTime'],'faults',[600+i for i,x in enumerate(z['faults']) if x])
    else:print('330',z['at'],'step',z['state'][9],'owner',z['owner'],'comm',z['comm'],'target',z['PID'][-1])
