"""Independent stable-interval GPIO versus330 actual-count consistency audit."""
import bisect
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DAY=ROOT/'测试证据/PID零需求板测_V1086_20261202'


def read(path):
    rows=[]
    for line in path.read_text('utf8').splitlines():
        try:rows.append(json.loads(line))
        except json.JSONDecodeError:pass # A current stream may have a partial tail.
    return rows


def audit(report):
    boards={}
    for name in ('330','316_WJ1','316_WJ2'):
        rows=read(DAY/(report.stem+'_'+name+'.jsonl'))
        if not rows:return dict(report=report.name,incomplete=True)
        boards[rows[0]['unit']]=rows
    edge_times=[]
    for u in (1,2):
        for a,b in zip(boards[u],boards[u][1:]):
            if a['gpio'][:2]!=b['gpio'][:2]:edge_times.append(b['t'])
    time_index={u:[r['t'] for r in boards[u]] for u in (1,2)}
    isolated=[];near_edges=[];comm=[]
    for row in boards[0]:
        companions=[]
        for u in (1,2):
            i=bisect.bisect_right(time_index[u],row['t'])-1
            if i<0:break
            z=boards[u][i]
            if abs(z['t']-row['t'])>1:break
            companions.append(z)
        if len(companions)!=2:continue
        gpio=sum(sum(z['gpio'][:2]) for z in companions)
        actual=row['parameters']['119']
        if gpio!=actual:
            distance=min((abs(row['t']-t) for t in edge_times),default=float('inf'))
            event=dict(at=row['at'],actual_count119=actual,GPIO_count=gpio,seconds_from_nearest_compressor_edge=distance)
            (isolated if distance>5 else near_edges).append(event)
        raw=row['symbols']['UnitCommErr']['bytes']
        unit_errors=[int.from_bytes(bytes(raw[2*u:2*u+2]),'little') for u in (1,2)]
        if any(unit_errors):comm.append(dict(at=row['at'],units=unit_errors))
    return dict(report=report.name,completed_report=json.loads(report.read_text('utf8')).get('finished') is not None,
                isolated_actual_count_mismatches=isolated,near_transition_count_mismatches=near_edges,
                configured_unit_communication_errors=comm,stable_actual_count_consistent=not isolated,
                note='Comparisons within5seconds of an actual compressor GPIO edge are retained as transport/scan latency, not asserted exact simultaneity.')


def main():
    results=[audit(p) for p in sorted(DAY.glob('板上复测_*.json'))]
    (DAY/'反馈与GPIO独立核对.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),'utf8')
    for r in results:print(r['report'],'isolated_mismatch',len(r.get('isolated_actual_count_mismatches',[])),
                           'comm_error_samples',len(r.get('configured_unit_communication_errors',[])))


if __name__=='__main__':main()
