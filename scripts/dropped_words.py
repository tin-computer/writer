#!/usr/bin/env python3
"""Count content words a run drops: in both the paraphrase input and the author's original, missing from the output.

A word the input kept and the original had is content the model should carry through.
Reports the mean dropped share per run, by teacher, and the worst items for the last run.

usage: dropped_words.py OUTPUTS.jsonl [OUTPUTS.jsonl ...]
"""
import json
import re
import statistics
import sys

STOP = set('''about after again also because been before being could does doing down during each from have having here
into just like more most much only other over same should some such than that their them then there these they this those
through under until very what when where which while will with would your yours wait yeah okay right think really make
thing things want need going something'''.split())


def words(text):
    return {w for w in re.findall(r"[a-z0-9_']+", (text or '').lower()) if len(w) >= 4 and w not in STOP}


def measure(path):
    rows = [json.loads(l) for l in open(path, encoding='utf-8') if l.strip()]
    out = []
    for r in rows:
        shared = words(r['input']) & words(r['original'])
        lost = sorted(shared - words(r.get('output')))
        out.append({'id': r['id'], 'teacher': r['teacher'], 'shared': len(shared), 'lost': lost,
                    'share': len(lost) / max(len(shared), 1)})
    return out


def main():
    for path in sys.argv[1:]:
        rows = measure(path)
        by = {}
        for r in rows:
            by.setdefault(r['teacher'], []).append(r['share'])
        print(path, 'mean dropped %.3f' % statistics.mean(r['share'] for r in rows),
              {k: round(statistics.mean(v), 3) for k, v in sorted(by.items())})
    for r in sorted(rows, key=lambda r: -r['share'])[:12]:
        print('  %.2f %s %s %s' % (r['share'], r['id'], r['teacher'], ' '.join(r['lost'][:12])))


if __name__ == '__main__':
    main()
