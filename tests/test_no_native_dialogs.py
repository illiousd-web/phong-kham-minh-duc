import re
from pathlib import Path


def test_static_has_no_native_dialog_calls():
    static = Path(__file__).resolve().parents[1] / 'app' / 'static'
    call = re.compile(r'\b(?:confirm|prompt|alert)\s*\(')
    matches = [
        f'{source.relative_to(static)}:{line_no}: {line.strip()}'
        for source in sorted(static.rglob('*'))
        if source.is_file() and source.suffix in {'.js', '.html'}
        for line_no, line in enumerate(source.read_text(encoding='utf-8').splitlines(), 1)
        if call.search(line)
    ]
    assert not matches, '\n'.join(matches)
