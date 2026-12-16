#!/usr/bin/env python3
"""Merge the four teachers' final pairs and write the nested training sets.

pairs-A: public train + every dev pair
pairs-B: A + curated train
pairs-C: B + routine train

Pairs listed in data/pair-holds.jsonl (id, reason) are left out of every set.
Refuses to overwrite existing outputs.

usage: merge_pairs.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_corpus import TEACHERS  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RUNS = {'A': {'public'}, 'B': {'public', 'curated'}, 'C': {'public', 'curated', 'routine'}}


def read(path):
    return [json.loads(l) for l in Path(path).read_text(encoding='utf-8').split('\n') if l.strip()]


def write(path, rows):
    if path.exists():
        sys.exit(f'{path} exists; refusing to overwrite')
    path.write_text(''.join(json.dumps(r, ensure_ascii=True, sort_keys=True) + '\n' for r in rows), encoding='utf-8')


def main():
    pairs = []
    for t in TEACHERS:
        final = (ROOT / 'runs' / f'full-{t}-final.txt').read_text().strip()
        pairs += read(final)
    holds_path = ROOT / 'data' / 'pair-holds.jsonl'
    holds = {h['id']: h['reason'] for h in read(holds_path)} if holds_path.exists() else {}
    kept = sorted((p for p in pairs if p['id'] not in holds), key=lambda p: p['id'])
    if any(p['split'] not in {'train', 'dev'} for p in kept):
        sys.exit('a pair outside train and dev; refusing')
    write(ROOT / 'data' / 'pairs-all.jsonl', kept)
    counts = {}
    for name, tiers in RUNS.items():
        rows = [p for p in kept if p['split'] == 'dev' or p['metadata']['tier'] in tiers]
        write(ROOT / 'data' / f'pairs-{name}.jsonl', rows)
        counts[name] = {'train': sum(p['split'] == 'train' for p in rows), 'dev': sum(p['split'] == 'dev' for p in rows)}
    print(json.dumps({'pairs': len(pairs), 'held_after_review': len(holds), 'kept': len(kept), 'sets': counts}))


if __name__ == '__main__':
    main()
