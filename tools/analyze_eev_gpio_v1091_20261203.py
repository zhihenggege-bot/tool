"""Decode physical316 ODR capture; associate coil activity with normal PID."""
import csv
import hashlib
import json
import struct
from build_all_comp_alarm_v1091_20261203 import R, DAY

PIN_MAP = [['PC7', 'PC6', 'PD15', 'PD14'], ['PB4', 'PD4', 'PD1', 'PD0']]
LEGAL = {1, 3, 2, 6, 4, 12, 8, 9}


def coils(record):
    _, pb, pc, pd = record
    return [(pc >> 7 & 1) | (pc >> 6 & 1) << 1 | (pd >> 15 & 1) << 2 | (pd >> 14 & 1) << 3,
            (pb >> 4 & 1) | (pd >> 4 & 1) << 1 | (pd >> 1 & 1) << 2 | (pd & 1) << 3]


def main():
    path = max(DAY.glob('板测_*.json'))
    b = json.loads(path.read_text('utf8'))
    assert b.get('sequence_completed') and b.get('restored') and not b.get('error'), b.get('error')
    q = dict(passed=False, source=path.name, gpio_pin_map=PIN_MAP,
        bit_order='bit0=A,bit1=B,bit2=C,bit3=D;sampled ODR high=1', cases=[])
    header = R/'PSC316RK-V12-外机/WELLTHINKER/EEV/eev.h'
    q['gpio_header_sha256'] = hashlib.sha256(header.read_bytes()).hexdigest()
    export = []
    for case in b['eev_gpio_cases']:
        data = (DAY/case['coil_trace']).read_bytes()
        assert len(data) % 20 == 0
        rr = list(struct.iter_unpack('<dIII', data))
        full = [json.loads(s) for s in (DAY/case['trace']).read_text('utf8').splitlines()]
        result = dict(name=case['name'], trace=case['trace'], gpio_trace=case['coil_trace'], stages=[])
        for stage in case['stages']:
            label = case['name']+' running EEV GPIO PID '+stage['stage']
            rows = [z for z in full if z['phase'] == label]
            assert rows
            lo, hi = rows[0]['t'], rows[-1]['t']
            points = [r for r in rr if lo <= r[0] <= hi]
            gaps = [z[0]-a[0] for a, z in zip(points, points[1:])]
            item = dict(stage=stage['stage'], started_at=rows[0]['at'], ended_at=rows[-1]['at'],
                gpio_samples=len(points), max_gpio_sample_gap_s=max(gaps) if gaps else None, channels=[])
            for c in (0, 1):
                current_key = 4+c
                targets = [z['eev'][c] for z in rows]
                positions = [z['eev'][current_key] for z in rows]
                patterns = [coils(r)[c] for r in points]
                transitions = [(a, z) for a, z in zip(points, points[1:]) if coils(a)[c] != coils(z)[c]]
                changes = dict(system=c+1, pins=PIN_MAP[c], distinct_patterns=sorted(set(patterns)),
                    legal_energized_patterns=sorted(set(patterns) & LEGAL), gpio_transitions=len(transitions),
                    first_target=targets[0], last_target=targets[-1], target_min=min(targets), target_max=max(targets),
                    first_position=positions[0], last_position=positions[-1], position_min=min(positions), position_max=max(positions))
                changes['passed'] = True
                if stage['stage'] != 'physical input baseline':
                    changes['passed'] = len(transitions) >= 4 and len(set(patterns) & LEGAL) >= 4
                    if 'opening' in stage['stage']:
                        changes['passed'] &= max(targets) > targets[0] and max(positions) > positions[0]
                    elif 'closing' in stage['stage']:
                        changes['passed'] &= targets[-1] < max(targets) and positions[-1] < max(positions)
                item['channels'].append(changes)
                for a, z in transitions:
                    old, new = coils(a)[c], coils(z)[c]
                    for ch, pin in enumerate(PIN_MAP[c]):
                        before, after = old >> ch & 1, new >> ch & 1
                        if before != after:
                            export.append(dict(monotonic_s=z[0], unit=int(case['name'][-1]), system=c+1,
                                pin=pin, before=before, after=after, observation_gap_s=z[0]-a[0], stage=stage['stage']))
            item['passed'] = all(c['passed'] for c in item['channels'])
            result['stages'].append(item)
        result['passed'] = all(x['passed'] for x in result['stages'])
        q['cases'].append(result)
    q['passed'] = len(q['cases']) == 2 and all(c['passed'] for c in q['cases'])
    (DAY/'EEV实际GPIO独立分析.json').write_text(json.dumps(q, ensure_ascii=False, indent=2), 'utf8')
    with (DAY/'EEV实际GPIO电平变化.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['monotonic_s', 'unit', 'system', 'pin', 'before', 'after', 'observation_gap_s', 'stage'])
        writer.writeheader()
        writer.writerows(export)
    assert q['passed'], q
    print('FOUR EEV CHANNELS ACTUAL GPIO OPEN/CLOSE PID CAPTURE PASS', flush=True)


if __name__ == '__main__': main()
