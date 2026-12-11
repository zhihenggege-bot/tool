"""Execute newly built ARM code; cabinet inspection and automatic regression."""
import itertools
import json
import traceback
from test_defrost_lifecycle_arm import Firmware
from build_factory_io_20261126 import R,OUT,DAY
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC,UC_ARM_REG_LR,UC_ARM_REG_R0

OLD=R/'.codex-tmp/pressure_by_type_v1077_v1257_20261125/PRODUCTION'
NEW=OUT/'PRODUCTION'
checks=[]
def ck(name,actual,want):
    row=dict(name=name,passed=actual==want,actual=actual,expected=want);checks.append(row)
    assert row['passed'],row

def board(model=316,old=False):
    path=(OLD if old else NEW)/f"PSC{model}_V{('12.57' if old else '12.58') if model==316 else ('10.77' if old else '10.78')}_PRODUCTION.axf"
    f=Firmware(path);f.uc.mem_map(0x22000000,0x100000);f.call('ParameterInit')
    for i in range(500):f.p(i,f.var('Parameter_def',index=i,width=2))
    f.var('Systick_1ms',20000);f.var('uc1s',0);f.var('uc100ms',0)
    return f

def outputs(f):return [f.var('output',index=i,width=1) for i in range(8)]
def gate(f,on):f.p(1300,on);f.call('OutdoorFactoryIOFrameWritten',1300,10)
def commands(f,mask):
    for i in range(8):f.p(1302+i,int(bool(mask&(1<<i))))
    f.call('OutdoorFactoryIOFrameWritten',1300,10)
    f.call('HandDebugY02Ctrl');f.call('OutdoorProtectOutputLimit')

def cabinet():
    for fan in range(5):
        for fault in (0,1):
            f=board();f.p(165,0);f.p(166,fan);f.var('UnitLevelFault',fault);f.var('AmbientLockout',1)
            for a in (167,152,153,168,169,800,801,610,611):f.p(a,1)
            f.p(1406,1);f.p(107,0);gate(f,1)
            for mask in [0]+[1<<i for i in range(8)]+[255,128|4,128|8]:
                commands(f,mask);want=[int(bool(mask&(1<<i))) for i in range(8)]
                if fan==0 and want[7]:want[2]=0
                if fan==3 and want[7]:want[3]=0
                ck(f'cabinet fan{fan}/fault{fault}/mask{mask}',outputs(f),want)
                ck(f'cabinet fan{fan}/mask{mask} keeps sensor faults',[f.p(610),f.p(611)],[1,1])
                ck(f'cabinet fan{fan}/mask{mask} AO stays zero',[f.var('DA',index=i,width=4) for i in (0,1)],[0,0])
            gate(f,0);ck(f'fan{fan} explicit exit clears outputs',outputs(f),[0]*8)
            ck(f'fan{fan} exit clears commands',[f.p(i) for i in range(1300,1310)],[0]*10)
    # Independent local max duration and link watchdog; no time refresh on frames.
    for age,passed in ((9999,True),(10000,False)):
        f=board();gate(f,1);commands(f,1);f.var('Systick_1ms',20000+age);f.call('OutdoorProtectOutputLimit')
        ck(f'link age{age}',outputs(f),[int(passed)]+[0]*7)
        if not passed:
            gate(f,1);commands(f,1);ck('stale gate1 cannot rearm after link loss',outputs(f),[0]*8)
            gate(f,0);gate(f,1);commands(f,1);ck('explicit0/1 rearms',outputs(f),[1]+[0]*7)
    f=board();gate(f,1);commands(f,1)
    for age in range(5000,300000,5000):
        f.var('Systick_1ms',20000+age);f.call('OutdoorFactoryIOFrameWritten',1300,10);f.call('OutdoorProtectOutputLimit')
    ck('frames do not expire session before300s',outputs(f),[1]+[0]*7)
    f.var('Systick_1ms',320000);f.call('OutdoorFactoryIOFrameWritten',1300,10);f.call('OutdoorProtectOutputLimit')
    ck('300s session expires despite live refresh',outputs(f),[0]*8)
    for symbol in ('Comp','output'):
        f=board();f.var(symbol,1,index=0,width=1);gate(f,1)
        ck(f'running {symbol} cannot enter cabinet gate',f.p(1300),0)
    f=board();f.p(1300,1);f.p(1302,1);f.call('OutdoorProtectOutputLimit')
    ck('boot RAM gate alone has no valid grant',outputs(f),[0]*8)

def automatic():
    for pair in ((0,0),(0,1),(1,2),(1,3),(2,2),(2,4)):
        old=board(old=True);new=board()
        for mask,fault,ambient,disable in itertools.product(range(32),(0,1),(0,1),(0,1)):
            for f in (old,new):
                for a,v in {1:1,165:pair[0],166:pair[1],107:2 if pair[0]==0 else 1,1300:0,167:disable,152:0,153:0,800:fault,801:0,1406:0,1297:0,872:1,874:1}.items():f.p(a,v)
                f.var('UnitLevelFault',fault);f.var('AmbientLockout',ambient);f.var('OutdoorFanRegulationStop',0)
                f.var('DA',600,index=0,width=4)
                for i,v in enumerate([1,1,int(bool(mask&1)),int(bool(mask&2)),int(bool(mask&4)),int(bool(mask&8)),0,int(bool(mask&16))]):f.var('output',v,index=i,width=1)
                f.call('OutdoorProtectOutputLimit')
            ck(f'normal old/new pair{pair}/mask{mask}/fault{fault}/ambient{ambient}/disable{disable}',outputs(new),outputs(old))

def indoor():
    for fault in (0,1):
        f=board(330);f.p(1300,1);f.p(1301,1);f.p(709,0)
        for a in (710,917,617,619,620,621):f.p(a,fault)
        f.call('HandDebugY02Ctrl')
        ck(f'330 cabinet supply relay despite faults{fault}',f.var('output',index=3,width=1),1)
        ck(f'330 cabinet gate despite faults{fault}',f.p(1300),1)
    f=board(330);f.p(1300,1);f.p(1301,1);f.p(709,1);f.call('HandDebugY02Ctrl')
    ck('330 running state cancels cabinet gate',[f.p(1300),f.p(1301)],[0,0])
    f=board(330);f.p(1300,1);f.p(1301,1);f.p(709,0);f.var('uc1s',1)
    for _ in range(299):f.call('HandDebugY02Ctrl')
    ck('330 before300s gate',f.p(1300),1);f.call('HandDebugY02Ctrl')
    ck('330 at300s all test commands clear',[f.p(i) for i in range(1300,1319)],[0]*19)
    # Capture actual serial frames with only peripheral send routines stubbed.
    f=board(330);f.p(214,3);f.p(1300,1);f.p(1302,1);f.p(1311,1);f.var('BoardAddressSet',0)
    stubs={f.symbols[n][0]&~1:r for n,r in {'PSC316BusMaySend':1,'UART5Init':0,'StartUart5SendData':0}.items()}
    def hook(uc,addr,size,data):
        if addr in stubs:uc.reg_write(UC_ARM_REG_R0,stubs[addr]);uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))
    f.uc.hook_add(UC_HOOK_CODE,hook);found={}
    for _ in range(80):
        f.call('ModuleSendData');raw=bytes(f.uc.mem_read(f.symbols['ucUart5Buff'][0],160))
        if raw[1]==16 and int.from_bytes(raw[2:4],'big')==1300 and raw[0] in (1,2):found[raw[0]]=[int.from_bytes(raw[7+i*2:9+i*2],'big') for i in range(10)]
    ck('330 unit1 independent factory frame',found.get(1),[1,0,1,0,0,0,0,0,0,0])
    ck('330 unit2 independent factory frame',found.get(2),[1,0,0,1,0,0,0,0,0,0])

def main():
    result=dict(passed=False,hardware_access=False,checks=checks)
    try:
        cabinet();automatic();indoor();result['passed']=True
    except BaseException:result['error']=traceback.format_exc();raise
    finally:(DAY/'ARM_regression.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    print('FACTORY IO ARM PASS',len(checks),flush=True)

if __name__=='__main__':main()
