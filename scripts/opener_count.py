#!/usr/bin/env python3
"""Count agent-chat openers a model adds: outputs that open with a filler run that the input
lacks, and filler words ("ok", "thx", "i mean", ...) that the output has beyond its input.
With a reference manifest (id, original), also the wording distance to those originals.

usage: opener_count.py OUTPUTS.jsonl [REFERENCE.jsonl]
"""
import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dev_compare import dist, norm, read  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit'))
from vk_guard import guard  # noqa: E402
from strip_openers import strip_text  # noqa: E402

WORDS = ['ok', 'okay', 'thx', 'i mean', 'ok now', 'ok so', 'wait', 'hmm', 'nvm', 'ultrathink']


def opens(text):
    return strip_text(text)[2]


def main():
    rows = read(sys.argv[1])
    ref = {r['id']: r['original'] for r in read(sys.argv[2])} if len(sys.argv) > 2 else {}
    added, opened, dists = Counter(), [], []
    for r in rows:
        out, _ = guard(r['input'], r['output'])
        if opens(out) and not opens(r['input']):
            opened.append(r['id'])
        for w in WORDS:
            n = len(re.findall(rf"\b{w}\b", out.lower())) - len(re.findall(rf"\b{w}\b", r['input'].lower()))
            if n > 0:
                added[w] += n
        if r['id'] in ref:
            dists.append(dist(norm(out), norm(ref[r['id']])))
    result = {'outputs': len(rows), 'open_with_filler': len(opened), 'added': dict(added.most_common())}
    if dists:
        result['words_to_reference'] = round(statistics.mean(dists), 3)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
