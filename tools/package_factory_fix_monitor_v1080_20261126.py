"""Versioned monitor delivery including MCGS mapping and verified EXE."""
import hashlib
import json
import shutil
import zipfile
from build_factory_fix_v1080_20261126 import R,OUT,DAY

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    version='FFP-2026.11.26c';src=R/'psc330_monitor_tool/psc330_monitor'
    smoke=json.loads((OUT/'monitor_smoke.json').read_text('utf8'))
    assert smoke['version']==version and smoke['gui_created'] and not smoke['serial_opened']
    assert json.loads((DAY/'monitor_UI_tests.json').read_text('utf8'))['passed']
    dest=R/('监控工具_'+version);assert not dest.exists();dest.mkdir()
    exe=OUT/'monitor_dist/PSC330_PSC316_Monitor.exe';shutil.copy2(exe,dest/exe.name)
    source=dest/'Python源码';source.mkdir()
    for p in src.glob('*.py'):shutil.copy2(p,source/p.name)
    for n in ('README.md','PSC330_PSC316_Monitor.spec'):shutil.copy2(src/n,source/n)
    for name in ('外机1至4工厂点检_地址表_20261126.csv.txt','外机3和4工厂点检_MCGS绑定说明_20261126.md'):
        shutil.copy2(R/'mcgs_hmi'/name,dest/name)
    shutil.copy2(OUT/'monitor_smoke.json',dest/'EXE离线检查.json')
    shutil.copy2(DAY/'monitor_UI_tests.json',dest/'按钮及反馈检查.json')
    (dest/'使用说明.txt').write_text('配套330 V10.80、316 V12.58。\n手动调试页面支持外机1～4各8路DO命令及316反馈，并支持整页滚动。\n外机3：2892～2899；外机4：2900～2907。外机1、2及EEV原有地址保持。\n1300=0正常控制；1300=1工厂电柜IO点检，仅限动力负载未接。\n完全停机进入，累计300秒自动退出；过程故障继续报警，双速电气互锁保留。\n新增2908～2911为四台IO回读有效标志，反馈未刷新时显示无效。\n命令值不等于输出反馈，316软件反馈不等于触点实测。\n附MCGS地址表和绑定说明，未改写或下载现场MCP工程。\n软件不自动连接或烧录。\n','utf8')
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
