"""Read-only source review helper; removes comments while retaining line numbers."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'PSC316RK-V12-外机/WELLTHINKER/User'
IN = ROOT / 'PSC330RK-V10-内机/User/UserSrc'


def source(path):
    raw = path.read_bytes()
    for enc in ('utf-8-sig', 'gb18030'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode('gb18030', errors='replace')


def clean(text):
    pattern = r'"(?:\\.|[^"\\])*"|\x27(?:\\.|[^\x27\\])*\x27|//[^\n]*|/\*[\s\S]*?\*/'
    return re.sub(pattern, lambda m: '\n' * m[0].count('\n') if m[0].startswith(('//', '/*')) else m[0], text)


if __name__ == '__main__':
    for spec in sys.argv[1:]:
        board, name, *span = spec.split(':')
        path = (OUT if board == '316' else IN) / name
        if not path.exists():
            path = ROOT / name
        lines = clean(source(path)).splitlines()
        start, end = [int(x) for x in span] if span else (1, len(lines))
        print(str(path.relative_to(ROOT)))
        print('\n'.join(f'{i}: {s}' for i, s in enumerate(lines, 1) if start <= i <= end and s.strip()))
