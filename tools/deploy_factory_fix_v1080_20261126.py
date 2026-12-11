"""Flash330 only, retain count4/DIP3/4 and compare persistent settings."""
import argparse
import json
import time
import traceback
import deploy_production_v1064_v1246_20261118 as d
from build_factory_fix_v1080_20261126 import R,OUT,DAY,OLD,inventory
from diagnose_manual_do_20261126 import BOARDS,read_params

def config(c):
    blocks=((0,125),(125,125),(250,125),(375,125),(1298,1),(1319,26),(1926,42),(1974,42))
    return {str(a+i):v for a,n in blocks for i,v in enumerate(c.read_holding_registers(1,a,n))}

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--revision',type=int,default=1);args=ap.parse_args()
    path=DAY/('deployment.json' if args.revision==1 else f'deployment_revision{args.revision}.json');assert not path.exists()
    q=dict(passed=False,started=d.now(),scope='330 only, real stations3/4;power loads previously confirmed disconnected')
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
    assert m['source_inventory']==inventory() and json.loads((DAY/'ARM_regression.json').read_text('utf8'))['passed']
    assert all(d.sha(OUT/'PRODUCTION'/n)==h for n,h in m['artifacts'].items())
    try:
        c=d.client()
        try:
            q['config_before']=config(c);q['before']=d.snap(c);q['versions_before']=c.read_holding_registers(1,2622,30);save()
            assert q['before']['398']==[0] and q['before']['700'][9]==0 and q['before']['1300']==[0] and q['config_before']['388']==4
        finally:c.close()
        q['outdoor_unchanged']=[]
        for name,uid,target,_ in BOARDS[1:]:
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}) as ss:
                image=OUT/'PRODUCTION/PSC316_V12.58_PRODUCTION.hex';n=d.verify(ss.target,image);sy=d.symbols(image.with_suffix('.axf'))
                station=read_params(ss.target,sy,197,1)[0];assert station in (3,4)
                q['outdoor_unchanged'].append(dict(board=name,station=station,verified_bytes=n,image_sha256=d.sha(image)));save()
        image=OUT/'PRODUCTION/PSC330_V10.80_PRODUCTION.hex'
        with d.ConnectHelper.session_with_chosen_probe(unique_id=BOARDS[0][1],target_override=BOARDS[0][2],options={'connect_mode':'attach','resume_on_disconnect':False,'frequency':1000000}) as ss:
            t=ss.target;q['old_verified_bytes']=d.verify(t,(OLD/'PSC330_V10.79_PRODUCTION.hex') if args.revision==1 else (OUT/'initial_revision/PRODUCTION/PSC330_V10.80_PRODUCTION.hex'));t.halt();debug=t.read32(0xE0042008);started=False;complete=False
            try:
                t.write32(0xE0042008,debug|0x1800)
                for name,a,n in (('flash',0x08000000,524288),('sram',0x20000000,131072)):
                    p=DAY/(f'330_before_{name}.bin' if args.revision==1 else f'330_before_revision{args.revision}_{name}.bin');assert not p.exists();p.write_bytes(bytes(t.read_memory_block8(a,n)));q[name+'_backup']=dict(file=p.name,sha256=d.sha(p))
                save();t.reset_and_halt();t.write32(0xE0042008,t.read32(0xE0042008)|0x1800)
                started=True;d.FileProgrammer(ss,chip_erase='sector',trust_crc=False).program(str(image))
                q['verified_bytes']=d.verify(t,image);q['image_sha256']=d.sha(image);complete=True;save()
            finally:
                if complete:t.write32(0xE0042008,debug);t.reset()
                elif not started:t.write32(0xE0042008,debug);t.resume()
                else:t.halt();q['recovery_required']=True;save()
        print('330 FLASH VERIFIED; waiting actual3/4 mirrors',flush=True)
        c=d.client()
        try:
            deadline=time.monotonic()+120
            while True:
                try:
                    versions=c.read_holding_registers(1,2622,30);after=config(c)
                    changes={a:[v,after[a]] for a,v in q['config_before'].items() if after[a]!=v}
                    ignore={1,107,115,118,119,167,373,259}
                    unexpected={a:v for a,v in changes.items() if int(a) not in ignore}
                    q.update(versions_after=versions,config_after=after,config_changes=changes,unexpected_config_changes=unexpected);save()
                    if versions[:6]==[330,10,80,2026,11,26] and versions[18:]==[316,12,58,2026,11,26]*2 and not unexpected:break
                except Exception as ex:q.setdefault('startup_reads',[]).append(str(ex));save()
                assert time.monotonic()<deadline,('postflash config/version mismatch',q.get('unexpected_config_changes'),q.get('versions_after'));time.sleep(.5)
            q['after']=d.snap(c);q['commands_after']=c.read_holding_registers(1,2892,20)
            assert not any(q['commands_after'][:16]) and q['after']['398']==[0] and q['after']['700'][9]==0 and q['after']['1300']==[0]
            q['passed']=True;q['finished']=d.now();save();m['flashed']=True;(OUT/'PRODUCTION/manifest.json').write_text(json.dumps(m,indent=2),'utf8')
        finally:c.close()
    except BaseException:q['error']=traceback.format_exc();save();raise
    print('DEPLOYMENT PASS V10.80 / V12.58, stations3/4 unchanged',flush=True)

if __name__=='__main__':main()
