"""Execute production ARM pressure/DI paths in isolated RAM; no board access."""
import json
import struct
import traceback
from pathlib import Path

from test_defrost_lifecycle_arm import Firmware, ROOT
from unicorn import UC_HOOK_MEM_WRITE

OUT = ROOT / '.codex-tmp/pressure_polarity_v1085_20261201'
IMAGE = OUT / 'PRODUCTION/PSC330_V10.85_PRODUCTION.axf'
DAY = ROOT / '测试证据/压差极性统一_V1085_20261201'
ROWS = []


def check(name, actual, expected, **context):
    row = dict(name=name, actual=actual, expected=expected,
               passed=actual == expected, **context)
    ROWS.append(row)
    assert row['passed'], row


def board(polarity=1, fitted=1, fan_mode=1, return_mode=1):
    f = Firmware(IMAGE)
    f.uc.mem_map(0x22000000, 0x100000)
    def bitband(uc, access, address, size, value, _):
        offset = address - 0x22000000
        target = 0x20000000 + offset // 32
        mask = 1 << ((offset % 32) // 4)
        old = bytes(uc.mem_read(target, 1))[0]
        uc.mem_write(target, bytes([(old | mask) if value else (old & ~mask)]))
    f.uc.hook_add(UC_HOOK_MEM_WRITE, bitband, begin=0x22000000, end=0x220fffff)
    for a, v in {1:2, 236:2, 214:5, 388:4, 329:fan_mode, 330:return_mode,
                 331:0, 386:fitted, 396:polarity, 397:polarity,
                 700:4, 709:1, 1300:0}.items():
        f.p(a, v)
    for a in (155,156,157,158,159,389,390,391,392,393,394,395):
        f.p(a,1)
    f.var('BoardAddressSet', 0)
    f.var('uc100ms', 1)
    f.var('output', 1, 3, 1)
    f.var('output', int(return_mode != 0), 6, 1)
    for name in ('Cnd_X13','Cnd_X14','Cnd_X15'):
        f.var(name,1)
    for ch in (11,12,13):
        f.var('input',1-polarity,ch,1)
    return f


def sample(f, tick, fault14=False, fault15=False):
    f.var('Systick_1ms',tick)
    for channel, fault, reg in ((12,fault14,396),(13,fault15,397)):
        f.var('input', f.p(reg) if fault else 1-f.p(reg), channel, 1)
    f.call('DI_Points_Process')
    return f.call('IndoorPressureReady')


def inputs():
    for polarity in (0,1):
        f=board(polarity)
        f.p(395,polarity)
        for raw in (0,1):
            for channel in (11,12,13):
                f.var('input',raw,channel,1)
            for _ in range(32):
                f.call('DI_Points_Process')
            expected=int(raw == polarity)
            for ch in ('13','14','15'):
                check('DI polarity matches X13',f.var('X_'+ch),expected,polarity=polarity,raw=raw,channel=ch)
                check('filtered DI is triggered input',f.var('X'+ch+'_En'),expected,polarity=polarity,raw=raw,channel=ch)
            f.call('System_Real')
            check('X14 diagnostic input',f.p(1362),expected,polarity=polarity,raw=raw)
            check('X15 diagnostic input',f.p(1363),expected,polarity=polarity,raw=raw)


def timing():
    for polarity in (0,1):
        for channel in (14,15):
            for fan_mode in (1,2,3) if channel==15 else (1,2):
                f=board(polarity,2 if channel==15 else 3,fan_mode if channel==15 else 1,
                        fan_mode if channel==14 else 0)
                origin=100000
                alarm=912 if channel==15 else 913
                ok=888 if channel==15 else 889
                bad={'fault'+str(channel):True}
                check('normal qualification starts at zero',sample(f,origin),0,channel=channel,polarity=polarity,mode=fan_mode)
                check('normal qualification not complete at9999ms',sample(f,origin+9999),0,channel=channel)
                check('normal qualification complete at10000ms',sample(f,origin+10000),1,channel=channel)
                check('normal confirmation display',f.p(ok),10,channel=channel)
                sample(f,origin+11000,**bad)
                sample(f,origin+59999,**bad)
                check('bad input before60s does not alarm',f.p(alarm),0,channel=channel)
                sample(f,origin+60000,**bad)
                sample(f,origin+69999,**bad)
                check('fault requires full10s after60s',f.p(alarm),0,channel=channel)
                sample(f,origin+70000,**bad)
                check('fault trips at full70s',f.p(alarm),1,channel=channel,polarity=polarity,mode=fan_mode)
                check('correct fault code',f.p(895),3 if channel==15 else 4,channel=channel)
                sample(f,origin+71000)
                check('healthy signal without reset stays latched',f.p(alarm),1,channel=channel)
                f.p(524,1)
                f.call('ErrorReset')
                check('healthy signal plus reset clears fault',f.p(alarm),0,channel=channel)


def interruptions():
    for polarity in (0,1):
        for channel in (14,15):
            f=board(polarity,2 if channel==15 else 3,1,1 if channel==14 else 0)
            origin=100000
            bad={'fault'+str(channel):True};alarm=912 if channel==15 else 913
            sample(f,origin)
            sample(f,origin+9000,**bad)
            check('fault removes startup permission',sample(f,origin+10000,**bad),0,channel=channel)
            sample(f,origin+11000)
            check('qualification interruption restarts10s',sample(f,origin+20999),0,channel=channel)
            check('qualification full10s after recovery',sample(f,origin+21000),1,channel=channel)
            sample(f,origin+61000,**bad)
            sample(f,origin+70999,**bad)
            check('9999ms running fault no alarm',f.p(alarm),0,channel=channel)
            sample(f,origin+71000)
            sample(f,origin+72000,**bad)
            sample(f,origin+81999,**bad)
            check('healthy interruption clears fault timer',f.p(alarm),0,channel=channel)
            sample(f,origin+82000,**bad)
            check('new continuous10s trips',f.p(alarm),1,channel=channel)


def installation():
    for fitted in (0,1,2,3):
        for channel in (14,15):
            f=board(1,fitted)
            bad={'fault'+str(channel):True}
            for tick in (100000,160000,170000):
                sample(f,tick,**bad)
            required=(fitted in ((1,3) if channel==14 else (1,2)))
            check('386 channel selection',f.p(913 if channel==14 else 912),int(required),fitted=fitted,channel=channel)
    for fitted in (1,3):
        f=board(1,fitted,1,0)
        for tick in (100000,160000,170000):
            sample(f,tick,fault14=True)
        check('absent return fan skips return pressure',f.p(913),0,fitted=fitted)
    f=board(1,1)
    check('both pressure channels qualify supply first',sample(f,100000),0)
    check('supply ready then return confirmation starts',sample(f,110000),0)
    check('return needs its complete10s',sample(f,119999),0)
    check('both qualify after20s',sample(f,120000),1)
    for channel in (14,15):
        f=board(1,1)
        f.var('output',0,3 if channel==15 else 6,1)
        for tick in (100000,160000,300000):
            sample(f,tick,**{'fault'+str(channel):True})
        check('fan output OFF does not detect pressure',f.p(912 if channel==15 else 913),0,channel=channel)
        f.p(709,0)
        sample(f,500000,fault14=True,fault15=True)
        check('stopped unit does not create pressure alarm',[f.p(912),f.p(913)],[0,0],channel=channel)


def stop_chain():
    for channel in (14,15):
        f=board(1,2 if channel==15 else 3)
        for unit in range(1,5):
            for comp in range(2):
                f.field(True,unit,'CompControl',comp,1)
        bad={'fault'+str(channel):True}
        for tick in (100000,160000,170000):
            sample(f,tick,**bad)
        f.call('BoardErrAction')
        check('pressure fault enters system stop',f.p(710),1,channel=channel)
        check('all outdoor compressor commands withdrawn',
              [f.field(True,u,'CompControl',c) for u in range(1,5) for c in range(2)],[0]*8,channel=channel)
        f.call('SysBoardAction')
        check('indoor fans stop',[f.var('output',index=i,width=1) for i in (3,6)],[0,0],channel=channel)
        check('unit stopped',f.p(709),0,channel=channel)
        f.call('W5070Disp')
        check('pressure alarm enters aggregate alarm',f.p(861),1,channel=channel)
        check('Y05 software alarm output',f.var('output',index=5,width=1),1,channel=channel)


def main():
    DAY.mkdir(exist_ok=True)
    report={'scope':__doc__,'image':str(IMAGE.relative_to(ROOT)),'checks':ROWS,'passed':False,'hardware_tested':False}
    try:
        inputs();timing();interruptions();installation();stop_chain()
        report['passed']=True
    except BaseException:
        report['error']=traceback.format_exc()
        raise
    finally:
        report['total']=len(ROWS)
        (DAY/'ARM验证.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('PRESSURE POLARITY ARM PASS',len(ROWS),'assertions',flush=True)


if __name__=='__main__':
    main()
