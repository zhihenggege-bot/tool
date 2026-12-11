"""Read-only final image/parameter/save-shadow audit after all tests have stopped."""
import json
import argparse
import time
from contextlib import ExitStack
from board_defrost_clock_v1259_20261130 import DAY,OUT,BOARDS,read_params,d
from build_normal_stop_v1070_20261119 import inventory


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--folder',default=str(DAY));args=ap.parse_args()
    folder=__import__("pathlib").Path(args.folder);q=json.loads((folder/'补测结果.json').read_text('utf8'))
    assert q.get('finished') and q.get('restored') and not q.get('cleanup_error')
    expected={int(w['address']):w['value'] for w in q['writes'] if w.get('restore')}
    original_outdoors={}
    for raw in folder.glob('316*_原始采样.jsonl'):
        with raw.open(encoding='utf8') as f:first=json.loads(next(f))
        original_outdoors[first['station']]=first['settings']
    path=folder/'最终恢复及保存核对.json';r=dict(started=d.now(),read_only=True,passed=False,boards=[],save_polls=[])
    def save():path.write_text(json.dumps(r,ensure_ascii=False,indent=2),'utf8')
    c=d.client()
    try:
        r['hmi_snapshot']={str(a):c.read_holding_registers(1,a,n) for a,n in ((398,1),(700,11),(1300,1),(1298,2),(1389,11),(594,54),(1145,16),(1555,2),(1625,2),(1695,2),(1765,2),(1872,1),(1920,1),(1968,1),(2016,1))}
        assert r['hmi_snapshot']['398']==[0] and r['hmi_snapshot']['700'][9]==0 and r['hmi_snapshot']['1300']==[0]
        r['changed_setting_mismatches']={str(a):[v,c.read_holding_registers(1,a,1)[0]] for a,v in expected.items() if c.read_holding_registers(1,a,1)[0]!=v}
        assert not r['changed_setting_mismatches'];save()
    finally:c.close()
    with ExitStack() as stack:
        boards=[]
        for name,uid,target,_ in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=OUT/'PRODUCTION'/('PSC330_V10.83_PRODUCTION.hex' if name=='330' else 'PSC316_V12.59_PRODUCTION.hex')
            verified=d.verify(ss.target,image);sy=d.symbols(image.with_suffix('.axf'));t=ss.target
            station=0 if name=='330' else read_params(t,sy,197,1)[0]
            baseline=original_outdoors[station] if station else None
            wanted={a:v for a,v in expected.items() if a<500} if not station else {a:baseline[a-165]&65535 for a in range(182,193)}
            row=dict(board=name,station=station,verified_bytes=verified,image_sha256=d.sha(image),expected_saved_settings=wanted)
            if station:
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                row.update(GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],
                    faults=read_params(t,sy,600,28),EEV=read_params(t,sy,805,8))
                assert not any(row['GPIO']) and not any(row['faults'])
            r['boards'].append(row);boards.append((t,sy,row,wanted));save()
        end=time.monotonic()+150;stable=None
        while True:
            ready=True;poll=dict(at=d.now(),boards=[])
            for t,sy,row,wanted in boards:
                current={a:t.read16(sy['Parameter']+2*a) for a in wanted}
                shadow={a:t.read16(sy['Old_Parameter']+2*a) for a in wanted}
                flags={k:t.read8(sy[k]) for k in ('IndoorParameterSaveState','EEpflag') if k in sy}
                errors={k:t.read16(sy[k]) for k in ('CPURomWriteError','eepromerr') if k in sy}
                bad={str(a):dict(wanted=v,ram=current[a],saved_shadow=shadow[a]) for a,v in wanted.items() if current[a]!=v or shadow[a]!=v}
                ready=ready and not bad and not any(flags.values()) and not any(errors.values())
                poll['boards'].append(dict(board=row['board'],flags=flags,errors=errors,mismatches=bad))
                row.update(current=current,saved_shadow=shadow,flags=flags,errors=errors,mismatches=bad,
                    gate=read_params(t,sy,1300,1)[0],profile=read_params(t,sy,1299,1)[0])
                assert row['gate']==0 and row['profile']==0
            r['save_polls'].append(poll);save()
            if ready:
                stable=stable or time.monotonic()
                if time.monotonic()-stable>=2:break
            else:stable=None
            assert time.monotonic()<end,'save shadow did not settle'
            time.sleep(.3)
    assert inventory()==q['source_before'];r.update(passed=True,finished=d.now(),source_unchanged=True)
    save();print('FINAL RESTORATION/FLASH/SAVE-SHADOW AUDIT PASSED;no reset or power cycle')


if __name__=='__main__':main()
