"""Replay captured restore ordering in exact ARM; retain original failing check."""
import json
import struct
from test_defrost_lifecycle_arm import Firmware
from board_s01_cool_heat_repeat_20261203 import DAY
from build_s01_ntc_20261203 import OUT


def main():
    source=max(DAY.glob('板测_*.json'));q=json.loads(source.read_text('utf8'))
    raw=[json.loads(s) for s in source.with_suffix('.jsonl').read_text('utf8').splitlines()]
    alarm=[z for z in raw if z['indoor']['p']['861']]
    result=dict(scope='Board trace plus exact current ARM replay; no hardware writes',checks={},samples=[],passed=False)
    ck=result['checks']
    ck['only_during_fully_stopped_parameter_restore']=bool(alarm) and all(z['phase']=='original inputs and configuration restored' and
        z['indoor']['p']['709']==z['indoor']['p']['710']==0 and all(not any(v['gpio'][:6]) for v in z['outdoor'].values()) for z in alarm)
    ck['all_four_normal_rounds_alarm_free']=all(z['indoor']['p']['861']==z['indoor']['p']['710']==0 for z in raw
        if z['phase']!='original inputs and configuration restored')
    ck['alarm_auto_cleared_after_mode_delivery']=raw[-1]['indoor']['p']['861']==0
    for z in alarm:
        detail=dict(at=z['at'],outdoor={})
        statuses=[]
        for unit,v in z['outdoor'].items():
            f=Firmware(OUT/'PRODUCTION/PSC316_V12.63_PRODUCTION.axf')
            settings=q['settings_all_before']['外机'+unit]
            f.uc.mem_write(f.symbols['Parameter'][0]+2,struct.pack('<499H',*settings))
            for a,value in v['p'].items():f.p(int(a),value)
            f.p(1298,300);f.var('Systick_1ms',v['tick'])
            # Initialize function-local previous configuration before restoring
            # the board's already-qualified histories; boot would reset them.
            f.call('AmbientProtectAction')
            for name in ('AmbientPermitTick','AmbientPermitTiming'):
                f.uc.mem_write(f.symbols[name][0],bytes(v['symbols'][name]))
            f.call('AmbientProtectAction');f.call('PublishOutdoorFaultStatus')
            status=f.p(1501);statuses.append(status)
            detail['outdoor'][unit]=dict(captured_mode=v['p']['1'],temperature=v['p']['1422'],
                configured_RWS=v['p']['171'],captured_lock=v['ambient_lock'],captured_wait=v['ambient_wait'],
                replay_lock=f.var('AmbientLockout'),replay_wait=f.var('AmbientWaitActive'),replay_status=status)
            assert f.var('AmbientLockout')==v['ambient_lock'] and f.var('AmbientWaitActive')==v['ambient_wait']
        fi=Firmware(OUT/'PRODUCTION/PSC330_V10.90_PRODUCTION.axf')
        fi.uc.mem_write(fi.symbols['Parameter'][0]+2,struct.pack('<499H',*q['settings_all_before']['330']))
        for a,v in z['indoor']['p'].items():fi.p(int(a),v)
        fi.p(214,3);fi.p(250,1);fi.p(251,1);fi.p(252,1);fi.p(253,1);fi.p(737,1)
        fi.p(2598,statuses[0]);fi.p(2599,statuses[1])
        detail['replayed_alarm_active']=fi.call('OutdoorAmbientAlarmActive')
        assert detail['replayed_alarm_active']==1
        fi.p(2598,0);fi.p(2599,0)
        detail['replayed_alarm_after_cooling_status_clears']=fi.call('OutdoorAmbientAlarmActive')
        assert detail['replayed_alarm_after_cooling_status_clears']==0
        result['samples'].append(detail)
    ck['captured_lock_wait_reproduced_by_current_ARM']=bool(result['samples'])
    ck['not_a300s_qualification_wait_alarm']=all(any(v['captured_mode']==1 and v['temperature']>=v['configured_RWS'] and
        v['captured_lock']==1 and v['captured_wait']==0 for v in z['outdoor'].values()) for z in result['samples'])
    result['cause']='恢复脚本先将两台环温偏移复原为18.7/19.0℃，再切330至制冷；316收到模式广播前仍为制热，已停压机且温度不低于RWS18℃，产生真实环境禁止而非许可等待。330收到制冷许可反馈后Y05自行解除。'
    result['conclusion']='本次恢复操作制造的短时超出制热启动环温条件；四轮运行未报警。记录该脉冲，不修改固件，也不把原始全程零报警判据改成通过。'
    result['passed']=all(ck.values());assert result['passed'],ck
    (DAY/'恢复期间Y05原因ARM与原始记录对照.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    a_path=DAY/'独立验证分析.json';a=json.loads(a_path.read_text('utf8'))
    original=DAY/'独立验证分析_含恢复阶段原始失败.json'
    if not original.exists():original.write_text(json.dumps(a,ensure_ascii=False,indent=2),'utf8')
    a['normal_rounds_operational_checks']={k:v for k,v in a['checks'].items() if k!='no_aggregate_alarm_or_protective_stop'}
    a['normal_rounds_operational_checks']['all_four_normal_rounds_alarm_free']=ck['all_four_normal_rounds_alarm_free']
    a['normal_rounds_operational_passed']=all(a['normal_rounds_operational_checks'].values())
    a['restore_alarm_cause_verified']=True
    a['restore_alarm_evidence']='恢复期间Y05原因ARM与原始记录对照.json'
    a_path.write_text(json.dumps(a,ensure_ascii=False,indent=2),'utf8')
    print('RESTORE ALARM REPLAY VERIFIED; ORIGINAL ALL-CAPTURE ALARM-FREE CHECK RETAINED FALSE',flush=True)


if __name__=='__main__':main()
