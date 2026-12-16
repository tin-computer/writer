#!/usr/bin/env python3
"""Blind read: the author picks which of three rewrites of the same paraphrase sounds most like them.

build   writes runs/blind-read/items.json (texts under slots 1-3, shuffled per item) and key.json
        (slot -> candidate). The page only ever receives items.json. Each candidate is a run folder whose
        outputs.jsonl covers the same items, such as two checkpoints and a base model.
serve   serves the page on 127.0.0.1 and saves every pick to runs/blind-read/picks.json. ORIGIN is another
        page origin allowed to save picks, e.g. https://NAME.TAILNET.ts.net from `tailscale serve`.
score   unblinds the picks and tallies them per candidate.

usage: blind_read.py build NAME=RUN_FOLDER NAME=RUN_FOLDER NAME=RUN_FOLDER | serve [PORT [ORIGIN]] | score
"""
import http.server
import json
import os
import random
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / 'runs' / 'blind-read'
PAGE = Path(__file__).resolve().parent / 'blind_read.html'
PICKS = {'1', '2', '3', 'none', 'tie'}
# Other page origins allowed to save picks, such as the tailnet HTTPS name that `tailscale serve` puts in front.
ORIGINS = set()


def read_jsonl(path):
    return [json.loads(l) for l in path.read_text(encoding='utf-8').splitlines() if l.strip()]


def write_json(path, value):
    # Write through a temporary file so a crash never leaves half a picks file.
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def cut(text, limit):
    # A looping output stops at `limit` words, so the page stays readable; the note says so.
    spans = list(re.finditer(r'\S+', text))
    if len(spans) <= limit:
        return text, 0
    return text[:spans[limit - 1].end()], len(spans) - limit


def tiers():
    return {p['id']: p['metadata']['tier'] for p in read_jsonl(ROOT / 'data' / 'pairs-all.jsonl')}


def build(candidates):
    FOLDER.mkdir(parents=True, exist_ok=True)
    if (FOLDER / 'picks.json').exists():
        sys.exit('picks.json exists; building again would reshuffle slots under recorded picks.')
    if len(candidates) != 3:
        sys.exit('The page shows three candidates.')
    tier = tiers()
    runs = {name: {r['id']: r for r in read_jsonl(path / 'outputs.jsonl')} for name, path in candidates.items()}
    first = next(iter(runs.values()))
    ids = list(first)
    if any(set(r) != set(ids) for r in runs.values()):
        sys.exit('Candidate runs cover different items.')
    rng = random.Random(42)
    words = lambda i: len(first[i]['original'].split())
    public = [i for i in ids if tier[i] == 'public' and words(i) <= 400]
    rest = [i for i in ids if tier[i] != 'public' and words(i) <= 400]
    long = [i for i in ids if words(i) > 400]
    for group in (public, rest, long):
        rng.shuffle(group)
    items, key = [], {}
    for i in public + rest + long:
        ref = first[i]
        limit = max(int(2.5 * len(ref['input'].split())), 200)
        names = list(candidates)
        rng.shuffle(names)
        slots = []
        for slot, name in enumerate(names, 1):
            text, extra = cut(runs[name][i]['output'] or '', limit)
            slots.append({'slot': str(slot), 'text': text, 'cut_words': extra})
        key[i] = {str(slot): name for slot, name in enumerate(names, 1)}
        items.append({'id': i, 'original': ref['original'], 'input': ref['input'], 'candidates': slots})
    write_json(FOLDER / 'items.json', items)
    write_json(FOLDER / 'key.json', {'candidates': {k: str(v) for k, v in candidates.items()}, 'slots': key})
    print(len(items), 'items:', len(public), 'public first,', len(rest), 'others,', len(long), 'long ones last')


class Handler(http.server.BaseHTTPRequestHandler):
    def send(self, code, body, kind='application/json'):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/':
            return self.send(200, PAGE.read_bytes(), 'text/html; charset=utf-8')
        if self.path == '/items':
            return self.send(200, (FOLDER / 'items.json').read_bytes())
        if self.path == '/picks':
            path = FOLDER / 'picks.json'
            return self.send(200, path.read_bytes() if path.exists() else b'{}')
        self.send(404, {'error': 'not found'})

    def do_POST(self):
        port = self.server.server_port
        if self.path != '/pick' or self.headers.get('Origin') not in (None, f'http://127.0.0.1:{port}', f'http://localhost:{port}', *ORIGINS):
            return self.send(403, {'error': 'refused'})
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get('Content-Length', 0)), 10000)))
        except ValueError:
            return self.send(400, {'error': 'bad json'})
        ids = self.server.ids
        flags = body.get('flags', [])
        if body.get('item') not in ids or body.get('pick') not in PICKS | {None} or not isinstance(flags, list) or not set(flags) <= {'1', '2', '3'}:
            return self.send(400, {'error': 'bad pick'})
        path = FOLDER / 'picks.json'
        picks = json.loads(path.read_text()) if path.exists() else {}
        picks[body['item']] = {'pick': body['pick'], 'flags': sorted(set(flags)), 'at': time.strftime('%Y-%m-%dT%H:%M:%S%z')}
        write_json(path, picks)
        self.send(200, {'saved': len([p for p in picks.values() if p['pick']])})

    def log_message(self, *args):
        pass


def serve(port, origin=None):
    if origin:
        ORIGINS.add(origin)
    server = http.server.ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.ids = {i['id'] for i in json.loads((FOLDER / 'items.json').read_text())}
    print(f'blind read on http://127.0.0.1:{port}', flush=True)
    server.serve_forever()


def score():
    key = json.loads((FOLDER / 'key.json').read_text())
    picks = json.loads((FOLDER / 'picks.json').read_text())
    tier = tiers()
    names = list(key['candidates'])
    table = {}
    for item, p in picks.items():
        for group in ('all', 'tier:' + tier[item]):
            row = table.setdefault(group, {'read': 0, 'none': 0, 'tie': 0, **{n: 0 for n in names}, **{n + ' flagged': 0 for n in names}})
            if p['pick']:
                row['read'] += 1
                row[key['slots'][item][p['pick']] if p['pick'] in key['slots'][item] else p['pick']] += 1
            for f in p['flags']:
                row[key['slots'][item][f] + ' flagged'] += 1
    result = {'candidates': key['candidates'], 'tally': table}
    write_json(FOLDER / 'score.json', result)
    print(json.dumps(result, indent=1))


if __name__ == '__main__':
    command = sys.argv[1] if len(sys.argv) > 1 else ''
    if command == 'build' and all('=' in a for a in sys.argv[2:]):
        build({name: Path(path) for name, path in (a.split('=', 1) for a in sys.argv[2:])})
    elif command == 'serve':
        serve(int(sys.argv[2]) if len(sys.argv) > 2 else 8765, sys.argv[3] if len(sys.argv) > 3 else None)
    elif command == 'score':
        score()
    else:
        sys.exit(__doc__)
