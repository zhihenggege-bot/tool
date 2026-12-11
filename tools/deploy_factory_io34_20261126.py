"""Flash only330; preserve316 and all persistent control settings."""
import json
import time
import traceback
import argparse
import deploy_production_v1064_v1246_20261118 as d
from build_factory_io34_20261126 import R,OUT,DAY,BASE,inventory

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--refresh-revision',action='store_true');parser.add_argument('--readback-revision',action='store_true');args=parser.parse_args()
    suffix='_readback3' if args.readback_revision else ('_refresh2' if args.refresh_revision else '')
    path=DAY/('deployment'+suffix+'.json');assert not path.exists()
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
    assert inventory()==m['source_inventory']
    assert json.loads((DAY/'ARM_regression.json').read_text('utf8'))['passed']
    assert all(d.sha(OUT/'PRODUCTION'/n)==h for n,h in m['artifacts'].items())
    q=dict(passed=False,started=d.now(),scope='330 only; all power loads confirmed disconnected;316 unchanged')
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    try:
        c=d.client()
        try:
            q['before']=d.snap(c);q['config_before']=d.config(c);save()
            assert q['before']['398']==[0] and q['before']['700'][9]==0 and q['before']['1300']==[0]
        finally:c.close()
        old=(OUT/'initial_build/PRODUCTION/PSC330_V10.79_PRODUCTION.hex') if args.refresh_revision else (BASE/'PSC330_V10.78_PRODUCTION.hex')
        if args.readback_revision:old=OUT/'refresh2_build/PRODUCTION/PSC330_V10.79_PRODUCTION.hex'
        image=OUT/'PRODUCTION/PSC330_V10.79_PRODUCTION.hex'
        with d.ConnectHelper.session_with_chosen_probe(unique_id='50FF73067289515145451367',target_override='stm32f407ze',options={'connect_mode':'attach','resume_on_disconnect':False,'frequency':1000000}) as ss:
            t=ss.target;q['old_verified_bytes']=d.verify(t,old);t.halt();debug=t.read32(0xE0042008);started=False;complete=False
            try:
                for name,a,n in (('flash',0x08000000,524288),('sram',0x20000000,131072)):
                    p=DAY/f'330_before{suffix}_{name}.bin';assert not p.exists();p.write_bytes(bytes(t.read_memory_block8(a,n)))
                    q[name+'_backup']=dict(file=p.name,sha256=d.sha(p))
                save();t.write32(0xE0042008,debug|0x1800);t.reset_and_halt();t.write32(0xE0042008,t.read32(0xE0042008)|0x1800)
                started=True;d.FileProgrammer(ss,chip_erase='sector',trust_crc=False).program(str(image))
                q['verified_bytes']=d.verify(t,image);q['image_sha256']=d.sha(image);complete=True;save()
            finally:
                if complete:t.write32(0xE0042008,debug);t.reset()
                elif not started:t.write32(0xE0042008,debug);t.resume()
                else:t.halt();q['recovery_required']=True;save()
        c=d.client()
        try:
            deadline=time.monotonic()+100
            while True:
                try:s=d.snap(c)
                except Exception as exc:
                    q.setdefault('boot_read_errors',[]).append(str(exc));save()
                    assert time.monotonic()<deadline,'boot read timeout';time.sleep(.4);continue
                q['after']=s;save()
                if s['2622']==[330,10,79,2026,11,26]+[316,12,58,2026,11,26]*2 and s['1300']==[0] and s['700'][9]==0:break
                assert time.monotonic()<deadline,'boot timeout';time.sleep(.5)
            q['new_commands']=c.read_holding_registers(1,2892,16);assert not any(q['new_commands'])
            # Config mirrors refill after reset. Ignore only known runtime words.
            while True:
                after=d.config(c)
                changes={a:[v,after[a]] for a,v in q['config_before'].items() if after[a]!=v}
                ignore={1,107,115,118,119,167,373,259}
                def runtime(a):return any(base+42<=a<base+48 for base in (1830,1878,1926,1974))
                unexpected={a:v for a,v in changes.items() if int(a) not in ignore and not runtime(int(a))}
                q.update(config_after=after,config_changes=changes,unexpected_config_changes=unexpected);save()
                if not unexpected:break
                assert time.monotonic()<deadline,unexpected;time.sleep(.5)
        finally:c.close()
        q['passed']=True;q['finished']=d.now();save();m['flashed']=True
        (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(m,indent=2),'utf8')
        print('330 V10.79 FLASH VERIFIED',q['verified_bytes'],flush=True)
    except BaseException:q['error']=traceback.format_exc();save();raise

if __name__=='__main__':main()
