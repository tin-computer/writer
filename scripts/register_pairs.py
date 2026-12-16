#!/usr/bin/env python3
"""Register data (the C-7 experiment): name each record's kind of writing and repeat the public pieces.

Writes, from the cleaned data and without changing any text:
  data/clean/pairs-C-register.jsonl     pairs-C plus metadata.register, and metadata.repeat 3 on public training pieces
  data/clean/eval-dev-register.jsonl    the dev manifest plus each item's register

A record's register comes from its source line (build_corpus.py keeps it in metadata), else from its tier and
text type. The kit appends "The text is <register>." to the system prompt (student.conditioning "register").
usage: register_pairs.py
"""
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dev_compare import read  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BY_TYPE = {'email': 'an email', 'social_media_post': 'a social post', 'academic_prose': 'a published post',
           'personal_statement': 'a published post', 'narrative': 'personal notes', 'other': 'personal notes'}
REPEAT = 3


def register(row):
    meta = row['metadata']
    if meta.get('register'):
        return meta['register']
    if meta['tier'] != 'public':
        return 'a message to a coding agent'
    return BY_TYPE[row['text_type']]


def write(path, rows):
    if path.exists():
        sys.exit(f'{path} exists; refusing to overwrite')
    # The kit's own format: ASCII escapes (str.splitlines breaks on a raw U+2028) and sorted keys.
    path.write_text(''.join(json.dumps(r, sort_keys=True, ensure_ascii=True) + '\n' for r in rows))
    path.chmod(0o600)


def main():
    pairs = read(ROOT / 'data/clean/pairs-C.jsonl')
    out = []
    for row in pairs:
        meta = {**row['metadata'], 'register': register(row)}
        if row['split'] == 'train' and not row['held'] and meta['tier'] == 'public':
            meta['repeat'] = REPEAT
        out.append({**row, 'metadata': meta})
    write(ROOT / 'data/clean/pairs-C-register.jsonl', out)
    byid = {r['id']: r['metadata']['register'] for r in out}
    dev = [{**r, 'register': byid[r['id']]} for r in read(ROOT / 'data/clean/eval-dev.jsonl')]
    write(ROOT / 'data/clean/eval-dev-register.jsonl', dev)

    train = [r for r in out if r['split'] == 'train' and not r['held']]
    words = Counter()
    for r in train:
        words[r['metadata']['register']] += len(r['original'].split()) * r['metadata'].get('repeat', 1)
    total = sum(words.values())
    print('train pairs by register:', dict(Counter(r['metadata']['register'] for r in train)))
    print('train words with repeats:', {k: f'{v} ({v / total:.0%})' for k, v in words.most_common()})
    print('dev:', dict(Counter(r['register'] for r in dev)))


if __name__ == '__main__':
    main()
