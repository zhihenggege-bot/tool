"""Read-only verification after current-configuration normal shutdown."""
import json
import time
from pathlib import Path
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from deploy_fan_clock_v1261_20261202 import BOARDS,gpio
from build_normal_stop_v1070_20261119 import inventory
from board_current_cool_heat_20261202 import Bench

R=Path(__file__).resolve().parents[1]
DAY=R/'测试证据/当前配置冷热全流程_20261202'


def main():
    source=max(DAY.glob('板测_*.json'))
    q=json.loads(source.read_text('utf8'))
    assert q.get('finished') and q.get('restored'),'Do not attach while runner is active'
    # The runner's success means completion/restoration, not all functionality
    # accepted. Preserve that original result, then record the independently
    # confirmed failures instead of leaving a misleading aggregate PASS.
    q.setdefault('runner_sequence_original_passed',q.get('passed'))
    q['execution_completed']=bool(q.get('sequence_completed') and q.get('restored'))
    q['passed']=False
    q['acceptance_status']='not_passed_confirmed_F01_F02_F03_unfixed'
    q['findings_evidence']=['已确认异常_双定频风机交接.md','已确认异常_119台数回跳.md','已确认异常_四通阀启动秒数.md']
    source.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    result=dict(started=d.now(),readonly=True,source=source.name,boards=[],passed=False)
    current=inventory()
    with ExitStack() as stack:
        c=d.client();stack.callback(c.close)
        result['modbus']={str(a):c.read_holding_registers(1,a,n) for a,n in [
            (398,1),(709,2),(861,1),(894,1),(1298,3),(1345,5),(2622,18),(1555,2),(1625,2)]}
        z=result['modbus']
        assert z['398']==z['709'][:1]==[0] and z['1298']==[300,0,0],z
        assert z['2622']==[330,10,88,2026,12,2]+[316,12,61,2026,12,2]*2,z
        for name,uid,target in [('330','50FF73067289515145451367','stm32f407ze')]+BOARDS:
            kind='330' if name=='330' else '316'
            image=R/('.codex-tmp/optional_ntc_v1088_20261202/PRODUCTION/PSC330_V10.88_PRODUCTION.axf'
                     if kind=='330' else '.codex-tmp/fan_clock_v1261_20261202/PRODUCTION/PSC316_V12.61_PRODUCTION.axf')
            sy=d.symbols(image)
            manifest=json.loads((image.parent/'manifest.json').read_text('utf8'))
            assert all(current.get(n)==h for n,h in manifest['source_inventory'].items() if n.startswith('PSC'+kind))
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}))
            t=ss.target
            actual=Bench.words(t,sy['Parameter']+2,499)
            original=q['settings_all_before'][name]
            differences={str(i+1):[a,b] for i,(a,b) in enumerate(zip(original,actual)) if a!=b}
            dynamic={1,107,115,118,119,166,167,259,373} if kind=='330' else {1,150,151,163,164}
            unexpected={a:v for a,v in differences.items() if int(a) not in dynamic}
            row=dict(board=name,source_matches=True,settings_differences=differences,
                     unexpected_settings_differences=unexpected,flash_verified_bytes=d.verify(t,image.with_suffix('.hex')))
            assert not unexpected,(name,unexpected)
            addresses=[int(a) for a in {str(e['address']) for e in q['writes']} if 0<int(a)<500] if kind=='330' else [493]
            deadline=time.monotonic()+130
            while True:
                mismatch={str(a):[t.read16(sy['Parameter']+a*2),t.read16(sy['Old_Parameter']+a*2)]
                          for a in addresses if t.read16(sy['Parameter']+a*2)!=t.read16(sy['Old_Parameter']+a*2)}
                if not mismatch:break
                assert time.monotonic()<deadline,(name,'restored settings save shadow not settled',mismatch)
                print('SAVE SHADOW CHECK',name,mismatch,flush=True);time.sleep(.5)
            row['restored_parameter_shadow_matches']=True
            if kind=='330':
                row['output']=list(Bench.mem(t,sy['output'],24))
                row['parameter_max119']=t.read16(sy['Parameter_max']+119*2)
                row['old_parameter119']=t.read16(sy['Old_Parameter']+119*2)
                assert not row['output'][3],'indoor supply fan still on'
            else:
                row['gpio']=gpio(t);assert not any(row['gpio'][:6]),row
                row['offsets']=Bench.words(t,sy['Parameter']+1586*2,8)
                unit=str(actual[196]);original_offsets=q['before']['outdoor'][unit]['p']
                assert row['offsets'][0]==original_offsets['1586'],row
                row['faults600_627']=Bench.words(t,sy['Parameter']+600*2,28)
            result['boards'].append(row)
    result.update(passed=True,finished=d.now())
    (DAY/'最终独立恢复核对.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
