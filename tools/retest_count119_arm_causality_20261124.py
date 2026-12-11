"""Machine-code causal comparison of max119=2 vs8, offline only.

Runs the flashed production AXF's count refresh and EEPROM writer. Only the
external EEPROM byte transactions are stubbed. Hardware is never accessed.
"""
import hashlib
import json
from pathlib import Path
from test_defrost_lifecycle_arm import Firmware
from unicorn import UC_HOOK_CODE,UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2
from build_di_faults_v1076_20261124 import OUT
from board_room_PID_v1076_20261124 import DAY


def one(count,upper):
    image=OUT/'PRODUCTION/PSC330_V10.76_PRODUCTION.axf';f=Firmware(image)
    f.uc.mem_map(0x22000000,0x100000);f.call('ParameterInit');f.p(214,5)
    for m in range(1,5):
        for c in range(2):
            f.p(250+2*(m-1)+c,1)
            f.field(False,m,'CompStatus',c,2 if 2*(m-1)+c<count else 0)
    original_max=f.var('Parameter_max',index=119,width=2)
    f.var('Parameter_max',upper,index=119,width=2)
    f.var('Old_Parameter',2,index=119,width=2)
    storage={};events=[];io=[];p119=f.symbols['Parameter'][0]+119*2
    write_pc=f.symbols['CI2C_WriteByte'][0]&~1;read_pc=f.symbols['CI2C_ReadByte'][0]&~1

    def code(uc,addr,size,user):
        if addr==write_pc:
            value=uc.reg_read(UC_ARM_REG_R0)&255;index=uc.reg_read(UC_ARM_REG_R1)
            storage[index]=value;io.append(dict(op='write',address=index,value=value))
        elif addr==read_pc:
            ptr=uc.reg_read(UC_ARM_REG_R0);n=uc.reg_read(UC_ARM_REG_R1);index=uc.reg_read(UC_ARM_REG_R2)
            uc.mem_write(ptr,bytes(storage.get(index+i,0) for i in range(n)))
            io.append(dict(op='read',address=index,n=n))
        else:return
        uc.reg_write(UC_ARM_REG_R0,1);uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))

    def mem(uc,access,addr,size,value,user):
        if addr==p119:
            events.append(dict(pc=hex(uc.reg_read(UC_ARM_REG_PC)),value=value,size=size))

    f.uc.hook_add(UC_HOOK_CODE,code)
    f.uc.hook_add(UC_HOOK_MEM_WRITE,mem,begin=p119,end=p119+1)
    f.call('IndoorRefreshRunningCompNum');initial=f.p(119);assert initial==count
    f.var('IndoorParameterSaveIndex',119,width=2);f.var('IndoorParameterSaveState',1,width=1)
    f.call('WriteParamaterEEprom');after_validation=f.p(119)
    state=f.var('IndoorParameterSaveState',width=1)
    if count<=upper:
        assert state==2 and after_validation==count
        for tick in (8,16):
            f.var('Systick_1ms',tick,width=8);f.call('WriteParamaterEEprom')
        assert f.var('IndoorParameterSaveState',width=1)==0
        assert f.var('Old_Parameter',index=119,width=2)==count
        assert f.var('CPURomWriteError',width=2)==0
    else:
        assert after_validation==2 and state==0 and not io
    f.call('IndoorRefreshRunningCompNum');assert f.p(119)==count
    return dict(actual_count=count,production_max=original_max,test_max=upper,
        before=initial,after_validation=after_validation,after_refresh=f.p(119),
        memory_writes=events,EEPROM_calls=io,passed=True)


def main():
    rows=[one(count,upper) for upper in (2,8) for count in range(9)]
    result=dict(hardware_access=False,firmware_modified=False,passed=True,
        image_sha256=hashlib.sha256((OUT/'PRODUCTION/PSC330_V10.76_PRODUCTION.axf').read_bytes()).hexdigest(),
        scope='Original production ARM code;counterfactual max8 only changes emulator RAM;EEPROM calls stubbed.',
        cases=rows)
    path=DAY/'119回退专项复测/ARM因果对照.json';path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    print('ARM CAUSAL COMPARISON PASS',len(rows),'cases;max2 rolls3..8 back2;max8 preserves0..8')


if __name__=='__main__':main()
