"""Authorized three-board deployment, stopped outputs, backups and full readback."""
import json
import time
import traceback
from pathlib import Path
import deploy_production_v1064_v1246_20261118 as d
from build_pressure_by_type_20261125 import R,DAY,OUT,inventory
import deploy_di_faults_v1076_20261124 as old

OLD=old.configure()
BOARDS=OLD.BOARDS
EXPECTED=[330,10,77,2026,11,25,316,12,57,2026,11,25,316,12,57,2026,11,25]


def dump(path,q):
    p=path.with_suffix('.tmp');p.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8');p.replace(path)


def idle(s):
    # AlarmY05 and optional water frost AO are legitimate in standby.
    return (s['700'][9]==0 and s['398']==[0] and not any(v in (2,3,4) for v in s['1555']+s['1625'])
        and not any(s['814'][i] for i in (0,1,2,3,4,6,7)) and not any(s['1366']))


def main():
    path=DAY/'deployment.json'
    previous=json.loads(path.read_text('utf8')) if path.exists() else None
    if previous is not None:
        assert not previous['boards'] and not previous.get('passed'),'Do not repeat any programming'
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
    assert inventory()==m['source_inventory']
    assert all(d.sha(OUT/'PRODUCTION'/n)==h for n,h in m['artifacts'].items())
    assert json.loads((DAY/'ARM_regression.json').read_text('utf8'))['passed']
    assert json.loads((DAY/'107_readonly_ARM.json').read_text('utf8'))['passed']
    q=previous or dict(started=d.now(),passed=False,authorization='2026-11-25用户：烧录测试；107设置只读',boards=[])
    if previous is not None:q.setdefault('runner_corrections',[]).append(dict(at=d.now(),reason='Fault feedback1 is stopped, not running; correct idle predicate. No programming had started. Original snapshot and all stop samples retained.'))
    save=lambda:dump(path,q)
    try:
        c=d.client()
        try:
            if 'before' not in q:q['before']=d.snap(c);q['original_config']=d.config(c);save()
            assert q['before']['2622']==OLD.EXPECTED
            assert q['before']['163'][0]==0 and q['before']['1300']==[0]
            c.write_single_register(1,398,0);q['normal_stop_requested']=d.now();save()
            deadline=time.monotonic()+200
            while True:
                s=d.snap(c);q.setdefault('stop_samples',[]).append(dict(at=d.now(),snapshot=s));save()
                if idle(s):break
                assert time.monotonic()<deadline,'normal shutdown timeout'
                time.sleep(.5)
            q['config_before_flash']=d.config(c)
        finally:c.close()
        # Verify every old image before programming the first board.
        for bd in BOARDS:
            image=OLD.NEW if bd[0]=='330' else bd[6]
            with d.ConnectHelper.session_with_chosen_probe(unique_id=bd[1],target_override=bd[2],options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}) as ss:
                t=ss.target;sy=d.symbols(image.with_suffix('.axf'))
                row=dict(board=bd[0],old_image=str(image.relative_to(R)),old_verified_bytes=d.verify(t,image),programmed=False)
                if bd[0]!='330':
                    pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                    row['before_GPIO']=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]
                    assert not any(row['before_GPIO']),row
                    assert all(t.read16(sy['Parameter']+a*2)==0 for a in (1400,1403,1420,1421))
                q['boards'].append(row);save()
        for row,bd in zip(q['boards'],BOARDS):
            version='10.77' if bd[0]=='330' else '12.57';model='330' if bd[0]=='330' else '316'
            image=OUT/f'PRODUCTION/PSC{model}_V{version}_PRODUCTION.hex'
            with d.ConnectHelper.session_with_chosen_probe(unique_id=bd[1],target_override=bd[2],options={'connect_mode':'attach','resume_on_disconnect':False,'frequency':1000000}) as ss:
                t=ss.target;assert t.read32(0xE0042000)&0xfff==bd[3]
                t.halt();debug=t.read32(0xE0042008);began=False;complete=False
                try:
                    for name,addr,size in (('flash',0x08000000,bd[4]),('sram',0x20000000,bd[5])):
                        dest=DAY/f'{bd[0]}_before_{name}.bin';assert not dest.exists()
                        dest.write_bytes(bytes(t.read_memory_block8(addr,size)))
                        row[name+'_backup']=dict(file=dest.name,bytes=size,sha256=d.sha(dest))
                    save();t.write32(0xE0042008,debug|0x1800);t.reset_and_halt()
                    t.write32(0xE0042008,t.read32(0xE0042008)|0x1800)
                    began=True;row['programming_started']=d.now();save()
                    d.FileProgrammer(ss,chip_erase='sector',trust_crc=False).program(str(image))
                    row.update(programmed=True,new_image=str(image.relative_to(R)),sha256=d.sha(image),verified_bytes=d.verify(t,image))
                    complete=True;save()
                finally:
                    if complete:t.write32(0xE0042008,debug);t.reset()
                    elif not began:t.write32(0xE0042008,debug);t.resume()
                    else:t.halt();row['recovery_required']=True;save()
            print('FLASH VERIFIED',bd[0],row['verified_bytes'],flush=True)
        c=d.client()
        try:
            deadline=time.monotonic()+150
            while True:
                try:
                    s=d.snap(c);q.setdefault('boot_samples',[]).append(dict(at=d.now(),snapshot=s));save()
                    if s['2622']==EXPECTED and idle(s) and c.read_holding_registers(1,107,1)==[2]:break
                except Exception as e:q.setdefault('boot_errors',[]).append(str(e));save()
                assert time.monotonic()<deadline,'postboot not ready';time.sleep(.5)
            q['after']=s;q['config_after']=d.config(c)
            ignore={1,107,115,118,119,167,373,259,1875,1923,1971,2019,1876,1924,1972,2020}
            changes={a:[v,q['config_after'][a]] for a,v in q['config_before_flash'].items() if q['config_after'][a]!=v}
            q['configuration_changes']=changes;q['unexpected_changes']={a:v for a,v in changes.items() if int(a) not in ignore}
            assert not q['unexpected_changes'],q['unexpected_changes']
        finally:c.close()
        for row,bd in zip(q['boards'],BOARDS):
            image=R/row['new_image']
            with d.ConnectHelper.session_with_chosen_probe(unique_id=bd[1],target_override=bd[2],options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}) as ss:
                row['final_verified_bytes']=d.verify(ss.target,image);row['runtime']=d.runtime(ss.target,image.with_suffix('.axf'))
                assert row['runtime']==dict(recovery=300,profile=0,minimum_stop=120,minimum_run=180)
        q.update(passed=True,finished=d.now());save()
        m.update(flashed=True,hardware_tested=False,deployment_evidence=str(path.relative_to(R)))
        dump(OUT/'PRODUCTION/manifest.json',m)
        print('DEPLOYMENT PASS330 V10.77/two316 V12.57; stopped; original settings preserved',flush=True)
    except BaseException:q.update(error=traceback.format_exc(),finished=d.now());save();raise


if __name__=='__main__':main()
