"""Deploy only330 V10.88 after stopped checks, preserve backups and full readback."""
import json
import struct
import time
import traceback
from pathlib import Path
import deploy_production_v1064_v1246_20261118 as d

ROOT=d.R
OUT=ROOT/'.codex-tmp/optional_ntc_v1088_20261202/PRODUCTION'
DAY=ROOT/'测试证据/可选新风预热探头_V1088_20261202'
OLD=ROOT/'.codex-tmp/pid_deadband_v1087_20261202/PRODUCTION/PSC330_V10.87_PRODUCTION.hex'
NEW=OUT/'PSC330_V10.88_PRODUCTION.hex'
UID='50FF73067289515145451367'


def main():
    dest=DAY/'烧录记录.json'
    assert not dest.exists(),'Preserve previous attempt and diagnose first'
    q=dict(started=d.now(),authorization='2026-12-02 用户要求修改可选新风／预热后探头报警并测试；仅330两路故障需求门控',passed=False,boards_changed=['330'])
    def save():dest.write_text(json.dumps(q,ensure_ascii=False,indent=2),encoding='utf-8')
    def stopped(c):
        z={str(a):c.read_holding_registers(1,a,n) for a,n in ((398,1),(709,2),(1300,1),(1555,2),(1625,2),(2622,18))}
        assert z['398']==z['709'][:1]==z['1300']==[0],z
        assert all(v in (0,1) for v in z['1555']+z['1625']),z
        return z
    try:
        m=json.loads((OUT/'manifest.json').read_text(encoding='utf-8'))
        assert all(d.sha(ROOT/n)==h for n,h in m['source_inventory'].items())
        assert all(d.sha(OUT/n)==h for n,h in m['artifacts'].items())
        assert json.loads((DAY/'ARM验证.json').read_text(encoding='utf-8'))['passed']
        c=d.client()
        try:q['before_modbus']=stopped(c)
        finally:c.close()
        save()
        with d.ConnectHelper.session_with_chosen_probe(unique_id=UID,target_override='stm32f407ze',
             options={'connect_mode':'attach','resume_on_disconnect':False,'frequency':200000}) as ss:
            t=ss.target;sy=d.symbols(OLD.with_suffix('.axf'))
            def params(a,n):return list(struct.unpack('<'+'H'*n,bytes(t.read_memory_block8(sy['Parameter']+2*a,2*n))))
            q['old_verified_bytes']=d.verify(t,OLD)
            q['settings_before']={str(a):params(a,n) for a,n in ((1,499),(1229,60),(1298,2),(1319,55))}
            deadline=time.monotonic()+20
            while t.read8(sy['IndoorParameterSaveState']) or t.read8(sy['IndoorAiStState']):
                assert time.monotonic()<deadline,'storage still busy';time.sleep(.2)
            assert not any(t.read_memory_block8(sy['output']+3,2)),'indoor running outputs'
            q['storage_idle_before']=True
            t.halt();debug=t.read32(0xE0042008);began=complete=False
            try:
                t.write32(0xE0042008,debug|0x1800)
                for label,address,size in (('flash',0x08000000,524288),('sram',0x20000000,131072)):
                    path=DAY/f'330_V1087_before_{label}.bin';assert not path.exists()
                    path.write_bytes(b''.join(bytes(t.read_memory_block8(a,min(4096,address+size-a)))
                                              for a in range(address,address+size,4096)))
                    q[label+'_backup']=dict(file=path.name,sha256=d.sha(path))
                save();t.reset_and_halt();t.write32(0xE0042008,t.read32(0xE0042008)|0x1800)
                began=True;q['programming_started']=d.now();save()
                d.FileProgrammer(ss,chip_erase='sector',trust_crc=False).program(str(NEW))
                q['verified_bytes']=d.verify(t,NEW);q['hex_sha256']=d.sha(NEW);complete=True;save()
            finally:
                if complete:t.write32(0xE0042008,debug);t.reset()
                elif not began:t.write32(0xE0042008,debug);t.resume()
                else:t.halt();q['recovery_required']=True;save()
        time.sleep(15)
        c=d.client()
        try:q['after_modbus']=stopped(c)
        finally:c.close()
        assert q['after_modbus']['2622']==[330,10,88,2026,12,2]+[316,12,60,2026,12,1]*2
        with d.ConnectHelper.session_with_chosen_probe(unique_id=UID,target_override='stm32f407ze',
             options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
            sy=d.symbols(NEW.with_suffix('.axf'));t=ss.target
            q['final_verified_bytes']=d.verify(t,NEW)
            q['settings_after']={str(a):list(struct.unpack('<'+'H'*len(v),bytes(t.read_memory_block8(sy['Parameter']+2*int(a),2*len(v)))))
                                 for a,v in q['settings_before'].items()}
            ignored={1,107,115,118,119,166,167,259,373}
            q['settings_differences']={str(int(a)+i):[x,y] for a,v in q['settings_before'].items()
                                     for i,(x,y) in enumerate(zip(v,q['settings_after'][a])) if x!=y}
            q['unexpected_settings_differences']={a:v for a,v in q['settings_differences'].items() if int(a) not in ignored}
            assert not q['unexpected_settings_differences'],q['unexpected_settings_differences']
            assert t.read16(sy['Parameter']+2*1299)==0
        q.update(passed=True,finished=d.now());save();m['flashed']=True
        (OUT/'manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2),encoding='utf-8')
        print('DEPLOY PASS 330 V10.88 full readback; two316 V12.60 unchanged',flush=True)
    except BaseException:
        q.update(error=traceback.format_exc(),finished=d.now());save();raise


if __name__=='__main__':main()
