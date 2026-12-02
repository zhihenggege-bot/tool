"""Safety review reproductions against current production ARM images; no hardware."""
from pathlib import Path
import hashlib
import json
import struct
from test_defrost_lifecycle_arm import Firmware, ROOT
from test_eev_start_hold_arm_20261118 import Rig
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0

DEST = ROOT / '测试证据/直膨压机安全代码审查_20261130'
PKG = ROOT / '.codex-tmp/defrost_clock_v1259_20261130/PRODUCTION'
IMAGES = {b: PKG / f'PSC{b}_V{v}_PRODUCTION.axf' for b, v in [('330', '10.83'), ('316', '12.59')]}


def signed(v):
    return v - 65536 if v >= 32768 else v


def defaults(f):
    address, size = f.symbols['Parameter_def']
    f.uc.mem_write(f.symbols['Parameter'][0], bytes(f.uc.mem_read(address, size)))
    f.var('Systick_1ms', 100000)


def ntc_matrix():
    rows = []
    for board in ('316', '330'):
        f = Firmware(IMAGES[board]); defaults(f)
        table = struct.unpack('<201f', bytes(f.uc.mem_read(f.symbols['NTCtable'][0], 804)))
        n = 8 if board == '316' else 12
        f.p(236, 0) if board == '330' else None
        for temperature in (25, 100, 110, 120, 125, 127, 128, 130, 135, 140, 145, 149):
            resistance = table[temperature+50]
            voltage = 2.048*resistance/(5.1+resistance)
            adc = round(voltage/0.0000625)
            for ch in range(n):
                f.var('NTC_AD', adc, ch, 2)
            f.call('Get_temp16')
            ch = 3 if board == '316' else 4
            rows.append(dict(board=board, channel=ch, intended_celsius=temperature, raw_adc=adc,
                             reported_celsius=signed(f.var('NTC', index=ch, width=2))/10,
                             sensor_fault=f.var('SensorStatus', index=ch+(6 if board == '316' else 5), width=1)))
    return rows


def exhaust_chain():
    rows=[]
    for comp in (0,1):
        f=Firmware(IMAGES['316']); defaults(f)
        f.var('BoardAddressSet',1); f.p(80,1); f.p(107,2)
        f.var('Comp',1,comp,1); f.var('output',1,comp,1)
        table=struct.unpack('<201f',bytes(f.uc.mem_read(f.symbols['NTCtable'][0],804)))
        trace=[]
        for temp in (120,135):
            for ch in range(8):
                resistance=table[(temp if ch==3+comp else 25)+50]
                adc=round((2.048*resistance/(5.1+resistance))/0.0000625)
                f.var('NTC_AD',adc,ch,2)
            f.call('Get_temp16'); f.call('System_Real')
            f.var('uc100ms',1)
            for _ in range(60):
                f.call('UnitTempErr')
            before=f.p(602+comp)
            f.call('ErrorProcess')
            trace.append(dict(intended_celsius=temp, reported_celsius=signed(f.p(1433+comp))/10,
                              exhaust_high_alarm=before, probe_fault=f.p(615+comp),
                              comp_fault=f.p(800+comp), comp_command=f.var('Comp',index=comp,width=1)))
        rows.append(dict(comp=comp+1,trace=trace))
    return rows


def defrost_short_stop():
    rows=[]
    for comp in (0,1):
        for stop_seconds in (0,5,35,119,120,180):
            f=Firmware(IMAGES['316']); defaults(f)
            f.var('BoardAddressSet',1)
            for addr,value in {1:1,80:1,99:1,107:2,182:150,183:20,184:2,
                               185:5,186:-20,187:100,188:15,189:15,190:400,
                               191:2,192:3,1422:50}.items():f.p(addr,value)
            for c in (0,1):
                f.var('output',int(c!=comp),c,1)
                f.var('Comp',int(c!=comp),c,1)
                f.var('CompStopTime',stop_seconds if c==comp else 0,c,4)
                f.var('FinTemp',0,c,2)
            f.field(True,1,'DefrostSignal',comp,1)
            f.call('DefrostProcess')
            f.var('Systick_1ms',130000)
            f.call('DefrostProcess')
            rows.append(dict(comp=comp+1,stop_counter_seconds=stop_seconds,
                             configured_min_stop_seconds=f.p(42),
                             comp_start_command=f.var('Comp',index=comp,width=1),
                             defrost_state=f.var('PSC316DefrostState')))
    return rows


def indoor_no_airflow():
    rows=[]
    for case in ('healthy_DO','DA7_conflict','manual_zero','fan_not_fitted'):
        f=Firmware(IMAGES['330']); defaults(f)
        f.var('BoardAddressSet',0)
        for addr,value in {1:0,30:0,214:2,236:0,700:4,709:1,329:1,330:0,331:0,
                           335:0,336:0,337:0,338:0,386:0,134:50,1319:0}.items():f.p(addr,value)
        if case=='DA7_conflict':f.p(329,3);f.p(336,2)
        elif case=='manual_zero':f.p(329,2);f.p(134,0)
        elif case=='fan_not_fitted':f.p(329,0)
        f.call('IndoorNormalizeWorkMode')
        for elapsed in range(0,181):
            f.var('Systick_1ms',100000+elapsed*1000)
            f.call('SysBoardAction')
            if f.p(709)==2:break
        f.call('SysDataPross')
        f.call('IndoorEnforceConfiguredOutputDisable')
        f.var('PSC316SetValid',1,0,1)
        for ch in range(2):
            f.p(250+ch,1)
            f.var('CompMinStopCount',1000,2+ch,4)
        f.p(707,1)
        f.call('CompAction')
        rows.append(dict(case=case,step=f.p(709),supply_DO=f.var('output',index=3,width=1),
                         supply_AO=f.var('DA',index=7,width=2),config_conflict=f.p(940),
                         comp_commands=[f.field(True,1,'CompControl',c) for c in range(2)]))
    return rows


def invalid_pressure_input():
    rows=[]
    for comp in (0,1):
        f=Firmware(IMAGES['316']); defaults(f)
        f.var('BoardAddressSet',1); f.p(165,0);f.call('System_Real')
        ch=2+comp; cfg=302+ch*12
        for addr,value in {cfg:1,cfg+1:1,cfg+2:400,cfg+3:2000,cfg+4:0,
                           cfg+5:2000,cfg+8:0,cfg+9:500,350:12643,351:0x3162,
                           80:1,200:1,1:1}.items():f.p(addr,value)
        for c in range(4):f.var('AI',1000,c,2)
        f.var('AI',450,ch,2)
        f.var('AI',100,11+comp,2)
        for c in range(14):f.var('SensorStatus',0,c,1)
        f.var('Comp',1,comp,1);f.var('output',1,comp,1)
        f.var('CompRunTime',10000,comp,4);f.var('EnableCheckLow',1,comp,4)
        f.call('System_Real')
        f.var('uc100ms',1)
        for _ in range(120):
            f.call('Temp_Real');f.call('SensorErrAction');f.call('CompErrAction')
        f.call('ErrorProcess')
        rows.append(dict(comp=comp+1,channel_enabled=f.p(cfg),raw_001mA=f.var('AI',index=ch,width=2),
                         configured_fault_below_001mA=f.p(cfg+9),pressure_kpa=f.p(1444+comp*2),
                         adc_sensor_fault=f.var('SensorStatus',index=ch,width=1),probe_alarm=f.p(610+comp),
                         low_pressure_alarm=f.p(600+comp),comp_fault=f.p(800+comp),
                         eev_accepts_sensor=f.call('EEVSpecSensorValid',comp),
                         derived_evap_celsius=signed(f.p(527+comp))/10))
    return rows


def exhaust_wrong_sensor():
    rows=[]
    for comp in (0,1):
        for failed in ('none','fin','exhaust'):
            f=Firmware(IMAGES['316']);defaults(f)
            f.var('BoardAddressSet',1); f.p(80,1);f.p(107,2);f.p(1433+comp,1200)
            if failed!='none':f.var('SensorStatus',1,(7 if failed=='fin' else 9)+comp,1)
            f.var('uc100ms',1)
            for _ in range(30):f.call('UnitTempErr')
            rows.append(dict(comp=comp+1,failed_sensor=failed,exhaust_celsius=120,
                             elapsed_test_seconds=3,high_temperature_alarm=f.p(602+comp)))
    return rows


def eev_low_superheat_hold():
    rows=[]
    for board in ('316','330'):
        r=Rig(board,IMAGES[board]);f=r.f
        r.reset(0,delay=90,current=200)
        if board=='316':f.p(1437,-50);f.p(527,50)
        else:f.field(False,1,'BII',0,-50);f.field(False,1,'BII',2,50)
        r.call()
        targets=[]
        for _ in range(60):targets.append(r.call(seconds=1,pid_tick=10))
        rows.append(dict(board=board,superheat_celsius=-5,initial_hold_seconds=90,
                         observed_seconds=60,all_targets_200=all(x==200 for x in targets),
                         hold_phase=r.phase(),hold_elapsed=f.read(r.count)))
    return rows


def defrost_stop_timeline():
    rows=[]
    for comp in (0,1):
        f=Firmware(IMAGES['316']);defaults(f)
        f.var('BoardAddressSet',1)
        for addr,value in {1:1,80:1,99:1,107:2,166:1,182:150,183:20,
                           184:2,185:5,186:-20,187:100,188:15,189:15,190:400,
                           191:2,192:3,1422:50,1444:500,1446:500}.items():f.p(addr,value)
        for c in (0,1):
            f.var('output',int(c!=comp),c,1);f.var('Comp',int(c!=comp),c,1)
            f.var('CompStopTime',5 if c==comp else 0,c,4)
            f.var('FinTemp',0,c,2)
            f.p(1400+3*c,int(c!=comp))
        f.field(True,1,'DefrostSignal',1-comp,1)
        trace=[]
        for ms in range(0,31001,100):
            f.var('Systick_1ms',100000+ms)
            f.var('uc1s',int(ms>0 and ms%1000==0));f.var('uc100ms',1)
            f.call('ModuleAction');f.call('DefrostProcess');f.call('ErrorCheck');f.call('IoOutAction')
            if ms in (0,29000,29900,30000) or f.var('output',index=comp,width=1):
                trace.append(dict(ms_since_defrost=ms,stop_counter_seconds=f.var('CompStopTime',index=comp,width=4),
                                  comp_DO=f.var('output',index=comp,width=1),fault=f.p(800+comp)))
            if f.var('output',index=comp,width=1):break
        rows.append(dict(comp=comp+1,minimum_stop_seconds=f.p(42),trace=trace))
    return rows


def positive_controls():
    rows=[]
    for stop in (35,119,120):
        f=Firmware(IMAGES['316']);defaults(f);f.var('BoardAddressSet',1)
        for a,v in {1:0,80:1,107:2,165:0,166:1,42:120,45:0,1400:1,872:1}.items():f.p(a,v)
        f.var('output',1,2,1);f.var('CompStopTime',stop,0,4)
        f.call('ModuleCompAction')
        f.var('Systick_1ms',102000);f.call('ModuleCompAction')
        actual=f.var('Comp',index=0,width=1)
        assert actual==int(stop>=120),(stop,actual)
        rows.append(dict(case='normal_start_minimum_off',stop_seconds=stop,command=actual,passed=True))
    for case in ('HP_switch','LP_analog','communication','emergency'):
        f=Firmware(IMAGES['316']);defaults(f);f.var('BoardAddressSet',1)
        for a,v in {1:0,80:1,99:1,107:2,165:0,166:1,872:1,1444:500,1446:500}.items():f.p(a,v)
        for c in range(2):
            f.var('Comp',1,c,1);f.var('output',1,c,1)
        f.var('uc100ms',1)
        if case=='HP_switch':
            f.var('X_00',1);f.call('CompErrAction')
        elif case=='LP_analog':
            f.p(1444,0);f.var('CompRunTime',10000,0,4);f.var('EnableCheckLow',1,0,4)
            for _ in range(50):f.call('CompErrAction')
        elif case=='communication':f.p(624,1)
        else:f.p(1406,1)
        f.call('ErrorProcess');f.call('IoOutAction')
        actual=[f.var('output',index=c,width=1) for c in range(2)]
        expected=[0,1] if case in ('HP_switch','LP_analog') else [0,0]
        assert actual==expected,(case,actual,expected)
        rows.append(dict(case=case,comp_DO=actual,passed=True))
    for board in ('316','330'):
        r=Rig(board,IMAGES[board]);f=r.f;r.reset(0,current=200)
        f.p(258 if board=='330' else 207,10)
        f.var('Systick_1ms',100000)
        f.call('EEVPreopenUpdate',0,1,0,200,200)
        timeline=[]
        for ms in (0,9999,10000):
            f.var('Systick_1ms',100000+ms);f.call('EEVPreopenUpdate',0,1,0,200,200)
            ready=f.var('EEVPreopenReadyFlag',index=0,width=1)
            assert ready==int(ms>=10000),(board,ms,ready)
            timeline.append(dict(ms=ms,ready=ready))
        rows.append(dict(case='EEV_arrived_wait',board=board,timeline=timeline,passed=True))
    return rows


def indoor_fan_conflict_frame():
    rows=[]
    for conflict in (False,True):
        f=Firmware(IMAGES['330']);defaults(f);f.var('BoardAddressSet',0)
        for a,v in {1:0,214:2,236:0,709:2,329:3 if conflict else 1,336:2 if conflict else 0,
                    386:0,1319:0,250:1,251:1}.items():f.p(a,v)
        f.call('IndoorNormalizeWorkMode');f.call('IndoorFanValveOutputs')
        f.var('PSC316SetValid',1,0,1)
        f.field(True,1,'CompControl',0,1);f.field(False,1,'CompStatus',0,2)
        for name in ('PSC316UnitLastRespTick','PSC316NormalStatusAt','PSC316NormalAmbientAt','PSC316NormalWaitAt'):
            f.var(name,100000,0,4)
        stubs={f.symbols[n][0]&~1:v for n,v in {'PSC316BusMaySend':1,'UART5Init':0,'StartUart5SendData':0}.items()}
        def hook(uc,addr,size,data):
            if addr in stubs:
                uc.reg_write(UC_ARM_REG_R0,stubs[addr]);uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))
        f.uc.hook_add(UC_HOOK_CODE,hook)
        captured=None
        for i in range(160):
            f.call('ModuleSendData')
            n=f.var('ucUart5SendLen')
            buf=bytes(f.uc.mem_read(f.symbols['ucUart5Buff'][0],min(n,250)))
            if len(buf)>=9 and buf[:2]==b'\x01\x10' and int.from_bytes(buf[2:4],'big')==1400:
                captured=buf;break
        assert captured is not None,'No normal control frame captured'
        words=[int.from_bytes(captured[i:i+2],'big') for i in range(7,len(captured)-2,2)]
        assert words[0]==1,(conflict,words)
        rows.append(dict(case='DA7_conflict' if conflict else 'healthy',hand_debug=f.p(1300),
                         supply_DO=f.var('output',index=3,width=1),supply_AO=f.var('DA',index=7,width=2),
                         conflict_word=f.p(940),already_running_feedback=True,
                         outgoing_frame_hex=captured.hex(' '),comp1_on_word=words[0],hardware_access=False))
    return rows


def validate_reproductions(result):
    for row in result['ntc_matrix']:
        t=row['intended_celsius']
        expected=t-256 if t>=128 else t
        assert abs(row['reported_celsius']-expected)<0.2 and row['sensor_fault']==0,row
    for row in result['exhaust_chain']:
        assert [x['exhaust_high_alarm'] for x in row['trace']]==[1,0],row
        assert [x['comp_fault'] for x in row['trace']]==[1,0],row
    for row in result['defrost_stop_timeline']:
        assert row['trace'][-1]['comp_DO']==1 and row['trace'][-1]['stop_counter_seconds']==35,row
    for row in result['indoor_no_airflow']:
        assert row['step']==2 and row['comp_commands']==[1,0],row
    for row in result['invalid_pressure_input']:
        assert row['pressure_kpa']==9999 and row['eev_accepts_sensor']==1 and row['comp_fault']==0,row
    for row in result['exhaust_wrong_sensor']:
        assert row['high_temperature_alarm']==int(row['failed_sensor']!='fin'),row
    assert all(row['all_targets_200'] for row in result['eev_low_superheat_hold'])
    return 'Recorded unsafe behaviors reproduced; this is NOT a safety acceptance pass.'


def main():
    DEST.mkdir(exist_ok=True)
    result = dict(actual_ARM_execution=True, hardware_access=False,
                  images={b: dict(path=str(p.relative_to(ROOT)), sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for b,p in IMAGES.items()},
                  ntc_matrix=ntc_matrix(), exhaust_chain=exhaust_chain(),
                  defrost_short_stop=defrost_short_stop(), indoor_no_airflow=indoor_no_airflow(),
                  invalid_pressure_input=invalid_pressure_input(),exhaust_wrong_sensor=exhaust_wrong_sensor(),
                  eev_low_superheat_hold=eev_low_superheat_hold(),defrost_stop_timeline=defrost_stop_timeline(),
                  positive_controls=positive_controls(),indoor_fan_conflict_frame=indoor_fan_conflict_frame())
    result['reproduction_validation']=validate_reproductions(result)
    (DEST / '当前正式ARM安全复现.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps({k:v for k,v in result.items() if k in ('images','positive_controls','indoor_fan_conflict_frame','reproduction_validation')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
