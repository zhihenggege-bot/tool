"""Authorized production deployment, stopped checks, backups and full readback."""
import json
import struct
import time
import traceback
from pathlib import Path
import deploy_production_v1064_v1246_20261118 as d
from deploy_fan_clock_v1261_20261202 import BOARDS, gpio
from build_normal_stop_v1070_20261119 import inventory

R = Path(__file__).resolve().parents[1]
DAY = R/'测试证据/三项异常板测_V1089_V1262_20261203'
OUT = R/'.codex-tmp/three_findings_v1089_v1262_20261202/PRODUCTION'
IMAGES = {'330': OUT/'PSC330_V10.89_PRODUCTION.hex', '316': OUT/'PSC316_V12.62_PRODUCTION.hex'}
OLD = {'330': R/'.codex-tmp/optional_ntc_v1088_20261202/PRODUCTION/PSC330_V10.88_PRODUCTION.hex',
       '316': R/'.codex-tmp/fan_clock_v1261_20261202/PRODUCTION/PSC316_V12.61_PRODUCTION.hex'}
EXPECTED_VERSIONS=[330,10,89,2026,12,2]+[316,12,62,2026,12,2]*2
AUTHORIZATION='2026-12-03 开始烧录并做验证测试；动力负载全部断开，只测继电器／指示灯'


def words(t, sy, a, n):
    return list(struct.unpack('<'+'H'*n, bytes(t.read_memory_block8(sy['Parameter']+2*a, 2*n))))


def main():
    dest = DAY/'烧录记录.json'
    assert not dest.exists(), 'Preserve previous deployment record'
    q = dict(started=d.now(), authorization=AUTHORIZATION,
             profile='PRODUCTION', passed=False, boards=[])
    def save():
        dest.write_text(json.dumps(q, ensure_ascii=False, indent=2), 'utf8')
    try:
        manifest = json.loads((OUT/'manifest.json').read_text('utf8'))
        assert inventory() == manifest['source_inventory']
        assert all(d.sha(OUT/n) == h for n, h in manifest['artifacts'].items())
        for name in ('三项修复ARM专项.json', '相关功能ARM回归汇总.json', '四通阀停机保持ARM回归.json'):
            assert json.loads((R/'测试证据/三项异常修复_V1089_V1262_20261202'/name).read_text('utf8'))['passed']
        c = d.client()
        try:
            q['before330'] = {str(a): c.read_holding_registers(1,a,n) for a,n in
                              [(398,1),(709,2),(1298,3),(2622,18),(2602,16),(2876,8)]}
            assert q['before330']['398'] == [0] and q['before330']['709'] == [0,0]
            assert q['before330']['1298'] == [300,0,0]
        finally:
            c.close()
        # Inspect every board before changing any image. Capture configuration
        # and exact persisted cumulative values while all outputs are stopped.
        targets = BOARDS + [('330','50FF73067289515145451367','stm32f407ze')]
        for name, uid, target in targets:
            kind = '330' if name == '330' else '316'
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                  options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
                t = ss.target; sy = d.symbols(OLD[kind].with_suffix('.axf'))
                row = dict(name=name, probe=uid, old_verified_bytes=d.verify(t,OLD[kind]),
                           settings_before=words(t,sy,1,499))
                row['extra_before'] = {str(a): words(t,sy,a,n) for a,n in
                                       ([(1229,60),(1298,2),(1319,55)] if kind=='330' else [(1580,14)])}
                row['runtime_before'] = words(t,sy,2602,16)+words(t,sy,2876,8) if kind=='330' else words(t,sy,1522,6)+words(t,sy,1602,4)
                if kind == '316':
                    row['gpio_before'] = gpio(t)
                    assert not any(row['gpio_before'][:6])
                    assert words(t,sy,197,1)==[int(name[-1])]
                    assert words(t,sy,1400,7)==[0]*7
                else:
                    assert not any(t.read_memory_block8(sy['output'],24))
                deadline=time.monotonic()+20
                busy = ('IndoorParameterSaveState','IndoorAiStState') if kind=='330' else ('RuntimeWriteState','RuntimeSaveRequested')
                while any(t.read8(sy[n]) for n in busy if n in sy):
                    assert time.monotonic()<deadline, ('storage busy',name)
                    time.sleep(.1)
                q['boards'].append(row);save()
        for row,(name,uid,target) in zip(q['boards'],targets):
            kind = '330' if name=='330' else '316'
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                 options={'connect_mode':'attach','resume_on_disconnect':False,'frequency':200000}) as ss:
                t=ss.target;t.halt();dbg=0xE0042008 if kind=='330' else 0xE0042004
                original=t.read32(dbg);mask=0x1800 if kind=='330' else 0x300;began=complete=False
                try:
                    t.write32(dbg,original|mask)
                    for label,addr,size in [('flash',0x08000000,524288 if kind=='330' else 262144),
                                            ('sram',0x20000000,131072 if kind=='330' else 49152)]:
                        p=DAY/f'{name}_before_{label}.bin';assert not p.exists()
                        p.write_bytes(b''.join(bytes(t.read_memory_block8(a,min(4096,addr+size-a)))
                                              for a in range(addr,addr+size,4096)))
                        row[label+'_backup']=dict(path=p.name,sha256=d.sha(p))
                    save();t.reset_and_halt();t.write32(dbg,t.read32(dbg)|mask)
                    began=True;row['programming_started']=d.now();save()
                    d.FileProgrammer(ss,chip_erase='sector',trust_crc=False).program(str(IMAGES[kind]))
                    row.update(verified_bytes=d.verify(t,IMAGES[kind]),image_sha256=d.sha(IMAGES[kind]),programmed=True)
                    complete=True;save()
                finally:
                    if complete:
                        t.write32(dbg,original);t.reset();row['reset_at']=d.now();save()
                    elif not began:
                        t.write32(dbg,original);t.resume()
                    else:
                        t.halt();row['recovery_required']=True;save()
            print('PROGRAM AND FULL READBACK PASS',name,flush=True)
        time.sleep(20)
        c=d.client()
        try:
            q['after330']={str(a):c.read_holding_registers(1,a,n) for a,n in
                           [(398,1),(709,2),(1298,3),(2622,18),(2602,16),(2876,8),(861,1)]}
        finally:c.close()
        assert q['after330']['2622']==EXPECTED_VERSIONS
        assert q['after330']['398']==[0] and q['after330']['709']==[0,0]
        assert q['after330']['1298']==[300,0,0]
        for row,(name,uid,target) in zip(q['boards'],targets):
            kind='330' if name=='330' else '316'
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                 options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
                t=ss.target;sy=d.symbols(IMAGES[kind].with_suffix('.axf'))
                row['final_verified_bytes']=d.verify(t,IMAGES[kind])
                row['settings_after']=words(t,sy,1,499)
                row['extra_after']={a:words(t,sy,int(a),len(v)) for a,v in row['extra_before'].items()}
                ignored={1,107,115,118,119,166,167,259,373} if kind=='330' else {150,151,163,164}
                row['settings_differences']={str(i+1):[a,b] for i,(a,b) in enumerate(zip(row['settings_before'],row['settings_after'])) if a!=b}
                row['unexpected_settings_differences']={a:v for a,v in row['settings_differences'].items() if int(a) not in ignored}
                assert not row['unexpected_settings_differences'], row['unexpected_settings_differences']
                assert row['extra_before']==row['extra_after'], ('extended settings changed',name)
                row['runtime_after']=words(t,sy,2602,16)+words(t,sy,2876,8) if kind=='330' else words(t,sy,1522,6)+words(t,sy,1602,4)
                assert row['runtime_before']==row['runtime_after'], ('cumulative time changed on deployment',name)
                row['gpio_after']=gpio(t) if kind=='316' else list(t.read_memory_block8(sy['output'],24))
                assert not any(row['gpio_after'][:6] if kind=='316' else row['gpio_after'])
                save()
        q.update(passed=True,finished=d.now());save()
        print('DEPLOY ALL THREE PASS; SETTINGS AND CUMULATIVE TIMES PRESERVED',flush=True)
    except BaseException:
        q.update(error=traceback.format_exc(),finished=d.now());save();raise


if __name__=='__main__':main()
