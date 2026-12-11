"""Versioned factory IO monitor delivery, preserving old releases."""
import hashlib
import json
import shutil
import zipfile
from build_factory_io_20261126 import R,OUT,DAY

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    version='FFP-2026.11.26a';src=R/'psc330_monitor_tool/psc330_monitor'
    smoke=json.loads((OUT/'monitor_smoke.json').read_text('utf8'))
    assert smoke['version']==version and smoke['gui_created'] and not smoke['serial_opened']
    dest=R/('监控工具_'+version);assert not dest.exists();dest.mkdir()
    exe=OUT/'monitor_dist/PSC330_PSC316_Monitor.exe';shutil.copy2(exe,dest/exe.name)
    source=dest/'Python源码';source.mkdir()
    for p in src.glob('*.py'):shutil.copy2(p,source/p.name)
    for n in ('README.md','PSC330_PSC316_Monitor.spec'):shutil.copy2(src/n,source/n)
    shutil.copy2(R/'mcgs_hmi/工厂IO点检_1300_使用说明_20261126.md',dest/'工厂IO点检使用说明.md')
    shutil.copy2(OUT/'monitor_smoke.json',dest/'EXE离线检查.json')
    (dest/'使用说明.txt').write_text('配套330 V10.78、316 V12.58。\n1300～1318为工厂电柜IO点检，仅限动力负载未接；不受压力/温度/环温/风机等过程联锁拦截，报警仍正常显示。\n停机进入，累计300秒自动退出；双速高低速电气互锁保留；正常自动运行保护未修改。\n旧版固件仍按旧版门禁执行，更新监控软件不能代替更新固件。\n软件不自动连接或烧录；本次EEV手动和其它参数页面行为不变。\n','utf8')
    (dest/'SHA256SUMS.txt').write_text(''.join(sha(p)+'  '+p.relative_to(dest).as_posix()+'\n' for p in sorted(dest.rglob('*')) if p.is_file()),'utf8')
    archive=R/(dest.name+'.zip');assert not archive.exists()
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in sorted(dest.rglob('*')):
            if p.is_file():z.write(p,p.relative_to(dest).as_posix())
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for p in dest.rglob('*'):
            if p.is_file():assert hashlib.sha256(z.read(p.relative_to(dest).as_posix())).hexdigest()==sha(p)
    (DAY/'monitor_package.json').write_text(json.dumps(dict(passed=True,version=version,exe_sha256=sha(exe),app_sha256=sha(src/'app.py'),archive_sha256=sha(archive),smoke=smoke,archive_verified=True),ensure_ascii=False,indent=2),'utf8')
    print('MONITOR PACKAGE PASS',archive,flush=True)

if __name__=='__main__':main()
