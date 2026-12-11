"""Two additional read-only reviews using current PRODUCTION ARM code and RAM.

Never connects to physical boards. Findings are observations, not acceptance passes.
"""
import argparse
import hashlib
import json
import struct
from pathlib import Path
from audit_dx_safety_arm_20261130 import ROOT, DEST, IMAGES, Firmware, defaults, signed
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_PC, UC_ARM_REG_LR


def board(b):
    f=Firmware(IMAGES[b]);defaults(f);f.var('BoardAddressSet',int(b=='316'))
    return f


def round1():
    import test_cooling_ambient_v1256_arm_20261123 as ambient
    import test_pressure_by_type_arm_20261125 as pressure
    import test_di_faults_v1076_arm_20261124 as di
    ambient_original=ambient.fixture
    ambient.fixture=lambda kind=0,lws=220,mode=0,image=IMAGES['316']: ambient_original(kind,lws,mode,image)
    ambient.boundaries()
    pressure_original=pressure.fixture
    pressure.NEW=IMAGES['316'];pressure.INDOOR=IMAGES['330']
    pressure.fixture=lambda kind=0,image=IMAGES['316']: pressure_original(kind,image)
    pressure.sensor_matrix();pressure.switches_and_temperatures()
    di_rows=[]
    for ch,pol,var,addr in di.DI:
        for polarity in (0,1):
            f=di.board(image=IMAGES['330']);f.p(pol,polarity);f.var('uc100ms',1)
            f.var('input',polarity,ch,1)
            for _ in range(31):f.call('DI_Points_Process');f.call('BoardErrAction')
            actual=f.p(addr)
            assert actual==1,(ch,polarity,addr,actual)
            di_rows.append(dict(channel=ch,polarity=polarity,fault_address=addr,actual=actual,passed=True))
    # Sweep actual table-derived ADC values, including physical input quantization.
    thermal=[]
    for b in ('316','330'):
        f=board(b);table=struct.unpack('<201f',bytes(f.uc.mem_read(f.symbols['NTCtable'][0],804)))
        ch=3 if b=='316' else 4
        for t in range(-49,150):
            r=table[t+50];adc=round((2.048*r/(5.1+r))/0.0000625)
            for c in range(8 if b=='316' else 12):f.var('NTC_AD',adc,c,2)
            f.call('Get_temp16')
            value=signed(f.var('NTC',index=ch,width=2))/10
            thermal.append(dict(board=b,intended_celsius=t,ADC=adc,actual_celsius=value,
                                sensor_fault=f.var('SensorStatus',index=ch+(6 if b=='316' else 5),width=1)))
    return dict(ambient_checks=ambient.CHECKS,pressure_and_sensor_checks=pressure.checks,
                indoor_DI_polarity=di_rows,thermal_sweep=thermal,
                note='Temperature sweep deliberately retains the known high-temperature failures.')


def outdoor_fixture(running=(1,1),ambient=50):
    f=board('316')
    for a,v in {1:1,80:1,99:1,107:2,165:0,166:1,182:150,183:20,184:2,
                185:5,186:-20,187:100,188:15,189:15,190:400,191:2,192:3,
                1422:ambient,1444:500,1446:500}.items():f.p(a,v)
    for i,v in enumerate(running):
        f.var('output',v,i,1);f.var('Comp',v,i,1);f.var('CompRunTime',2000,i,4)
        f.var('DefGapCount',5000,i,4);f.var('FinTemp',100,i,2)
    return f


def enter(f,t=100000):
    f.p(1409,1);f.p(1410,1);f.var('Systick_1ms',t);f.call('DefrostProcess')
    assert f.var('PSC316DefrostState')==1


def defrost_fault_combinations():
    rows=[]
    for running in ((1,1),(1,0),(0,1)):
        for c in (0,1):
            for cause in ('HP','sensor','disable','unit_disable','emergency','communication'):
                f=outdoor_fixture(running);enter(f)
                f.var('Systick_1ms',130001);f.var('uc100ms',1)
                if cause=='HP':f.var('X_00' if c==0 else 'X_02',1)
                elif cause=='sensor':
                    f.var('SensorStatus',1,9+c,1)
                    for _ in range(50):f.call('SensorErrAction')
                    f.call('ErrorProcess')
                elif cause=='disable':f.p(152+c,1)
                elif cause=='unit_disable':f.p(167,1)
                elif cause=='emergency':f.p(1406,1)
                else:f.var('ucUart5ReceError',1);f.call('CompErrAction');f.call('ErrorProcess')
                f.call('DefrostProcess');f.call('ErrorCheck');f.call('IoOutAction')
                do=[f.var('output',index=i,width=1) for i in (0,1)]
                must_all=cause in ('unit_disable','emergency','communication')
                assert (do==[0,0] if must_all else do[c]==0),(running,c,cause,do)
                rows.append(dict(initial_running=running,system=c+1,cause=cause,comp_DO=do,
                                 state=f.var('PSC316DefrostState'),passed=True))
    return rows


def asymmetric_defrost():
    """Explicit asymmetric communication scenario; no physical timing claim."""
    indoor=board('330');indoor.p(214,3);indoor.p(236,1);indoor.p(709,2)
    a=outdoor_fixture();b=outdoor_fixture();enter(a)
    indoor.field(False,1,'CanDefrost',0,8);indoor.field(False,1,'CompStatus',0,4)
    indoor.field(False,2,'CanDefrost',0,1)
    indoor.call('PSC316UpdateDefrostOwner')
    trace=[dict(at_ms=100000,owner=indoor.var('PSC316DefrostOwner'),
                permits=[indoor.field(True,u,'DefrostSignal') for u in (1,2)],
                outdoor_states=[a.var('PSC316DefrostState'),b.var('PSC316DefrostState')])]
    indoor.var('Systick_1ms',103001);indoor.var('UnitCommErr',1,1,2)
    indoor.call('PSC316UpdateDefrostOwner')
    # Unit1 has no new command and its own communication fault is not yet asserted.
    a.var('Systick_1ms',103001);a.call('DefrostProcess');a.call('ErrorCheck');a.call('IoOutAction')
    b.p(1409,indoor.field(True,2,'DefrostSignal'));b.p(1410,1)
    b.var('Systick_1ms',103001);b.call('DefrostProcess');b.call('ErrorCheck');b.call('IoOutAction')
    trace.append(dict(at_ms=103001,owner=indoor.var('PSC316DefrostOwner'),
                      permits=[indoor.field(True,u,'DefrostSignal') for u in (1,2)],
                      outdoor_states=[a.var('PSC316DefrostState'),b.var('PSC316DefrostState')],
                      outdoor_comp_DO=[[f.var('output',index=c,width=1) for c in (0,1)] for f in (a,b)],
                      unit1_local_comm_fault=a.p(624)))
    assert trace[-1]['outdoor_states']==[1,1],trace
    # Revoking the permit itself does not abort an already granted cycle.
    a.p(1409,0);a.var('Systick_1ms',103002);a.call('DefrostProcess')
    trace.append(dict(at_ms=103002,unit1_received_permit=0,unit1_state=a.var('PSC316DefrostState')))
    assert trace[-1]['unit1_state']==1
    return dict(scenario='330 marks unit1 offline while316 unit1 has not reached its own link-loss protection; unit2 requests defrost',
                trace=trace,conclusion='Two ARM outdoor state machines remain active in defrost after owner reassignment.',
                limitation='Explicit RAM communication-state injection; actual bus loss/timeout timing requires online validation.')


def manual_eev_transition():
    """Prove receiver behavior separately from330 cancellation mechanism."""
    rows=[]
    for c in (0,1):
        f=outdoor_fixture();f.p(200,1)
        f.var('uc1s',1)
        for _ in range(25):f.call('EEV_Action',c)
        f.p(809+c,200);f.p(805+c,200);f.p(155+2*c,500);f.p(156+2*c,1)
        f.var('uc1s',0);f.call('EEV_Action',c)
        rows.append(dict(board='316',system=c+1,hand_debug=f.p(1300),comp_DO=f.var('output',index=c,width=1),
                         manual_enable=f.p(156+2*c),target=f.p(805+c),scope='Receiver local action;330 normally cancels manual enable when SysStep leaves0'))
        assert rows[-1]['hand_debug']==0 and rows[-1]['comp_DO']==1 and rows[-1]['target']==500
    return rows


def indoor_ai_invalid():
    rows=[]
    for ch in (1,3):
        f=board('330');f.p(214,2);f.p(236,0);f.p(709,2);f.p(329,3);f.p(334,1);f.p(248,1);f.p(125,1)
        f.p(365,1);f.var('IndoorAiCfgLoaded',1)
        # Execute real acquisition first, instead of assuming hardware status0.
        for c in range(5):f.p(459+c,0)
        for c in range(f.symbols['ADC_Val'][1]//2):
            f.var('ADC_Val',1676,c,2)
            for j in range(10):f.write(f.symbols['ADC_Val_Filter'][0]+20*c+2*j,1676,2)
        f.var('uc10ms',1);f.var('ADNum',9);f.call('ADProcess')
        raw=f.var('AI',index=ch,width=2)
        acquired_fault=f.var('SensorStatus',index=ch,width=1)
        # Actual acquisition returns0.01V; configure fault below5V, inject4.5V.
        cfg=1229+12*ch
        for a,v in {cfg:1,cfg+1:0,cfg+2:0,cfg+3:100,cfg+4:0,cfg+5:1000,cfg+8:0,cfg+9:50}.items():f.p(a,v)
        f.var('uc100ms',1)
        for c in range(5,17):f.var('AI',250,c,2)
        f.call('System_Real')
        value=f.call('IndoorScaleAiChannel',ch,raw)
        for _ in range(60):f.call('SensorErrAction');f.call('BoardErrAction')
        alarm=619 if ch==1 else 617
        rows.append(dict(channel=ch+1,raw_ADC=1676,raw_001V=raw,acquired_sensor_fault=acquired_fault,fault_below_config_01V=50,
                         scale_result=value,sensor_status=f.var('SensorStatus',index=ch,width=1),
                         alarm_address=alarm,alarm=f.p(alarm),partial_stop=f.var('IndoorSensorPartialStopFlag'),
                         config_invalid_function=f.call('IndoorAiChannelInvalid',ch,raw)))
        assert [rows[-1][k] for k in ('acquired_sensor_fault','scale_result','alarm','partial_stop','config_invalid_function')]==[0,0,0,0,1]
    return rows


def no_supply_heater_outputs():
    rows=[]
    for conflict in (False,True):
        for mode in (2,3,4,5):
            f=board('330')
            for a,v in {1:1,236:1,700:4,709:2,128:mode,329:3 if conflict else 1,
                        336:2 if conflict else 0,386:0,332:0,333:0,127:0,738:0,739:250}.items():f.p(a,v)
            f.call('IndoorNormalizeWorkMode')
            # Follow the relevant main-scan subsequence through final enforcement.
            f.call('HeatControl_UP');f.call('IndoorFanValveOutputs');f.call('ErrorCheck')
            f.call('IndoorEnforceConfiguredOutputDisable');f.call('IoOutAction')
            f.call('IndoorEnforceConfiguredOutputDisable')
            rows.append(dict(conflict=conflict,heat_mode_128=mode,hand_debug=f.p(1300),
                             supply_DO=f.var('output',index=3,width=1),supply_AO=f.var('DA',index=7,width=2),
                             heat_DO=[f.var('output',index=c,width=1) for c in (0,1,2)],
                             heat_AO=f.var('DA',index=0,width=2),configuration_fault_word=f.p(940),
                             system_fault=f.p(710),reheat_demand=f.p(890)))
            assert rows[-1]['hand_debug']==0
            assert rows[-1]['supply_DO']==int(not conflict)
            assert (rows[-1]['heat_AO']==1000 if mode in (2,5) else rows[-1]['heat_DO'][0]==1)
            if conflict:assert rows[-1]['supply_AO']==0 and rows[-1]['configuration_fault_word']==4
    return rows


def evap_and_fault_mapping():
    rows=[]
    displays=(515,516,514,517,520,521,522,523)
    for i in range(8):
        f=board('330')
        for a,v in {1:0,236:0,709:2,214:5,110:1,111:-20,112:50,114:1}.items():f.p(a,v)
        for ch in range(8):f.p(250+ch,1);f.p(displays[ch],100)
        f.p(displays[i],-30);f.var('uc1s',1)
        for _ in range(59):f.call('BoardErrAction')
        before=f.p(640+i);f.call('BoardErrAction');fault=f.p(640+i)
        mapped=f.call('IndoorModuleEvapLowErr',i//2+1,i%2)
        f.p(displays[i],50)
        for _ in range(59):f.call('BoardErrAction')
        before_release=f.p(640+i);f.call('BoardErrAction');after=f.p(640+i)
        assert [before,fault,mapped,before_release,after]==[0,1,1,1,0],(i,before,fault,mapped,before_release,after)
        rows.append(dict(channel=i+1,evap_display=displays[i],protect_word=640+i,
                         input_low_C=-3,threshold_C=-2,confirm_pulses=60,release_C=5,
                         actual=[before,fault,mapped,before_release,after],passed=True,
                         limitation='Second-pulse condition test, not proof of full wall-clock minute'))
    # Check which modes keep indoor fans versus stopping refrigeration on probe fault.
    for mode in (0,1,2):
        f=board('330');f.p(1,mode);f.p(236,mode);f.p(709,2);f.p(214,5)
        for ch in range(8):f.p(250+ch,1)
        f.var('SensorStatus',1,9,1);f.var('uc100ms',1)
        for _ in range(50):f.call('SensorErrAction');f.call('BoardErrAction')
        partial=f.var('IndoorSensorPartialStopFlag')
        assert partial==int(mode!=2),(mode,partial)
        rows.append(dict(mode=mode,failed_evap_channel=1,partial_stop=partial,passed=True))
    return rows


def link_loss_counter():
    f=board('316');f.var('uc100ms',1);rows=[]
    for count in range(1,51):
        f.call('CheckUart5Data')
        if count in (30,31,49,50):rows.append(dict(uc100ms_pulses=count,error=f.var('ucUart5ReceError')))
    assert [r['error'] for r in rows]==[0,0,0,1]
    return dict(samples=rows,note='Normal communication fault has50x100ms threshold; factory-IO watchdog is a separate10s mechanism.')


class Eeprom:
    def __init__(self,data=None):self.data=bytearray(data if data is not None else b'\xff'*4096)
    def attach(self,f):
        read=f.symbols['CI2C_ReadByte'][0]&~1;write=f.symbols['CI2C_WriteByte'][0]&~1
        busy=f.symbols['IndoorParameterStorageBusy'][0]&~1
        def hook(uc,pc,size,_):
            if pc==read:
                dst=uc.reg_read(UC_ARM_REG_R0);n=uc.reg_read(UC_ARM_REG_R1);addr=uc.reg_read(UC_ARM_REG_R2)
                assert addr+n<=len(self.data),(addr,n)
                uc.mem_write(dst,bytes(self.data[addr:addr+n]))
            elif pc==write:
                value=uc.reg_read(UC_ARM_REG_R0);addr=uc.reg_read(UC_ARM_REG_R1)
                self.data[addr]=value&255
            elif pc==busy:uc.reg_write(UC_ARM_REG_R0,0)
            else:return
            uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))
        f.uc.hook_add(UC_HOOK_CODE,hook)


def persistence_cycles():
    ee=Eeprom();f=board('330');ee.attach(f);f.call('IndoorAiCfgTask');rows=[]
    now=100000
    for setting in (11,22,33,44,55,66):
        f.p(1237,setting);now+=100;f.var('Systick_1ms',now);f.call('IndoorAiCfgTask')
        now+=2001;f.var('Systick_1ms',now);f.call('IndoorAiCfgTask')
        for _ in range(129):now+=9;f.var('Systick_1ms',now);f.call('IndoorAiCfgTask')
        restarted=board('330');ee.attach(restarted);restarted.call('IndoorAiCfgLoad')
        saved=signed(restarted.p(1237));assert saved==setting,(setting,saved)
        rows.append(dict(setting=setting,reloaded=saved,seq=list(ee.data[a+3] for a in (1024,1152)),passed=True))
    # A valid slot plus an erased invalid slot: parser must ignore invalid slot's sequence.
    original=board('330');original.p(1237,11);original.var('IndoorAiCfgSeq',9,0,1)
    original.call('IndoorAiCfgBuildRecord',0)
    mem=bytearray(b'\xff'*4096);mem[1024:1152]=bytes(original.uc.mem_read(original.symbols['IndoorAiRec'][0],128))
    ee=Eeprom(mem);f=board('330');ee.attach(f);f.call('IndoorAiCfgTask')
    loaded=signed(f.p(1237));f.p(1237,22);now=100100;f.var('Systick_1ms',now);f.call('IndoorAiCfgTask')
    now+=2001;f.var('Systick_1ms',now);f.call('IndoorAiCfgTask')
    for _ in range(129):now+=9;f.var('Systick_1ms',now);f.call('IndoorAiCfgTask')
    g=board('330');ee.attach(g);g.call('IndoorAiCfgLoad')
    recovery=dict(preexisting_valid_slot_A_seq=10,invalid_slot_B='erasedFF',initial_loaded=loaded,
                  new_setting=22,writer_dirty_after_verify=f.var('IndoorAiCfgDirty'),
                  sequences=[ee.data[a+3] for a in (1024,1152)],reloaded=signed(g.p(1237)),
                  scope='EEPROM-device functions replaced by byte-array storage; actual ARM record build, CRC, load and save task executed')
    assert recovery['reloaded']==11,recovery
    return dict(normal_six_saves=rows,one_valid_one_erased_slot=recovery)


def persistence_each_restart():
    """Start with erased storage; reload actual ARM RAM before every save."""
    ee=Eeprom();rows=[]
    for setting in (11,22,33,44):
        f=board('330');ee.attach(f);f.call('IndoorAiCfgTask')
        loaded=signed(f.p(1237));f.p(1237,setting);now=100100
        f.var('Systick_1ms',now);f.call('IndoorAiCfgTask')
        now+=2001;f.var('Systick_1ms',now);f.call('IndoorAiCfgTask')
        for _ in range(129):
            now+=9;f.var('Systick_1ms',now);f.call('IndoorAiCfgTask')
        g=board('330');ee.attach(g);g.call('IndoorAiCfgLoad')
        rows.append(dict(loaded=loaded,setting=setting,reloaded=signed(g.p(1237)),
                         writer_dirty_after_verify=f.var('IndoorAiCfgDirty'),
                         sequences=[ee.data[a+3] for a in (1024,1152)]))
    assert [r['reloaded'] for r in rows]==[11,11,33,44],rows
    assert all(r['writer_dirty_after_verify']==0 for r in rows)
    return dict(initial_storage='fully erased FF',rows=rows,
                scope='Actual ARM with byte-array EEPROM; fresh RAM before each save')


def round2():
    return dict(defrost_fault_matrix=defrost_fault_combinations(),asymmetric_defrost=asymmetric_defrost(),
                manual_EEV_receiver=manual_eev_transition(),indoor_AI_custom_invalid=indoor_ai_invalid(),
                EEPROM_software_restart=persistence_cycles(),no_supply_heater_outputs=no_supply_heater_outputs(),
                evap_and_sensor_mapping=evap_and_fault_mapping(),local_link_loss_counter=link_loss_counter(),
                EEPROM_each_save_followed_by_restart=persistence_each_restart())


def main():
    p=argparse.ArgumentParser();p.add_argument('pass_number',type=int,choices=(1,2));args=p.parse_args()
    q=dict(pass_number=args.pass_number,hardware_access=False,firmware_modified=False,
           images={b:dict(path=str(v.relative_to(ROOT)),sha256=hashlib.sha256(v.read_bytes()).hexdigest()) for b,v in IMAGES.items()})
    q['results']=round1() if args.pass_number==1 else round2()
    path=DEST/f'第{args.pass_number}轮追加离线RAM验证.json';path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('Recorded',path)
    for k,v in q['results'].items():print(k,len(v) if isinstance(v,list) else json.dumps(v,ensure_ascii=False))


if __name__=='__main__':main()
