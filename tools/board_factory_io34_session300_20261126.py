"""Unaccelerated300s final-release test on the user's actual station3/4 setup."""
import json
import time
import traceback
import argparse
import deploy_production_v1064_v1246_20261118 as d
from build_factory_io34_20261126 import DAY

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--attempt',default='');args=parser.parse_args();suffix=('_'+args.attempt) if args.attempt else ''
    folder=DAY/'当前3和4号补测';folder.mkdir(exist_ok=True)
    path=folder/('真实300秒退出'+suffix+'.json');assert not path.exists()
    q=dict(started=d.now(),passed=False,scope='normalCOM6->330;actual currentlyconfiguredstations3/4;noSWD/noreset/noaddresschange',writes=[],checks=[],events=[])
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    c=d.client();stream=(folder/('真实300秒采样'+suffix+'.jsonl')).open('x',encoding='utf8',buffering=1);last=None;notice=0
    def rd(a,n=1):return c.read_holding_registers(1,a,n)
    def wr(a,v):
        q['writes'].append(dict(at=d.now(),t=time.monotonic(),address=a,value=v));save();c.write_single_register(1,a,v)
    def sample(label):
        nonlocal last,notice
        z=dict(at=d.now(),t=time.monotonic(),label=label,gate=rd(1300)[0],commands=rd(2892,16),state=rd(709)[0],request=rd(398)[0],
            io=[rd(1740)[0],rd(1810)[0]],online=[rd(1968)[0],rd(2016)[0]],status_counts=[rd(1971)[0],rd(2019)[0]])
        stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
        sig=[z['gate'],z['commands'],z['io'],z['online']]
        if sig!=last:q['events'].append(z);save();last=sig
        assert z['state']==0 and z['request']==0,z
        if z['t']-notice>25:print('TRACE',label,'gate',z['gate'],'DO',[hex(x&0xff00) for x in z['io']],flush=True);notice=z['t']
        return z
    try:
        q['before']={str(a):rd(a,n) for a,n in ((2622,30),(388,1),(398,1),(709,1),(1300,19),(2892,16),(1343,2),(1926,42),(1974,42),(819,1))};save()
        assert q['before']['2622'][:6]==[330,10,79,2026,11,26] and q['before']['388']==[4]
        assert not any(q['before']['1300']+q['before']['2892'])
        z=sample('baseline');assert z['online']==[1,1] and all(v&0xff00==0 for v in z['io'])
        began=time.monotonic();wr(1300,1);wr(2896,1);wr(2905,1)
        on_deadline=time.monotonic()+25;seen_on=False;master_off=None;drop_start=None
        while True:
            z=sample('unaccelerated300s')
            if not seen_on:
                if [v&0xff00 for v in z['io']]==[0x1000,0x2000]:
                    seen_on=True;q['checks'].append(dict(name='bothstation valveDO on withcorrectcrossunitisolation',passed=True,observed=z));save()
                else:assert time.monotonic()<on_deadline,('DO noton',z)
            if seen_on and z['gate']==1:
                assert z['commands'][4]==1 and z['commands'][13]==1,('commands prematurelycleared',z)
                if [v&0xff00 for v in z['io']]!=[0x1000,0x2000]:
                    if drop_start is None:drop_start=z;q.setdefault('feedback_drop_events',[]).append(dict(start=z));save()
                    assert z['t']-drop_start['t']<2.5,('DO mirrorpersistentlyoff while commandon',z)
                elif drop_start is not None:
                    q['feedback_drop_events'][-1].update(recovered=z,duration_s=z['t']-drop_start['t']);save();drop_start=None
            if z['gate']==0:
                if master_off is None:
                    master_off=z;q['master_autoexit']=z;q['elapsed_to_master_gate0_s']=z['t']-began;save()
                    assert 297<=z['t']-began<=306,q['elapsed_to_master_gate0_s']
                    assert seen_on and not any(z['commands']),z
                if all(v&0xff00==0 for v in z['io']):
                    q['checks'].append(dict(name='300s masterautoexit clears16commands andboth316DOmirrors',passed=True,elapsed_since_request_s=z['t']-began,observed=z));save();break
            assert z['t']-began<330,'timeout300s';time.sleep(.3)
        q['sequence_completed']=True
    except BaseException:q['error']=traceback.format_exc();save();raise
    finally:
        try:
            wr(1300,0);deadline=time.monotonic()+25
            while True:
                z=sample('cleanup')
                if z['gate']==0 and not any(z['commands']) and all(v&0xff00==0 for v in z['io']):break
                assert time.monotonic()<deadline,z;time.sleep(.3)
            q['after']={str(a):rd(a,n) for a,n in ((388,1),(398,1),(709,1),(1300,19),(2892,16),(1343,2),(1926,42),(1974,42),(819,1))}
            for key in ('388','1343','1926','1974'):assert q['after'][key]==q['before'][key],('unexpectedconfig',key)
            q['cleanup_verified']=True
        except BaseException:q['cleanup_error']=traceback.format_exc();save();raise
        finally:c.close();stream.close();q['finished']=d.now();q['passed']=bool(q.get('sequence_completed') and q.get('cleanup_verified'));save()
    print('REAL300S PASS',q['elapsed_to_master_gate0_s'],flush=True)

if __name__=='__main__':main()
