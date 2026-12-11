"""Deliver read-only107 monitor; offline UI/EXE checks, immutable archive."""
import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path
from build_pressure_by_type_20261125 import R,OUT,DAY


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    src=R/'psc330_monitor_tool/psc330_monitor';sys.path.insert(0,str(src));import app
    assert app.MONITOR_VERSION=='FFP-2026.11.25a'
    fields=[r for _,rows in app.MODE_CONFIG_GROUPS for r in rows if r.address==107]
    defs=[r for rows in app.ALL_TABLE_SECTIONS.values() for r in rows if r.address==107]
    assert fields and all(not r.writable for r in fields)
    assert defs and all(r.rw=='RO' for r in defs)
    class Status:
        def set(self,value):self.value=value
    class Fake:
        status_var=Status()
        def write_single(self,*args):raise AssertionError('107 UI must never send a write')
        def read_now(self,*args):raise AssertionError('Deprecated write action must not open serial')
    fake=Fake();app.Psc330MonitorApp.action_write_pressure_sensor_mode(fake)
    assert '只读' in fake.status_var.value
    smoke=json.loads((OUT/'monitor_smoke.json').read_text('utf8'))
    assert smoke['version']==app.MONITOR_VERSION and smoke['gui_created'] and not smoke['serial_opened']
    dest=R/('监控工具_'+app.MONITOR_VERSION);assert not dest.exists();dest.mkdir()
    exe=OUT/'monitor_dist/PSC330_PSC316_Monitor.exe';shutil.copy2(exe,dest/exe.name)
    source=dest/'Python源码';source.mkdir()
    for p in src.glob('*.py'):shutil.copy2(p,source/p.name)
    for name in ('PSC330_PSC316_Monitor.spec','README.md'):shutil.copy2(src/name,source/name)
    (dest/'使用说明.txt').write_text(
        '监控软件FFP-2026.11.25a，配套330 V10.77／316 V12.57。\n'
        '107为只读，显示1号外机机型对应的压力探头配置，不再统一写入所有外机。\n'
        '各316按自身机型自动确定：Ⅰ型仅低压(2)，Ⅱ、Ⅲ型高低压(1)。\n'
        '107写入入口已移除，寄存器浏览及模式配置中均标记只读。\n'
        '双击EXE即可运行；软件不会自动连接、烧录或改写设备。\n','utf8')
    shutil.copy2(OUT/'monitor_smoke.json',dest/'EXE启动检查.json')
    report=dict(passed=True,version=app.MONITOR_VERSION,readonly_mode_fields=len(fields),readonly_table_entries=len(defs),
        legacy_write_action_no_IO=True,exe_smoke=smoke,app_sha256=sha(src/'app.py'),exe_sha256=sha(exe))
    (dest/'只读核验.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
    (dest/'SHA256SUMS.txt').write_text(''.join(sha(p)+'  '+p.relative_to(dest).as_posix()+'\n'
        for p in sorted(dest.rglob('*')) if p.is_file() and p.name!='SHA256SUMS.txt'),'utf8')
    archive=R/(dest.name+'.zip');assert not archive.exists()
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in sorted(dest.rglob('*')):
            if p.is_file():z.write(p,p.relative_to(dest).as_posix())
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for p in dest.rglob('*'):
            if p.is_file():assert hashlib.sha256(z.read(p.relative_to(dest).as_posix())).hexdigest()==sha(p)
    report.update(archive_sha256=sha(archive),archive_verified=True)
    (DAY/'监控软件打包核验.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
    print('MONITOR PACKAGE PASS',archive,flush=True)


if __name__=='__main__':main()
