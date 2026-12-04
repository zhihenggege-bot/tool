"""Flash only two stopped316 boards; preserve330 V10.88 and all settings."""
import json
import struct
import time
import traceback
import deploy_production_v1064_v1246_20261118 as d
from build_fan_clock_v1261_20261202 import R,OUT,OLD,DAY
from build_normal_stop_v1070_20261119 import inventory

PATH=DAY/'烧录记录.json'
NEW=OUT/'PRODUCTION/PSC316_V12.61_PRODUCTION.hex'
PREVIOUS=OLD/'PSC316_V12.60_PRODUCTION.hex'
INDOOR=R/'.codex-tmp/optional_ntc_v1088_20261202/PRODUCTION/PSC330_V10.88_PRODUCTION.hex'
BOARDS=[('外机1','30FF71064E4B323247481843','stm32f103rc'),
        ('外机2','56FF6E065067545548562587','stm32f103rc')]


def gpio(t):
    pb=t.read32(0x40010c0c);pd=t.read32(0x4001140c)
    return [(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]


def params(t,sy,a,n):
    return list(struct.unpack('<'+'H'*n,bytes(t.read_memory_block8(sy['Parameter']+2*a,2*n))))


def main():
    assert not PATH.exists(),'Keep earlier deployment evidence'
    q=dict(started=d.now(),authorization='烧录并测试 1',passed=False,boards=[],flashed_330=False)
    def save():PATH.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    def stopped():
        c=d.client()
        try:
            z={str(a):c.read_holding_registers(1,a,n) for a,n in [(398,1),(709,2),(1300,1),(1299,1),(861,1),(2622,18)]}
            assert z['398']==z['709'][:1]==z['1300']==z['1299']==[0],z
            return z
        finally:c.close()
    try:
        m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
        assert inventory()==m['source_inventory']
        assert all(d.sha(OUT/'PRODUCTION'/n)==h for n,h in m['artifacts'].items())
        assert json.loads((DAY/'离线验收摘要.json').read_text('utf8'))['passed']
        q['before330']=stopped();save()
        with d.ConnectHelper.session_with_chosen_probe(unique_id='50FF73067289515145451367',target_override='stm32f407ze',
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
            q['330_verified_before']=d.verify(ss.target,INDOOR)
        for name,uid,target in BOARDS:
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                    options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
                t=ss.target;sy=d.symbols(PREVIOUS.with_suffix('.axf'))
                row=dict(board=name,probe=uid,old_verified_bytes=d.verify(t,PREVIOUS),
                    station=params(t,sy,197,1)[0],gpio_before=gpio(t),settings_before=params(t,sy,1,499))
                assert row['station']==int(name[-1]) and not any(row['gpio_before'][:6]),row
                assert all(params(t,sy,a,1)==[0] for a in (1400,1403,1420,1421)),row
                q['boards'].append(row);save()
        for row,(name,uid,target) in zip(q['boards'],BOARDS):
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                    options={'connect_mode':'attach','resume_on_disconnect':False,'frequency':200000}) as ss:
                t=ss.target;t.halt();debug=t.read32(0xE0042004);began=complete=False
                try:
                    t.write32(0xE0042004,debug|0x300)
                    for suffix,a,n in [('flash',0x08000000,262144),('sram',0x20000000,49152)]:
                        p=DAY/f'{name}_V1260_before_{suffix}.bin';assert not p.exists()
                        p.write_bytes(b''.join(bytes(t.read_memory_block8(x,min(4096,a+n-x))) for x in range(a,a+n,4096)))
                        row[suffix+'_backup']=dict(file=p.name,sha256=d.sha(p))
                    save();t.reset_and_halt();t.write32(0xE0042004,t.read32(0xE0042004)|0x300)
                    began=True;row['programming_started']=d.now();save()
                    d.FileProgrammer(ss,chip_erase='sector',trust_crc=False).program(str(NEW))
                    row.update(programmed=True,verified_bytes=d.verify(t,NEW),image_sha256=d.sha(NEW))
                    complete=True;save()
                finally:
                    if complete:t.write32(0xE0042004,debug);t.reset();row['reset_at']=d.now();save()
                    elif not began:t.write32(0xE0042004,debug);t.resume()
                    else:t.halt();row['recovery_required']=True;save()
            print('FLASH AND FULL READBACK PASS',name,flush=True)
        time.sleep(20)
        q['after330']=stopped()
        assert q['after330']['2622']==[330,10,88,2026,12,2]+[316,12,61,2026,12,2]*2,q['after330']
        for row,(name,uid,target) in zip(q['boards'],BOARDS):
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                    options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
                t=ss.target;sy=d.symbols(NEW.with_suffix('.axf'))
                row['final_verified_bytes']=d.verify(t,NEW);row['settings_after']=params(t,sy,1,499)
                row['settings_differences']={str(i+1):[a,b] for i,(a,b) in enumerate(zip(row['settings_before'],row['settings_after'])) if a!=b}
                row['unexpected_settings_differences']={a:v for a,v in row['settings_differences'].items() if int(a) not in {150,151,163,164}}
                assert not row['unexpected_settings_differences'],row['unexpected_settings_differences']
                row['gpio_after']=gpio(t);assert not any(row['gpio_after'][:6]),row['gpio_after']
                row['profile']=params(t,sy,1299,1)[0];assert row['profile']==0
                save()
        with d.ConnectHelper.session_with_chosen_probe(unique_id='50FF73067289515145451367',target_override='stm32f407ze',
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
            q['330_verified_after']=d.verify(ss.target,INDOOR)
        q.update(passed=True,finished=d.now());save();m['flashed']=True
        (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2),'utf8')
        print('DEPLOY PASS two316 V12.61;330 V10.88 unchanged',flush=True)
    except BaseException:q.update(error=traceback.format_exc(),finished=d.now());save();raise


if __name__=='__main__':main()
