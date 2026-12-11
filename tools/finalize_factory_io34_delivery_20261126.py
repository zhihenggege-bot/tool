"""Publish readable MCGS CSV text; archive initial packaging without overwriting."""
import ast
import csv
from build_factory_io34_20261126 import R,OUT

def main():
    p=R/'tools/prepare_factory_io34_monitor_20261126.py';tree=ast.parse(p.read_text('utf8'))
    fun=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main')
    # Reuse only documentation/table generation; never rerun source mutations.
    first=next(i for i,n in enumerate(fun.body) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='table' for t in n.targets))
    names={'R':R,'OUT':OUT,'csv':csv,'labels':('Y00 1#压机','Y01 2#压机','Y02 冷凝风机1','Y03 冷凝风机2','Y04 四通阀1','Y05 四通阀2','Y06 曲轴加热','Y07 双速风机高速')}
    exec(compile(ast.Module(body=fun.body[first:-1],type_ignores=[]),str(p),'exec'),names)
    table=R/'mcgs_hmi/外机1至4工厂点检_地址表_20261126.csv.txt'
    rows=list(csv.reader(table.read_text('utf-8-sig').splitlines()));assert len(rows)==58 and rows[0][1]=='330原始寄存器地址',len(rows)
    bad=R/'mcgs_hmi/外机1至4工厂点检_地址表_20261126.csv'
    if bad.exists():bad.rename(OUT/'initial_protected_csv.bin')
    previous=OUT/'initial_monitor_package';assert not previous.exists();previous.mkdir()
    (R/'监控工具_FFP-2026.11.26b').rename(previous/'delivery')
    (R/'监控工具_FFP-2026.11.26b.zip').rename(previous/'delivery.zip')
    print('READABLE CSV TEXT VERIFIED',len(rows),flush=True)

if __name__=='__main__':main()
