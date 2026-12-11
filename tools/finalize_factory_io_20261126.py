"""Fresh configuration audit after asynchronous gateway refill; no flashing."""
import json
import time
import traceback
import deploy_production_v1064_v1246_20261118 as d
from build_factory_io_20261126 import R,OUT,DAY
from diagnose_manual_do_20261126 import BOARDS

def main():
    original=json.loads((DAY/'deployment.json').read_text('utf8'))
    assert len(original['boards'])==3 and all('verified_bytes' in r for r in original['boards'])
    path=DAY/'deployment_final_audit.json';assert not path.exists()
    q=dict(started=d.now(),passed=False,reprogrammed=False,original_audit_error_retained=original.get('error'),samples=[])
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    try:
        c=d.client()
        try:
            deadline=time.monotonic()+100
            ignore={1,107,115,118,119,167,373,259,1346,1347,1348,1349}
            # Gateway suffix42..47 is status/reply, not retained configuration.
            ignore.update(1830+u*48+i for u in range(4) for i in range(42,48))
            while True:
                actual=d.config(c)
                changes={a:[v,actual[a]] for a,v in original['configuration_before'].items() if int(a) not in ignore and actual[a]!=v}
                q['samples'].append(dict(at=d.now(),configuration_mismatches=changes));save()
                if not changes:break
                assert time.monotonic()<deadline,changes;time.sleep(.5)
            s=d.snap(c);assert s['2622']==[330,10,78,2026,11,26]+[316,12,58,2026,11,26]*2
            assert s['398']==[0] and s['700'][9]==0 and s['1300']==[0]
            q.update(snapshot=s,configuration_after=actual,configuration_mismatches=changes,boards=[])
        finally:c.close()
        for row,(label,uid,target,_) in zip(original['boards'],BOARDS):
            image=R/row['new_image']
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}) as ss:
                runtime=d.runtime(ss.target,image.with_suffix('.axf'))
                assert runtime==dict(recovery=300,profile=0,minimum_stop=120,minimum_run=180)
                q['boards'].append(dict(board=label,verified_bytes=d.verify(ss.target,image),runtime=runtime))
        q.update(passed=True,finished=d.now());save()
        m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'));m.update(flashed=True,hardware_tested=False,deployment_final_audit=str(path.relative_to(R)))
        (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(m,indent=2),'utf8')
        print('DEPLOYMENT FINAL AUDIT PASS; original failed early mirror audit retained; no reprogramming',flush=True)
    except BaseException:q['error']=traceback.format_exc();save();raise

if __name__=='__main__':main()
