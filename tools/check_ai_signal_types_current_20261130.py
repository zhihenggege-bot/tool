"""Offline current ARM input-type scales and low/high validity; no board access."""
import json
from pathlib import Path
from test_defrost_lifecycle_arm import Firmware
from build_defrost_clock_v1259_20261130 import OUT
import deploy_production_v1064_v1246_20261118 as d

def main():
    rows=[]
    for model,version in ((330,'10.83'),(316,'12.59')):
        for kind in (0,1):
            for raw in (0,100,150,400,745,1862,3724,3800,4095):
                path=OUT/f'PRODUCTION/PSC{model}_V{version}_PRODUCTION.axf'
                f=Firmware(path);f.var('Systick_1ms',20000)
                for ch in range(5 if model==330 else 4):f.p((459 if model==330 else 468)+ch,kind)
                for ch in range(f.symbols['ADC_Val'][1]//2):
                    f.var('ADC_Val',raw,ch,2)
                    for j in range(10):f.write(f.symbols['ADC_Val_Filter'][0]+20*ch+2*j,raw,2)
                f.var('uc10ms',1);f.var('ADNum',9);f.call('ADProcess')
                n=5 if model==330 else 4
                rows.append(dict(model=model,version=version,signal_type=kind,raw_adc=raw,
                    AI=[f.var('AI',index=i,width=2) for i in range(n)],
                    sensor_status=list(f.uc.mem_read(f.symbols['SensorStatus'][0],n))))
    folder=Path(__file__).resolve().parents[1]/'测试证据/AI信号类型及量程核对_20261130'
    folder.mkdir(exist_ok=True)
    q=dict(at=d.now(),scope='Actual compiled ADProcess ARM offline; no physical voltage/current applied, no hardware writes',
        versions={'330':'10.83','316':'12.59'},
        interpretation='Both ADProcess return voltage in0.01V scale or current in0.01mA scale.330 scales configured endpoints by10,316 uses endpoints directly. Type selects acquisition path; spans still need explicit configuration.',
        low_end_limit='Raw0 yields SensorStatus1 in both types.0V and0mA cannot be claimed valid solely by configuring lower endpoint0. User fault-low threshold0 does not bypass underlying acquisition check.',
        warning='Legacy AI通道配置填写说明与地址表.md claiming316400..2000 equals0.5..4.5V is inconsistent with current ADProcess code; use current selected-type scale and physical calibration.',
        rows=rows)
    (folder/'当前ARM采集类型与低端限制.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('Current ARM acquisition samples',len(rows),'no board changes')

if __name__=='__main__':main()
