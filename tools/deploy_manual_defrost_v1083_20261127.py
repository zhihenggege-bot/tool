"""Normal stop, verified330-only flash; preserve real DIP1/4 and all settings."""
import json
import time
import traceback
import deploy_production_v1064_v1246_20261118 as d
from deploy_valveboard_gate_v1081_20261126 import config
from build_manual_defrost_v1083_20261127 import OUT,OLD,DAY
from build_normal_stop_v1070_20261119 import inventory
from diagnose_manual_do_20261126 import BOARDS,read_params

def main():
    path=DAY/'deployment.json';assert not path.exists()
    q=dict(started=d.now(),passed=False,scope='330 only; all process outputs stopped, isolated-load bench confirmed earlier')
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
    assert m['source_inventory']==inventory()
    assert json.loads((DAY/'ARM_regression.json').read_text('utf8'))['passed']
    assert all(d.sha(OUT/'PRODUCTION'/n)==h for n,h in m['artifacts'].items())
    try:
        c=d.client()
        try:
            q['before']=d.snap(c);q['config_before']=config(c);q['versions_before']=c.read_holding_registers(1,2622,30);save()
            assert q['before']['398']==[0] and q['before']['700'][9]==0 and q['before']['1300']==[0] and q['config_before']['388']==4
        finally:c.close()
        q['unchanged_outdoors']=[]
        for name,uid,target,_ in BOARDS[1:]:
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}) as ss:
                image=OUT/'PRODUCTION/PSC316_V12.58_PRODUCTION.hex';n=d.verify(ss.target,image);sy=d.symbols(image.with_suffix('.axf'))
                station=read_params(ss.target,sy,197,1)[0];assert station in (1,4)
                q['unchanged_outdoors'].append(dict(board=name,station=station,verified_bytes=n,settings=read_params(ss.target,sy,165,33),sha256=d.sha(image)));save()
        image=OUT/'PRODUCTION/PSC330_V10.83_PRODUCTION.hex'
        with d.ConnectHelper.session_with_chosen_probe(unique_id=BOARDS[0][1],target_override=BOARDS[0][2],options={'connect_mode':'attach','resume_on_disconnect':False,'frequency':1000000}) as ss:
            t=ss.target;q['old_verified_bytes']=d.verify(t,OLD/'PSC330_V10.82_PRODUCTION.hex')
            t.halt();debug=t.read32(0xE0042008);started=False;complete=False
            try:
                t.write32(0xE0042008,debug|0x1800)
                for name,a,n in (('flash',0x08000000,524288),('sram',0x20000000,131072)):
                    p=DAY/f'330_before_{name}.bin';assert not p.exists();p.write_bytes(bytes(t.read_memory_block8(a,n)));q[name+'_backup']=dict(file=p.name,sha256=d.sha(p))
                save();t.reset_and_halt();t.write32(0xE0042008,t.read32(0xE0042008)|0x1800)
                started=True;d.FileProgrammer(ss,chip_erase='sector',trust_crc=False).program(str(image))
                q['verified_bytes']=d.verify(t,image);q['image_sha256']=d.sha(image);complete=True;save()
            finally:
                if complete:t.write32(0xE0042008,debug);t.reset()
                elif not started:t.write32(0xE0042008,debug);t.resume()
                else:t.halt();q['recovery_required']=True;save()
        print('330 V10.83 FLASH VERIFIED',flush=True)
        c=d.client()
        try:
            end=time.monotonic()+100
            while True:
                try:
                    v=c.read_holding_registers(1,2622,30);after=config(c)
                    changes={a:[v0,after[a]] for a,v0 in q['config_before'].items() if after[a]!=v0}
                    ignore={1,107,115,118,119,166,167,259,373}
                    unexpected={a:v0 for a,v0 in changes.items() if int(a) not in ignore}
                    q.update(versions_after=v,config_after=after,config_changes=changes,unexpected_changes=unexpected);save()
                    if v[:6]==[330,10,83,2026,11,27] and v[6:12]==v[24:30]==[316,12,58,2026,11,26] and not unexpected:break
                except Exception as ex:q.setdefault('startup_reads',[]).append(str(ex));save()
                assert time.monotonic()<end,('postflash checks',q);time.sleep(.5)
            q['after']=d.snap(c)
            assert q['after']['398']==[0] and q['after']['700'][9]==0 and q['after']['1300']==[0]
            q['passed']=True;q['finished']=d.now();save()
            m['flashed']=True;(OUT/'PRODUCTION/manifest.json').write_text(json.dumps(m,indent=2),'utf8')
        finally:c.close()
    except BaseException:q['error']=traceback.format_exc();save();raise
    print('DEPLOYMENT PASS; count4, DIP1/4 unchanged',flush=True)

if __name__=='__main__':main()
