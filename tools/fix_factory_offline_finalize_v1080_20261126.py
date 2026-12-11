"""Retain normal offline fault processing when factory skips timeout-heavy polls."""
import json
import difflib
import shutil
from build_factory_fix_v1080_20261126 import R,OUT,DAY
from build_normal_stop_v1070_20261119 import inventory

def main():
    dest=OUT/'initial_revision';dest.mkdir()
    shutil.copytree(OUT/'PRODUCTION',dest/'PRODUCTION')
    for n in ('ARM_regression.json','deployment.json'):
        shutil.copy2(DAY/n,dest/n)
    p=R/'PSC330RK-V10-内机/User/UserSrc/modulecontrol.c';raw=p.read_bytes();(dest/'modulecontrol.c').write_bytes(raw)
    a=b'        {ModuleNum++;return;}';z=b'        {goto PSC316ModulePollDone;}'
    assert raw.count(a)==1;raw=raw.replace(a,z)
    a=b'\tif(ModuleNum < ModuleNumSet)';z=b'PSC316ModulePollDone:\r\n\tif(ModuleNum < ModuleNumSet)'
    assert raw.count(a)==1;raw=raw.replace(a,z);p.write_bytes(raw)
    # Keep the reproducible builder equivalent to the final sources.
    p=R/'tools/build_factory_fix_v1080_20261126.py';s=p.read_text('utf8')
    s=s.replace('{ModuleNum++;return;}\\n','{goto PSC316ModulePollDone;}\\n')
    marker="    rep(p,'\\t\\tParameter[base+46] ='"
    assert s.count(marker)==1
    s=s.replace(marker,"    rep(p,'\\tif(ModuleNum < ModuleNumSet)', 'PSC316ModulePollDone:\\n\\tif(ModuleNum < ModuleNumSet)')\n"+marker)
    p.write_text(s,'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')
    diff=[]
    for old in (OUT/'source_backup').rglob('*'):
        if not old.is_file():continue
        name=old.relative_to(OUT/'source_backup')
        diff.extend(difflib.unified_diff(old.read_bytes().decode('gb18030',errors='replace').splitlines(True),(R/name).read_bytes().decode('gb18030',errors='replace').splitlines(True),fromfile=str(name)+' V10.79',tofile=str(name)+' V10.80'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')
    print('Skip costly polls but execute original fault/finalization block',flush=True)

if __name__=='__main__':main()
