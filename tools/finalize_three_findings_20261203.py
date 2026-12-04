"""Independent stopped restore audit and cumulative retention over SWD reset."""
import json
import struct
import time
import traceback
from contextlib import ExitStack
from deploy_three_findings_20261203 import DAY, OUT, IMAGES, BOARDS, gpio, words
from build_normal_stop_v1070_20261119 import inventory
import deploy_production_v1064_v1246_20261118 as d


def values(t,sy):
    return dict(compressors=list(struct.unpack('<2I',bytes(t.read_memory_block8(sy['CompTotalRunSeconds'],8)))),
                fans=list(struct.unpack('<2I',bytes(t.read_memory_block8(sy['OutdoorFanTotalRun'],8)))))


def main():
    source=max(DAY.glob('板测_*.json'));q=json.loads(source.read_text('utf8'))
    assert q.get('finished') and q.get('sequence_completed') and q.get('restored')
    dest=DAY/'独立恢复及累计复位保持.json';assert not dest.exists()
    result=dict(started=d.now(),passed=False,software_reset_only=True,actual_power_cycle=False,boards=[])
    def save():dest.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    try:
        assert inventory()==json.loads((OUT/'manifest.json').read_text('utf8'))['source_inventory']
        result['source_inventory_matches_verified_images']=True
        targets=BOARDS+[('330','50FF73067289515145451367','stm32f407ze')]
        with ExitStack() as stack:
            c=d.client();stack.callback(c.close)
            assert c.read_holding_registers(1,398,1)==[0]
            assert c.read_holding_registers(1,709,2)==[0,0]
            for name,uid,target in targets:
                kind='330' if name=='330' else '316';sy=d.symbols(IMAGES[kind].with_suffix('.axf'))
                ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                    options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}))
                t=ss.target;row=dict(board=name,verified_bytes=d.verify(t,IMAGES[kind]))
                current=words(t,sy,1,499);old=q['settings_all_before'][name]
                row['configuration_differences']={str(i+1):[a,b] for i,(a,b) in enumerate(zip(old,current)) if a!=b}
                dynamic={1,107,115,118,119,166,167,259,373} if kind=='330' else {1,150,151,163,164}
                row['unexpected_configuration_differences']={a:v for a,v in row['configuration_differences'].items() if int(a) not in dynamic}
                assert not row['unexpected_configuration_differences'],row
                if kind=='330':
                    assert not any(t.read_memory_block8(sy['output'],24))
                    changed={e['address'] for e in q['writes'] if 0<e['address']<500}
                    deadline=time.monotonic()+130
                    while True:
                        mismatches={str(a):[t.read16(sy['Parameter']+2*a),t.read16(sy['Old_Parameter']+2*a)]
                                    for a in changed if t.read16(sy['Parameter']+2*a)!=t.read16(sy['Old_Parameter']+2*a)}
                        if not mismatches:break
                        assert time.monotonic()<deadline,('parameter shadow',mismatches)
                        time.sleep(.2)
                    row['changed_settings_saved_shadow_matches']=True
                    row['extended_restored']={str(a):words(t,sy,a,1)[0] for a in (41,1298,1299,1300,1345)}
                    assert row['extended_restored']=={'41':30,'1298':300,'1299':0,'1300':0,'1345':0}
                else:
                    assert not any(gpio(t)[:6])
                    deadline=time.monotonic()+40
                    while any(t.read8(sy[n]) for n in ('RuntimeWriteState','RuntimeSaveRequested')):
                        assert time.monotonic()<deadline,'runtime save did not finish'
                        time.sleep(.2)
                    row['runtime_unsaved_seconds']=t.read32(sy['RuntimeUnsavedSeconds'])
                    assert row['runtime_unsaved_seconds']==0
                    row['runtime_before_reset']=values(t,sy)
                    row['runtime_sequence']=t.read32(sy['RuntimeLatestSequence'])
                    row['ambient_offset_restored']=words(t,sy,1586,1)[0]
                    assert row['ambient_offset_restored']==q['ambient_offsets_before'][name[-1]]
                result['boards'].append(row);save()
        # All cumulative save requests have completed and all loads are stopped.
        # Reset uses normal boot EEPROM restore; this is not a real power cut.
        for name,uid,target in targets:
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                 options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
                ss.target.reset()
            print('STOPPED SOFTWARE RESET',name,flush=True)
        time.sleep(20)
        for row,(name,uid,target) in zip(result['boards'],targets):
            if name=='330':continue
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                 options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
                sy=d.symbols(IMAGES['316'].with_suffix('.axf'));t=ss.target
                row['runtime_after_reset']=values(t,sy)
                assert row['runtime_after_reset']==row['runtime_before_reset']
                row['gpio_after_reset']=gpio(t);assert not any(row['gpio_after_reset'][:6])
                save()
        c=d.client()
        try:
            end=time.monotonic()+60
            while True:
                v={a+i:x for a,n in [(119,1),(398,1),(709,2),(861,1),(1298,3),(1345,1),(2602,8),(2670,4),(2876,8),(2622,18)]
                   for i,x in enumerate(c.read_holding_registers(1,a,n))}
                matches=True
                for row in result['boards'][:2]:
                    u=int(row['board'][-1]);expected=row['runtime_after_reset']
                    for n,b in [('compressors',2602),('fans',2876)]:
                        got=[(v[b+(u-1)*4+i*2]<<16)|v[b+(u-1)*4+i*2+1] for i in (0,1)]
                        matches &= got==expected[n]
                if matches:break
                assert time.monotonic()<end,('monitor cache did not settle',v)
                time.sleep(1)
            result['final_modbus']=v
            assert [v[a] for a in (119,398,709,710,861,1299,1300,1345)]==[0]*8
            assert v[1298]==300
            assert [v[a] for a in range(2622,2640)]==[330,10,89,2026,12,2]+[316,12,62,2026,12,2]*2
        finally:c.close()
        result.update(passed=True,finished=d.now());save()
        print('INDEPENDENT RESTORE, SAVED COUNTERS, RESET AND MODBUS READBACK PASS',flush=True)
    except BaseException:
        result.update(error=traceback.format_exc(),finished=d.now());save();raise


if __name__=='__main__':main()
