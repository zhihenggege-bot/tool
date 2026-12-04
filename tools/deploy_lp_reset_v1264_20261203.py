"""Authorized316-only production deployment;330 unchanged, settings preserved."""
import json
import struct
import time
import traceback
from build_lp_reset_v1264_20261203 import OUT,OLD,DAY,inventory
import deploy_production_v1064_v1246_20261118 as d
from deploy_fan_clock_v1261_20261202 import BOARDS,gpio

NEW=OUT/'PRODUCTION/PSC316_V12.64_PRODUCTION.hex'
PREVIOUS=OLD/'PSC316_V12.63_PRODUCTION.hex'
INDOOR=OLD/'PSC330_V10.90_PRODUCTION.hex'


def words(t,sy,a,n):
    lo=(sy['Parameter']+2*a)&~3;off=sy['Parameter']+2*a-lo
    raw=struct.pack('<'+'I'*((off+2*n+3)//4),*t.read_memory_block32(lo,(off+2*n+3)//4))
    return list(struct.unpack('<'+'H'*n,raw[off:off+2*n]))


def main():
    path=DAY/'烧录记录.json';assert not path.exists()
    q=dict(started=d.now(),profile='PRODUCTION',passed=False,boards=[],flashed_330=False,
        authorization='用户要求认真查找原因并改代码、烧录测试；本日已确认动力负载断开，仅继电器／指示灯')
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    def state():
        c=d.client()
        try:return {str(a):c.read_holding_registers(1,a,n) for a,n in [(398,1),(709,2),(1298,3),(2622,18),(861,1)]}
        finally:c.close()
    try:
        assert json.loads((DAY/'低压复位ARM专项及回归.json').read_text('utf8'))['passed']
        manifest=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
        assert inventory()==manifest['source_inventory']
        assert all(d.sha(OUT/'PRODUCTION'/name)==h for name,h in manifest['artifacts'].items())
        q['before330']=state()
        assert q['before330']['398']==[0] and q['before330']['709']==[0,0]
        assert q['before330']['1298']==[300,0,0] and q['before330']['861']==[0]
        with d.ConnectHelper.session_with_chosen_probe(unique_id='50FF73067289515145451367',target_override='stm32f407ze',options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
            sy=d.symbols(INDOOR.with_suffix('.axf'));q['330_verified_before']=d.verify(ss.target,INDOOR)
            q['330_settings_before']=words(ss.target,sy,1,499)
        # Precheck BOTH outdoor boards before any flashing.
        for name,uid,target in BOARDS:
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
                t=ss.target;sy=d.symbols(PREVIOUS.with_suffix('.axf'))
                row=dict(name=name,probe=uid,old_verified_bytes=d.verify(t,PREVIOUS),settings_before=words(t,sy,1,499),
                    extended_before=words(t,sy,1580,14),runtime_before=words(t,sy,1522,6)+words(t,sy,1602,4),gpio_before=gpio(t))
                assert not any(row['gpio_before'][:6]) and words(t,sy,197,1)==[int(name[-1])]
                assert words(t,sy,1400,7)==[0]*7 and not any(words(t,sy,600,28))
                end=time.monotonic()+20
                while any(t.read8(sy[n]) for n in ('RuntimeWriteState','RuntimeSaveRequested')):
                    assert time.monotonic()<end;time.sleep(.1)
                q['boards'].append(row);save()
        for row,(name,uid,target) in zip(q['boards'],BOARDS):
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':False,'frequency':200000}) as ss:
                t=ss.target;t.halt();dbg=t.read32(0xE0042004);began=complete=False
                try:
                    t.write32(0xE0042004,dbg|0x300)
                    for label,a,n in [('flash',0x08000000,262144),('sram',0x20000000,49152)]:
                        p=DAY/(name+'_before_'+label+'.bin');assert not p.exists()
                        p.write_bytes(b''.join(bytes(t.read_memory_block8(x,min(4096,a+n-x))) for x in range(a,a+n,4096)))
                        row[label+'_backup']=dict(path=p.name,sha256=d.sha(p))
                    save();t.reset_and_halt();t.write32(0xE0042004,t.read32(0xE0042004)|0x300)
                    began=True;row['programming_started']=d.now();save()
                    d.FileProgrammer(ss,chip_erase='sector',trust_crc=False).program(str(NEW))
                    row.update(programmed=True,verified_bytes=d.verify(t,NEW),image_sha256=d.sha(NEW));complete=True;save()
                finally:
                    if complete:t.write32(0xE0042004,dbg);t.reset();row['reset_at']=d.now();save()
                    elif not began:t.write32(0xE0042004,dbg);t.resume()
                    else:t.halt();row['recovery_required']=True;save()
            print('316 V12.64 FLASH AND FULL READBACK PASS',name,flush=True)
        time.sleep(20)
        end=time.monotonic()+45
        while True:
            q['after330']=state()
            if q['after330']['2622']==[330,10,90,2026,12,3]+[316,12,64,2026,12,3]*2 and q['after330']['861']==[0]:break
            assert time.monotonic()<end,q['after330'];time.sleep(.5)
        assert q['after330']['398']==[0] and q['after330']['709']==[0,0] and q['after330']['1298']==[300,0,0]
        for row,(name,uid,target) in zip(q['boards'],BOARDS):
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
                t=ss.target;sy=d.symbols(NEW.with_suffix('.axf'));row['final_verified_bytes']=d.verify(t,NEW)
                row['settings_after']=words(t,sy,1,499)
                row['unexpected_settings_differences']={str(i+1):[a,b] for i,(a,b) in enumerate(zip(row['settings_before'],row['settings_after'])) if a!=b and i+1 not in {150,151,163,164}}
                row['extended_after']=words(t,sy,1580,14)
                row['runtime_after']=words(t,sy,1522,6)+words(t,sy,1602,4)
                row['gpio_after']=gpio(t)
                assert not row['unexpected_settings_differences'] and row['extended_before']==row['extended_after']
                assert row['runtime_before']==row['runtime_after'] and not any(row['gpio_after'][:6])
                save()
        with d.ConnectHelper.session_with_chosen_probe(unique_id='50FF73067289515145451367',target_override='stm32f407ze',options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
            sy=d.symbols(INDOOR.with_suffix('.axf'));q['330_verified_after']=d.verify(ss.target,INDOOR)
            after=words(ss.target,sy,1,499)
            q['330_unexpected_differences']={str(i+1):[a,b] for i,(a,b) in enumerate(zip(q['330_settings_before'],after)) if a!=b and i+1 not in {1,107,115,118,119,166,167,259,373}}
            assert not q['330_unexpected_differences']
        q.update(passed=True,finished=d.now());save()
        print('316 ONLY DEPLOYMENT PASS;330 UNCHANGED;SETTINGS AND RUNTIME PRESERVED',flush=True)
    except BaseException:q.update(error=traceback.format_exc(),finished=d.now());save();raise


if __name__=='__main__':main()
