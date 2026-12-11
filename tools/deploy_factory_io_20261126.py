"""Authorized factory DO update, isolated power loads confirmed by user."""
import json
import time
import traceback
import deploy_production_v1064_v1246_20261118 as d
from build_factory_io_20261126 import R,OUT,DAY,inventory
from diagnose_manual_do_20261126 import BOARDS,IMAGES

def dump(p,q):p.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')

def main():
    path=DAY/'deployment.json';assert not path.exists()
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
    assert m['source_inventory']==inventory()
    assert all(d.sha(OUT/'PRODUCTION'/n)==h for n,h in m['artifacts'].items())
    assert json.loads((DAY/'ARM_regression.json').read_text('utf8'))['passed']
    q=dict(started=d.now(),passed=False,authorization='用户确认1300为工厂IO点检，并确认动力负载全部断开、仅继电器/指示灯',boards=[])
    save=lambda:dump(path,q)
    try:
        c=d.client()
        try:
            q['before']=d.snap(c);q['configuration_before']=d.config(c);save()
            assert q['before']['398']==[0] and q['before']['700'][9]==0
            for a in range(1302,1318):c.write_single_register(1,a,0)
            c.write_single_register(1,1300,0)
        finally:c.close()
        # Inspect all three old images and output state before any flash operation.
        for label,uid,target,stem in BOARDS:
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}) as ss:
                t=ss.target;old=IMAGES/(stem+'.hex');sy=d.symbols(old.with_suffix('.axf'))
                row=dict(board=label,old_sha256=d.sha(old),old_verified_bytes=d.verify(t,old))
                if label!='330':
                    pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                    row['before_GPIO']=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]
                    assert not any(row['before_GPIO'])
                q['boards'].append(row);save()
        for row,(label,uid,target,stem) in zip(q['boards'],BOARDS):
            model='330' if label=='330' else '316';version='10.78' if model=='330' else '12.58'
            image=OUT/f'PRODUCTION/PSC{model}_V{version}_PRODUCTION.hex'
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':False,'frequency':1000000}) as ss:
                t=ss.target;t.halt();debug=t.read32(0xE0042008);began=False;complete=False
                try:
                    for name,a,n in (('flash',0x08000000,524288 if model=='330' else 262144),('sram',0x20000000,131072 if model=='330' else 49152)):
                        backup=DAY/f'{label}_before_{name}.bin';assert not backup.exists();backup.write_bytes(bytes(t.read_memory_block8(a,n)))
                        row[name+'_backup']=dict(file=backup.name,sha256=d.sha(backup),bytes=n)
                    save();t.write32(0xE0042008,debug|0x1800);t.reset_and_halt();t.write32(0xE0042008,t.read32(0xE0042008)|0x1800)
                    began=True;row['programming_started']=d.now();save()
                    d.FileProgrammer(ss,chip_erase='sector',trust_crc=False).program(str(image))
                    row.update(new_image=str(image.relative_to(R)),sha256=d.sha(image),verified_bytes=d.verify(t,image));complete=True;save()
                finally:
                    if complete:t.write32(0xE0042008,debug);t.reset()
                    elif not began:t.write32(0xE0042008,debug);t.resume()
                    else:t.halt();row['recovery_required']=True;save()
            print('FLASH VERIFIED',label,row['verified_bytes'],flush=True)
        c=d.client()
        try:
            deadline=time.monotonic()+100
            expected=[330,10,78,2026,11,26]+[316,12,58,2026,11,26]*2
            while True:
                s=d.snap(c);q.setdefault('boot_samples',[]).append(dict(at=d.now(),snapshot=s));save()
                if s['2622']==expected and s['700'][9]==0 and s['398']==[0] and s['1300']==[0]:break
                assert time.monotonic()<deadline,'Postboot readiness timeout';time.sleep(.5)
            q['after']=s;q['configuration_after']=d.config(c)
            allowed={1,107,115,118,119,167,373,259,1875,1923,1971,2019,1876,1924,1972,2020}
            changes={a:[v,q['configuration_after'][a]] for a,v in q['configuration_before'].items() if q['configuration_after'][a]!=v}
            q['configuration_changes']=changes;q['unexpected_configuration_changes']={a:v for a,v in changes.items() if int(a) not in allowed}
            assert not q['unexpected_configuration_changes'],q['unexpected_configuration_changes']
        finally:c.close()
        q.update(passed=True,finished=d.now());save();m['flashed']=True;m['deployment_evidence']=str(path.relative_to(R));dump(OUT/'PRODUCTION/manifest.json',m)
    except BaseException:q.update(error=traceback.format_exc(),finished=d.now());save();raise

if __name__=='__main__':main()
