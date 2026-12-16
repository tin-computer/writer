#!/usr/bin/env python3
"""Score the one untouched run: the paraphrase input and the model output against the author's
original, with dev_compare's measures, raw and after the guard.

usage: final_compare.py MANIFEST.jsonl OUTPUTS.jsonl
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dev_compare import dist, grouped, norm, read  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit'))
from vk_guard import guard  # noqa: E402


def row(r, out):
    return {'id': r['id'], 'teacher': r['teacher'], 'tier': r['tier'],
            'dist': dist(out, r['original']), 'words': dist(norm(out), norm(r['original'])), 'moved': dist(out, r['input']),
            'copy': out == r['input'], 'length': len(out.split()) / max(len(r['original'].split()), 1)}


def main():
    manifest = {r['id']: r for r in read(sys.argv[1])}
    outputs = read(sys.argv[2])
    assert {o['id'] for o in outputs} == set(manifest), 'outputs do not cover the manifest'
    rows = [manifest[o['id']] for o in outputs]
    guarded = [guard(r['input'], o['output']) for r, o in zip(rows, outputs)]
    print(json.dumps({
        'paraphrase_input': grouped([row(r, r['input']) for r in rows]),
        'model': grouped([row(r, o['output']) for r, o in zip(rows, outputs)]),
        'model_guarded': grouped([row(r, g[0]) for r, g in zip(rows, guarded)]),
        'guarded': [{'id': r['id'], 'reason': g[1]} for r, g in zip(rows, guarded) if g[1]],
    }, indent=1))


if __name__ == '__main__':
    main()
