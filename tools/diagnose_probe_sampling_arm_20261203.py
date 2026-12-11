"""Current ARM: isolated ADC-filter recovery clears probe alarm; no hardware."""
import json
import struct
from test_defrost_lifecycle_arm import Firmware
from audit_dx_safety_arm_20261130 import defaults
from build_s01_ntc_20261203 import OUT,R

DAY=R/'测试证据/低压复位及排气探头两项复现_20261203'


def fixture():
    f=Firmware(OUT/'PRODUCTION/PSC316_V12.63_PRODUCTION.axf');defaults(f)
    f.var('BoardAddressSet',2);f.p(25,2);f.var('uc100ms',1)
    # Actual nominal25C ADC resistance from this image, acquisition input only.
    table=struct.unpack('<201f',bytes(f.uc.mem_read(f.symbols['NTCtable'][0],804)))
    raw=round(2.048*table[75]/(5.1+table[75])/.0000625)
    for ch in range(8):f.var('NTC_AD',raw,ch,2)
    f.var('NTC_AD',0,3,2);f.call('Get_temp16')
    for _ in range(50):f.call('SensorErrAction')
    assert f.p(615)==1
    return f,raw


def main():
    trials=[]
    for good_slots in (0,1,5,6,7,8,10,20):
        f,raw=fixture()
        before=dict(alarm=f.p(615),count=f.var('SensorErrCount',index=9,width=4),
            status=f.var('SensorStatus',index=9,width=1),raw=f.var('NTC_AD',index=3,width=2))
        # Model the normal acquisition replacing slots during a SWD input gap.
        # Leave the twentieth slot for the real Filtering() write.
        for ch in range(8):
            f.var('ADbuffer',raw if ch!=3 or good_slots else 0,ch,2)
            for j in range(20):
                value=raw if ch!=3 or j<max(0,good_slots-1) else 0
                f.var('NTC_Val_Filter',value,ch*20+j,2)
        f.var('ADlen',19);f.var('uc10ms',1)
        f.call('Filtering');f.call('Get_temp16');f.call('SensorErrAction')
        mid=dict(alarm=f.p(615),count=f.var('SensorErrCount',index=9,width=4),
            status=f.var('SensorStatus',index=9,width=1),raw=f.var('NTC_AD',index=3,width=2),
            ntc=f.var('NTC',index=3,width=2),reset=f.p(1402))
        f.var('NTC_AD',0,3,2);f.call('Get_temp16');f.call('SensorErrAction')
        after=dict(alarm=f.p(615),count=f.var('SensorErrCount',index=9,width=4),
            status=f.var('SensorStatus',index=9,width=1),raw=f.var('NTC_AD',index=3,width=2))
        # Then5s of uninterrupted invalid input reasserts the normal probe alarm.
        for _ in range(50):f.call('SensorErrAction')
        final=f.p(615)
        assert final==1
        trials.append(dict(normal_filter_slots=good_slots,before=before,transient=mid,
            injection_resumed=after,alarm_after5s_invalid=final))
    f,_=fixture()
    for _ in range(1000):f.call('SensorErrAction')
    assert f.p(615)==1 and f.var('SensorErrCount',index=9,width=4)==50
    q=dict(image=str(OUT/'PRODUCTION/PSC316_V12.63_PRODUCTION.axf'),hardware_access=False,
        continuous_invalid100s_alarm_held=True,trials=trials,
        conclusion='单次正常探头判定会立即清615和确认计数；恢复无效后必须重新连续确认5秒。是否解释原板测必须与本轮高速采样对照。')
    (DAY/'排气探头采样间隙_当前ARM对照.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(q,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
