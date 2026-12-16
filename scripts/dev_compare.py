#!/usr/bin/env python3
"""Compare a training run's dev outputs before and after training.

For each dev pair, against the author's original:
- dist: word-level edit distance to the original over the longer length (lower is closer)
- words: the same distance after lowercasing and dropping punctuation (wording only)
- moved: the same distance from the paraphrase input (how far the output moved)
- copies: outputs identical to the input
- length: output words over original words (median)
Grouped overall, by input teacher and by tier.

usage: dev_compare.py RUN_FOLDER [RUN_FOLDER ...]
"""
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return [json.loads(l) for l in Path(path).read_text(encoding='utf-8').split('\n') if l.strip()]


def dist(a, b):
    x, y = a.split(), b.split()
    prev = list(range(len(y) + 1))
    for i, wx in enumerate(x, 1):
        cur = [i]
        for j, wy in enumerate(y, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (wx != wy)))
        prev = cur
    return prev[-1] / max(len(x), len(y), 1)


def norm(text):
    return ' '.join(re.findall(r"[\w']+", text.lower()))


def summary(rows):
    if not rows:
        return None
    return {
        'items': len(rows),
        'dist': round(statistics.mean(r['dist'] for r in rows), 3),
        'words': round(statistics.mean(r['words'] for r in rows), 3),
        'moved': round(statistics.mean(r['moved'] for r in rows), 3),
        'copies': sum(r['copy'] for r in rows),
        'length': round(statistics.median(r['length'] for r in rows), 2),
    }


def measure(path, tiers):
    rows = []
    for r in read(path):
        out = r.get('output') or ''
        rows.append({
            'id': r['id'], 'teacher': r['teacher'], 'tier': tiers[r['id']],
            'dist': dist(out, r['original']), 'words': dist(norm(out), norm(r['original'])), 'moved': dist(out, r['input']),
            'copy': out == r['input'], 'length': len(out.split()) / max(len(r['original'].split()), 1),
        })
    return rows


def grouped(rows):
    out = {'all': summary(rows)}
    for key in ['teacher', 'tier']:
        for value in sorted({r[key] for r in rows}):
            out[f'{key}:{value}'] = summary([r for r in rows if r[key] == value])
    return out


def main():
    tiers = {p['id']: p['metadata']['tier'] for p in read(ROOT / 'data' / 'pairs-all.jsonl')}
    paraphrase = None
    report = {}
    for folder in map(Path, sys.argv[1:]):
        # Only the first folder needs a baseline; eval folders have outputs alone.
        if paraphrase is None:
            base = measure(folder / 'baseline-outputs.jsonl', tiers)
            # The paraphrase itself, as a reference: how far the input is from the original.
            paraphrase = grouped([dict(r, dist=dist(o['input'], o['original']), words=dist(norm(o['input']), norm(o['original'])), moved=0.0, copy=True,
                                       length=len(o['input'].split()) / max(len(o['original'].split()), 1))
                                  for r, o in zip(base, read(folder / 'baseline-outputs.jsonl'))])
            report['paraphrase_input'] = paraphrase
            report['baseline'] = grouped(base)
        trained = folder / 'outputs.jsonl'
        if trained.exists():
            report[folder.name] = grouped(measure(trained, tiers))
    print(json.dumps(report, indent=1))


if __name__ == '__main__':
    main()
