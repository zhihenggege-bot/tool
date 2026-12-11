"""Actual ARM four-unit routing, all HMI ports, session cleanup and normal regression."""
import json
import traceback
from test_defrost_lifecycle_arm import Firmware
from build_factory_io34_20261126 import R,OUT,DAY,BASE
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC,UC_ARM_REG_LR,UC_ARM_REG_R0

checks=[]
def ck(name,actual,want):
    q=dict(name=name,passed=actual==want,actual=actual,expected=want);checks.append(q);assert q['passed'],q
def fixture(old=False):
    f=Firmware((BASE/'PSC330_V10.78_PRODUCTION.axf') if old else (OUT/'PRODUCTION/PSC330_V10.79_PRODUCTION.axf'))
    f.uc.mem_map(0x22000000,0x100000);f.call('ParameterInit')
    for i in range(500):f.p(i,f.var('Parameter_def',index=i,width=2))
    f.var('Systick_1ms',20000);f.var('uc1s',0);f.var('BoardAddressSet',0)
    stubs={f.symbols[n][0]&~1:r for n,r in {'PSC316BusMaySend':1,'UART5Init':0,**{f'StartUart{p}SendData':0 for p in range(1,7)}}.items()}
    def hook(uc,addr,size,data):
        if addr in stubs:uc.reg_write(UC_ARM_REG_R0,stubs[addr]);uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))
    f.uc.hook_add(UC_HOOK_CODE,hook)
    return f

def frames(f,count=180,all_frames=False):
    rows=[]
    for i in range(count):
        f.call('ModuleSendData');raw=bytes(f.uc.mem_read(f.symbols['ucUart5Buff'][0],256))
        if all_frames:
            rows.append(raw[:f.var('ucUart5SendLen',width=2)].hex())
        elif raw[1]==16 and int.from_bytes(raw[2:4],'big')==1300:
            rows.append((i,raw[0],[int.from_bytes(raw[7+j*2:9+j*2],'big') for j in range(10)]))
    return rows

def main():
    q=dict(passed=False,hardware_access=False,checks=checks)
    try:
        f=fixture();ck('new RAM starts zero',[f.p(a) for a in range(2892,2908)],[0]*16)
        ck('Parameter expanded exactly',f.symbols['Parameter'][1],2908*2)
        for gate,state in ((0,0),(1,0),(1,3)):
            for port in range(1,7):
                for fn in (6,16):
                    for addr,vals in ((2892,[1]),(2907,[1]),(2892,[1]*16),(2892,[1,2]),(2891,[1,1]),(2907,[1,1])):
                        if fn==6 and len(vals)!=1:continue
                        f.p(1300,gate);f.p(709,state)
                        for a in range(2891,2908):f.p(a,0)
                        frame=[1,fn,addr>>8,addr&255]
                        if fn==6:frame+=list(vals[0].to_bytes(2,'big'))
                        else:
                            frame +=[0,len(vals),len(vals)*2]
                            for v in vals:frame+=list(v.to_bytes(2,'big'))
                        frame +=[0,0]
                        f.uc.mem_write(f.symbols[f'ucUart{port}Buff'][0],bytes(frame));f.var(f'ucUart{port}ReceLen',len(frame),width=2)
                        f.call(f'ModbusUart{port}Fun{fn}')
                        allowed=gate==1 and state==0 and addr>=2892 and addr+len(vals)<=2908 and all(v in (0,1) for v in vals)
                        want=[0]*17
                        if allowed:
                            for i,v in enumerate(vals):want[addr-2891+i]=v
                        ck(f'port{port}/FC{fn}/gate{gate}/state{state}/{addr}/{vals}',[f.p(a) for a in range(2891,2908)],want)
        for a in range(2892,2908):
            ck(f'{a} rejects invalid values',[f.call('ParamCanWriteFromHMI',a,v) for v in (2,65535)],[0,0])
        f=fixture();f.p(214,5);f.p(388,4);f.p(1300,1)
        fast=frames(f,48)
        for unit in range(1,5):
            slots=[i for i,u,v in fast if u==unit]
            ck(f'priority refresh unit{unit} max12slots',all(b-a<=12 for a,b in zip(slots,slots[1:])) and len(slots)>=4,True)
        f.p(1300,0);released=frames(f,8)
        ck('exit priority zero reaches all4 without globalbroadcast wait',sorted((u,v) for _,u,v in released),[(u,[0]*10) for u in range(1,5)])
        for unit in range(1,5):
            for word in (0x00ff,0x01ff,0x80ff,0xffff):
                f=fixture();f.p(214,5);f.p(388,4)
                for name,v in {'PSC316BusActive':1,'PSC316BusUnit':unit,'PSC316BusFunction':3,'PSC316BusAddress':1470,'PSC316BusCount':1,'PSC316BusTick':20000}.items():f.var(name,v)
                buf=f.symbols['ucUart5Buff'][0];f.uc.mem_write(buf,bytes([unit,3,2,word>>8,word&255,0,0]))
                crc=f.call('CreatCRC',buf,5);f.uc.mem_write(buf+5,bytes([crc>>8,crc&255]));f.var('ucUart5ReceLen',7,width=2)
                f.call('ModuleReciData');f.var('Systick_1ms',20008);f.call('ModuleReciData');f.call('PLCset')
                ck(f'actual IO read unit{unit}/word{word:04x} reaches existing HMI mirror',f.p(1600+70*(unit-1)),word)
        for active in range(1,5):
            for bit in range(8):
                f=fixture();f.p(214,5);f.p(388,4);f.p(1300,1);f.p((1302,1310,2892,2900)[active-1]+bit,1)
                found={u:v for _,u,v in frames(f)}
                for u in range(1,5):
                    ck(f'unit{active}/Y{bit:02} routes to{u}',found.get(u),[1,0]+[int(u==active and b==bit) for b in range(8)])
        f=fixture();f.p(214,5);f.p(388,4);f.p(1300,1)
        for a in range(2892,2908):f.p(a,1)
        f.var('uc1s',1)
        for i in range(299):f.call('HandDebugY02Ctrl')
        ck('299s commands retained',[f.p(1300),f.p(2892),f.p(2907)],[1,1,1]);f.call('HandDebugY02Ctrl')
        ck('300s clears all32 commands',[f.p(a) for a in list(range(1300,1319))+list(range(2892,2908))],[0]*35)
        for gate,state in ((0,0),(1,1),(1,3)):
            f=fixture();f.p(1300,gate);f.p(709,state)
            for a in range(2892,2908):f.p(a,1)
            f.call('HandDebugY02Ctrl');ck(f'exit clears extended DO {gate}/{state}',[f.p(a) for a in range(2892,2908)],[0]*16)
        # Byte-for-byte old/new automatic bus traffic: unrelated addresses are identical.
        for n in (2,4):
            old=fixture(True);new=fixture()
            for f in (old,new):f.p(214,n+1);f.p(388,n);f.p(1300,0)
            ck(f'normal {n}units entire260 bus frames unchanged',frames(new,260,True),frames(old,260,True))
        for state in range(6):
            for fault in (0,1):
                old=fixture(True);new=fixture()
                for f in (old,new):
                    f.p(1300,0);f.p(709,state)
                    for a in (710,917,617,619,620,621):f.p(a,fault)
                    f.call('HandDebugY02Ctrl')
                ck(f'normal state{state}/fault{fault} old-new outputs',list(new.uc.mem_read(new.symbols['output'][0],8)),list(old.uc.mem_read(old.symbols['output'][0],8)))
        q['passed']=True
    except BaseException:q['error']=traceback.format_exc();raise
    finally:(DAY/'ARM_regression.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('FOUR UNIT ARM PASS',len(checks),flush=True)

if __name__=='__main__':main()
