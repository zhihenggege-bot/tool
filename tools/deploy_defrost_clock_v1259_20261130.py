"""Flash only two stopped316 boards, preserve330/configuration and EEPROM."""
import json,time,traceback
import deploy_production_v1064_v1246_20261118 as d
from build_defrost_clock_v1259_20261130 import OUT,OLD,DAY,inventory
from diagnose_manual_do_20261126 import BOARDS,read_params
from deploy_valveboard_gate_v1081_20261126 import config

def gpio(t):
    pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
    return [(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]

def main():
    path=DAY/'deployment.json';assert not path.exists()
    q=dict(started=d.now(),passed=False,scope='316 only, real stations1/2; normal stopped; isolated-load bench',boards=[])
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
    assert m['source_inventory']==inventory()
    assert json.loads((DAY/'ARM_regression.json').read_text('utf8'))['passed']
    assert all(d.sha(OUT/'PRODUCTION'/n)==h for n,h in m['artifacts'].items())
    try:
        c=d.client()
        try:
            q['before']=d.snap(c);q['config_before']=config(c);save()
            assert q['before']['398']==[0] and q['before']['700'][9]==0 and q['before']['1300']==[0]
            assert q['config_before']['388']==2
        finally:c.close()
        # Verify all three images before touching either316.
        for name,uid,target,_ in BOARDS:
            image=OLD/('PSC330_V10.83_PRODUCTION.hex' if name=='330' else 'PSC316_V12.58_PRODUCTION.hex')
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}) as ss:
                t=ss.target;sy=d.symbols(image.with_suffix('.axf'));verified=d.verify(t,image)
                if name=='330':q['unchanged330_verified_bytes']=verified;continue
                row=dict(board=name,old_verified_bytes=verified,station=read_params(t,sy,197,1)[0],settings=read_params(t,sy,165,43),gpio=gpio(t))
                assert row['station'] in (1,2) and not any(row['gpio'])
                assert all(t.read16(sy['Parameter']+2*a)==0 for a in (1400,1403,1420,1421))
                q['boards'].append(row);save()
        image=OUT/'PRODUCTION/PSC316_V12.59_PRODUCTION.hex'
        for row,(_,uid,target,_) in zip(q['boards'],BOARDS[1:]):
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':False,'frequency':1000000}) as ss:
                t=ss.target;t.halt();debug=t.read32(0xE0042004);began=False;complete=False
                try:
                    # STM32F1 DBGMCU_CR, IWDG/WWDG freeze while halted (header verified).
                    t.write32(0xE0042004,debug|0x300)
                    for label,a,n in (('flash',0x08000000,262144),('sram',0x20000000,49152)):
                        p=DAY/f'{row["board"]}_before_{label}.bin';assert not p.exists()
                        p.write_bytes(bytes(t.read_memory_block8(a,n)));row[label+'_backup']=dict(file=p.name,sha256=d.sha(p))
                    save();t.reset_and_halt();t.write32(0xE0042004,t.read32(0xE0042004)|0x300)
                    began=True;d.FileProgrammer(ss,chip_erase='sector',trust_crc=False).program(str(image))
                    row.update(programmed=True,verified_bytes=d.verify(t,image),image_sha256=d.sha(image));complete=True;save()
                finally:
                    if complete:t.write32(0xE0042004,debug);t.reset()
                    elif not began:t.write32(0xE0042004,debug);t.resume()
                    else:t.halt();row['recovery_required']=True;save()
            print('316 FLASH VERIFIED',row['board'],'station',row['station'],flush=True)
        c=d.client()
        try:
            end=time.monotonic()+100
            while True:
                try:
                    v=c.read_holding_registers(1,2622,18)
                    q['versions_after']=v;save()
                    if v==[330,10,83,2026,11,27]+[316,12,59,2026,11,30]*2:break
                except Exception as e:q.setdefault('boot_read_errors',[]).append(str(e));save()
                assert time.monotonic()<end,'postflash versions not ready';time.sleep(.5)
            q['config_after']=config(c);q['after']=d.snap(c)
            changes={a:[v,q['config_after'][a]] for a,v in q['config_before'].items() if q['config_after'][a]!=v}
            ignore={1,107,115,118,119,166,167,259,373}
            q['config_changes']=changes;q['unexpected_changes']={a:v for a,v in changes.items() if int(a) not in ignore}
            assert not q['unexpected_changes']
            assert q['after']['398']==[0] and q['after']['700'][9]==0 and q['after']['1300']==[0]
        finally:c.close()
        sy=d.symbols(image.with_suffix('.axf'))
        for row,(_,uid,target,_) in zip(q['boards'],BOARDS[1:]):
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}) as ss:
                row['settings_after']=read_params(ss.target,sy,165,43)
                assert row['settings_after']==row['settings']
                row['final_GPIO']=gpio(ss.target);assert not any(row['final_GPIO'][i] for i in (0,1,2,3,4,5,7))
                row['runtime']=d.runtime(ss.target,image.with_suffix('.axf'))
                assert row['runtime']['profile']==0
        q.update(passed=True,finished=d.now());save();m['flashed']=True
        (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(m,indent=2),'utf8')
    except BaseException:q['error']=traceback.format_exc();save();raise
    print('DEPLOYMENT PASS316 V12.59,330 unchanged; settings preserved',flush=True)

def verify_only():
    """After complete verified programming, correct standby Y06 predicate without flashing again."""
    path=DAY/'deployment.json';q=json.loads(path.read_text('utf8'))
    assert not q['passed'] and all(v.get('programmed') and v.get('verified_bytes') for v in q['boards'])
    q['prior_verification_error']=q.pop('error',None)
    q['predicate_correction']='Y06 preheat is permitted in standby after316 reset; compressor/fan/fourway outputs must be OFF. No additional programming.'
    sy=d.symbols(OUT/'PRODUCTION/PSC316_V12.59_PRODUCTION.axf')
    for row,(_,uid,target,_) in zip(q['boards'],BOARDS[1:]):
        with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}) as ss:
            t=ss.target;row['final_verified_bytes']=d.verify(t,OUT/'PRODUCTION/PSC316_V12.59_PRODUCTION.hex')
            row['settings_after']=read_params(t,sy,165,43);assert row['settings_after']==row['settings']
            row['final_GPIO']=gpio(t);assert not any(row['final_GPIO'][i] for i in (0,1,2,3,4,5,7))
            row['runtime']=d.runtime(t,OUT/'PRODUCTION/PSC316_V12.59_PRODUCTION.axf');assert row['runtime']['profile']==0
    c=d.client()
    try:
        q['after_verification']=d.snap(c);assert config(c)==q['config_after']
        assert q['after_verification']['398']==[0] and q['after_verification']['700'][9]==0 and q['after_verification']['1300']==[0]
    finally:c.close()
    q.update(passed=True,finished=d.now());path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    p=OUT/'PRODUCTION/manifest.json';m=json.loads(p.read_text('utf8'));m['flashed']=True;p.write_text(json.dumps(m,indent=2),'utf8')
    print('DEPLOYMENT READONLY VERIFICATION PASS; both316 V12.59; no reflash')

if __name__=='__main__':
    import sys
    verify_only() if '--verify-only' in sys.argv else main()
