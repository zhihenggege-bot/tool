"""Execute old/new ARM NTC conversion, boundary reads and exhaust protection."""
import hashlib
import json
import math
import struct
import traceback
from test_defrost_lifecycle_arm import Firmware
from unicorn import UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_S0
from build_s01_ntc_20261203 import OUT,OLD,DAY
from audit_dx_safety_arm_20261130 import defaults

NEW={b:OUT/f'PRODUCTION/PSC{b}_V{v}_PRODUCTION.axf' for b,v in [('330','10.90'),('316','12.63')]}
BEFORE={b:OLD/f'PSC{b}_V{v}_PRODUCTION.axf' for b,v in [('330','10.89'),('316','12.62')]}
ROWS=[];DETAIL=[]


def ck(name,actual,expected,**context):
    row=dict(name=name,actual=actual,expected=expected,passed=actual==expected,**context)
    ROWS.append(row)
    assert row['passed'],row


def signed(n,bits=16):return n-(1<<bits) if n&(1<<(bits-1)) else n


def fixture(image,board):
    f=Firmware(image)
    n=f.symbols['NTC'][1]//2
    for i in range(n):f.p((493 if board=='316' else 495)-i,0)
    if board=='330':
        for a in (138,139,140,141,142,143,144,145,146,147):f.p(a,0)
    return f


def table(f):return struct.unpack('<201f',bytes(f.uc.mem_read(f.symbols['NTCtable'][0],804)))


def raw_for(t,temperature):
    j=min(199,max(0,math.floor(temperature)+50));fraction=temperature-(j-50)
    r=t[j]+fraction*(t[j+1]-t[j])
    return round(2.048*r/(5.1+r)/.0000625)


def convert(f,raw,board):
    n=f.symbols['NTC'][1]//2
    f.uc.mem_write(f.symbols['NTC_AD'][0],struct.pack('<'+'H'*n,*([raw]*n)))
    f.call('Get_temp16')
    values=list(struct.unpack('<'+'h'*n,bytes(f.uc.mem_read(f.symbols['NTC'][0],2*n))))
    flags=list(f.uc.mem_read(f.symbols['SensorStatus'][0]+(6 if board=='316' else 5),n))
    return values,flags


def lookup(f,res):
    bits=struct.unpack('<I',struct.pack('<f',res))[0]
    # ARM float ABI may place a float inS0 orR0. Set both for this sole float
    # argument; the helper returns a signed integer inR0 in either ABI.
    f.uc.reg_write(UC_ARM_REG_S0,bits)
    return signed(f.call('NtcResistanceToTenths',bits)&65535)


def conversion():
    for board in ('330','316'):
        new=fixture(NEW[board],board);old=fixture(BEFORE[board],board);t=table(new)
        ck('NTC table unchanged',t,table(old),board=board)
        forbidden=[];end=new.symbols['NTCtable'][0]+804
        def read(uc,access,address,size,value,_):forbidden.append([address,size])
        new.uc.hook_add(UC_HOOK_MEM_READ,read,begin=end,end=end+3)
        # Every whole-degree resistance and every midpoint, including endpoints.
        for j in range(201):
            ck('full table endpoint',lookup(new,t[j]),(j-50)*10,board=board,index=j)
            if j<200:
                mid=struct.unpack('<f',struct.pack('<f',(t[j]+t[j+1])/2))[0]
                ck('interpolation midpoint within0.1C',abs(lookup(new,mid)-((j-50)*10+5))<=1,True,board=board,index=j)
        for res in (0.0,-1.0,t[0]*1.001,t[-1]*.999,float('nan'),float('inf'),-float('inf')):
            ck('invalid resistance sentinel',lookup(new,res),9999,board=board,resistance=str(res))
        ck('no table201 access',forbidden,[],board=board)
        n=new.symbols['NTC'][1]//2
        # Actual ADC->all NTC channels. Preserve every existing normal-range
        # output exactly, not merely within a newly chosen tolerance.
        for tenth in range(-490,1500,5):
            temp=tenth/10;adc=raw_for(t,temp)
            nv,nf=convert(new,adc,board);ov,of=convert(old,adc,board)
            ck('ADC valid status unchanged',nf,of,board=board,target_tenths=tenth)
            if tenth<=1270:
                ck('ordinary ADC conversion bit-identical',nv,ov,board=board,target_tenths=tenth)
            else:
                ck('high ADC conversion stays positive/all channels',all(abs(v-tenth)<=2 for v in nv),True,board=board,target_tenths=tenth)
        for temp in (127,128,135,145,149):
            adc=raw_for(t,temp);nv,nf=convert(new,adc,board);ov,of=convert(old,adc,board)
            if temp>=128:ck('old high temperature overflow reproduced',ov[0]<0,True,board=board,temp=temp)
            ck('fixed high temperature valid',all(abs(v-temp*10)<=2 for v in nv) and not any(nf),True,board=board,temp=temp)
            DETAIL.append(dict(board=board,input_c=temp,old=ov,new=nv,flags=nf,raw_adc=adc))
        for raw in (0,1,5,32760,32767,32768,32769,65535):
            nv,nf=convert(new,raw,board)
            ck('invalid ADC fault values',nv,[9999]*n,board=board,raw=raw)
            ck('invalid ADC flags',nf,[1]*n,board=board,raw=raw)
        for offset in (-100,0,100):
            for i in range(n):new.p((493 if board=='316' else 495)-i,offset);old.p((493 if board=='316' else 495)-i,offset)
            for temp in (-20,25,100):
                raw=raw_for(t,temp)
                ck('original calibration unchanged',convert(new,raw,board),convert(old,raw,board),board=board,offset=offset,temp=temp)
        ck('all conversion paths keep table bounds',forbidden,[],board=board)


def exhaust_inputs(f,comp,temp):
    t=table(f)
    for ch in range(8):f.var('NTC_AD',raw_for(t,temp if ch==3+comp else (8 if ch==0 else 25)),ch,2)
    f.call('Get_temp16');f.call('System_Real')


def protection():
    for comp in (0,1):
        for label,image in [('old',BEFORE['316']),('fixed',NEW['316'])]:
            f=Firmware(image);defaults(f);f.var('BoardAddressSet',1)
            for a,v in {25:2,28:1100,29:900,99:1,107:2,152:0,153:0}.items():f.p(a,v)
            for i in range(8):f.p(493-i,0)
            f.var('uc100ms',1)
            exhaust_inputs(f,comp,120)
            for _ in range(20):f.call('UnitTempErr')
            ck('confirmation not shortened',f.p(602+comp),0,image=label,comp=comp)
            f.call('UnitTempErr');ck('trip at original next tick',f.p(602+comp),1,image=label,comp=comp)
            exhaust_inputs(f,comp,135);f.call('UnitTempErr')
            ck('old clears high alarm/fixed retains it',f.p(602+comp),int(label=='fixed'),image=label,comp=comp)
            if label=='old':continue
            for temp in (128,135,145,149):
                exhaust_inputs(f,comp,temp)
                for _ in range(30):f.call('UnitTempErr')
                ck('continued high retains protection',f.p(602+comp),1,comp=comp,temp=temp)
                for ch in (0,1):f.var('Comp',1,ch,1)
                f.call('ErrorProcess')
                ck('high exhaust stops corresponding system only',[f.var('Comp',index=ch,width=1) for ch in (0,1)],[int(ch!=comp) for ch in (0,1)],comp=comp,temp=temp)
            exhaust_inputs(f,comp,95);f.call('UnitTempErr');ck('above recovery retained',f.p(602+comp),1,comp=comp)
            f.var('ErrFlag',1,2+comp,1);exhaust_inputs(f,comp,85);f.call('UnitTempErr')
            ck('existing manual latch retained',f.p(602+comp),1,comp=comp)
            f.var('ErrFlag',0,2+comp,1);f.call('UnitTempErr');ck('existing recovery condition retained',f.p(602+comp),0,comp=comp)
            f.var('NTC_AD',0,3+comp,2);f.call('Get_temp16');f.call('System_Real')
            for _ in range(60):f.call('SensorErrAction')
            ck('invalid exhaust probe alarms',f.p(615+comp),1,comp=comp)


def main():
    q=dict(hardware_access=False,passed=False,checks=ROWS,details=DETAIL,
           images={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in list(NEW.values())+list(BEFORE.values())})
    try:conversion();protection();q.update(passed=True,count=len(ROWS))
    except BaseException:q['error']=traceback.format_exc();raise
    finally:(DAY/'S01_ARM专项.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('S01 OLD/NEW ACTUAL ARM PASS',len(ROWS),flush=True)


if __name__=='__main__':main()
