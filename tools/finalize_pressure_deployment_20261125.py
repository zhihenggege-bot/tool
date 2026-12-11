"""Complete asynchronous mirror refill audit; never reprogram any board."""
import json
import time
from deploy_pressure_by_type_20261125 import DAY,OUT,R,BOARDS,EXPECTED,d,dump,idle


def main():
    q=json.loads((DAY/'deployment.json').read_text('utf8'))
    assert len(q['boards'])==3 and all(r['programmed'] for r in q['boards'])
    path=DAY/'deployment_final_audit.json';assert not path.exists()
    result=dict(started=d.now(),passed=False,reprogrammed=False,retained_original_deployment_error=q.get('error'),samples=[])
    c=d.client()
    try:
        deadline=time.monotonic()+180
        ignore={1,107,115,118,119,167,373,259,1875,1923,1971,2019,1876,1924,1972,2020}
        while True:
            s=d.snap(c);actual=d.config(c)
            mismatch={a:[v,actual[a]] for a,v in q['config_before_flash'].items() if int(a) not in ignore and actual[a]!=v}
            result['samples'].append(dict(at=d.now(),configuration_mismatches=mismatch));dump(path,result)
            if not mismatch:break
            assert time.monotonic()<deadline,mismatch
            time.sleep(.5)
        assert s['2622']==EXPECTED and idle(s) and actual['107']==2
        result.update(snapshot=s,config_after=actual,configuration_mismatches=mismatch,boards=[])
    finally:c.close()
    for row,bd in zip(q['boards'],BOARDS):
        image=R/row['new_image']
        with d.ConnectHelper.session_with_chosen_probe(unique_id=bd[1],target_override=bd[2],options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}) as ss:
            r=dict(board=bd[0],verified_bytes=d.verify(ss.target,image),runtime=d.runtime(ss.target,image.with_suffix('.axf')))
            assert r['runtime']==dict(recovery=300,profile=0,minimum_stop=120,minimum_run=180)
            result['boards'].append(r)
    result.update(passed=True,finished=d.now());dump(path,result)
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
    m.update(flashed=True,hardware_tested=False,deployment_evidence=str((DAY/'deployment.json').relative_to(R)),deployment_final_audit=str(path.relative_to(R)))
    dump(OUT/'PRODUCTION/manifest.json',m)
    print('THREE BOARD DEPLOY FINAL AUDIT PASS;configuration preserved;production timing verified',flush=True)


if __name__=='__main__':main()
