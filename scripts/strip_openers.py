#!/usr/bin/env python3
"""Strip agent-chat openers ("ok now", "ok i mean", "thx", "great,") from the training pairs.

The word lists below are one author's habits when typing to coding agents; read your own model's outputs
(scripts/opener_count.py) and edit them to fit yours.

The paraphrases drop these words almost every time, so the model learned to add them to any
input. Only messages to agents (curated and routine) are touched; public writing stays exact.
A run of fillers comes off the start of a message, line or sentence:
- "ok", "thx", "thank you" (not "thank you for"), "i mean", "nvm" and "hmm" go anywhere a
  run can start;
- "great", "perfect", "yes", "wait", "oh" and the like go at a message or line start, and only
  when a comma, stop or another filler follows;
- "now" and "so" go only inside a run, or at a message start before a comma or "i", "let's"...
Numbered answers ("1. yes") are left alone, since there the word is the answer. The rest of
the sentence is kept as written. "ultrathink" goes wherever it stands.

When a message's own opening run goes, the paraphrase loses its matching acknowledgment
("Thanks, ...", "Okay. Next, ..."), so input and target stay aligned. Hashes are recomputed
and metadata.openers_stripped is set; the provenance fields keep what the provider returned.

usage: strip_openers.py OUT_DIR   (reads data/pairs-all.jsonl; writes pairs-{A,B,C}.jsonl,
       eval-dev.jsonl and changes.jsonl; refuses to overwrite)
"""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = {'A': {'public'}, 'B': {'public', 'curated'}, 'C': {'public', 'curated', 'routine'}}

ALWAYS = r"ok(?:ay|ey|i|k)?|thx|thnx|tysm|ty|(?:thanks|thank you)(?: so much| a lot)?\b(?![ \t]+(?:so much[ \t]+|a lot[ \t]+)?for\b)|i mean|nvm|hmm+|hm|uh|um|alright|aight"
SOFT = r"great|perfect|nice|cool|awesome|amazing|wow|yes|yeah|yep|yup|sure|oh|wait|well|got it|sounds good"
TAIL = r"[ \t]*[,.!:;…—–-]*[ \t]*"
ALWAYS_RE = re.compile(rf"(?:{ALWAYS})\b{TAIL}", re.I)
SOFT_RE = re.compile(rf"(?:{SOFT})\b(?=[ \t]*(?:[,.!:;…—–-]|$|\n|(?:{ALWAYS}|{SOFT}|now|so)\b)){TAIL}", re.I)
# "wait for the build" and "now that we have" are content; only a filler "now"/"so" goes.
RUN_RE = re.compile(rf"(?:now|so)\b{TAIL}", re.I)
LEAD_RE = re.compile(r"(?:now|so)\b[ \t]*,[ \t]*|now\b[ \t]+(?=(?:i|let's|lets|please|can|could|we|you|one)\b)", re.I)
STARTS = re.compile(r"(?:^|(?<=\n)|(?<=[.!?])[ \t]+)(?=\S)")
LIST = re.compile(r"[ \t]*(?:[-*•][ \t]*)?(?:\(?[0-9a-z]{1,3}[.)][ \t]*)+", re.I)
AGENT_TIERS = {'curated', 'routine'}
ULTRA = re.compile(r"\bultrathink\b[ \t]*(?:\[[^\]\n]*\][ \t]*)?(?:[,.][ \t]*|and[ \t]+)?", re.I)

ACK_IN = re.compile(
    r"(?:(?:okay|ok|alright|all right|great|perfect|nice|excellent|wonderful|awesome|thanks|thank you|"
    r"got it|understood|sounds good|that sounds good|that works|agreed|good|fine)"
    r"(?:,? thanks| thank you| so much)?[ \t]*[,.!:;—–-]+[ \t]*)+", re.I)
NEXT_IN = re.compile(r"(?:now|next|so|then)\b,?[ \t]*", re.I)


def run_at(text, i, first, soft):
    """Length of the filler run at text[i:], or 0. first: the message's own opening."""
    j, took = i, False
    while True:
        m = ALWAYS_RE.match(text, j) or (soft and SOFT_RE.match(text, j))
        if not m and (took or first):
            m = (RUN_RE if took else LEAD_RE).match(text, j)
        if not m or m.end() == j:
            break
        j, took = m.end(), True
    return j - i if took else 0


def strip_text(text):
    """Return (stripped text, removed pieces, whether the message's opening went)."""
    removed, out, last, opening = [], [], 0, False
    for m in STARTS.finditer(text):
        i = m.end()
        if i < last:
            continue
        line = text[text.rfind('\n', 0, i) + 1:i]
        if line.strip() and LIST.fullmatch(line):
            continue
        # Still the opening when everything before it was whitespace or already stripped.
        first = not (''.join(out) + text[last:i]).strip()
        n = run_at(text, i, first, first or not line.strip())
        if not n:
            continue
        rest = text[i + n:]
        # A run that eats a whole line or sentence takes its line break with it.
        if not rest or rest[0] == '\n':
            n += 1 if rest[:1] == '\n' else 0
        out.append(text[last:i])
        removed.append(text[i:i + n].strip())
        opening = opening or first
        last = i + n
    out.append(text[last:])
    new = ''.join(out)
    new, k = ULTRA.subn('', new)
    removed += ['ultrathink'] * k
    new = new.lstrip()
    if text[:1].isupper() and new[:1].islower():
        new = new[0].upper() + new[1:]
    return new, removed, opening


def strip_input(text):
    m = ACK_IN.match(text)
    if not m:
        return text, ''
    j = m.end()
    n = NEXT_IN.match(text, j)
    if n and n.end() < len(text):
        j = n.end()
    new = text[j:]
    if not new.strip():
        return text, ''
    return new[0].upper() + new[1:], text[:j].strip()


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def clean(row):
    if row['metadata']['tier'] not in AGENT_TIERS:
        return row, None
    target, removed, opening = strip_text(row['original'])
    rewrite, ack = strip_input(row['rewrite']) if opening else (row['rewrite'], '')
    if not removed and not ack:
        return row, None
    row = {**row, 'text': target, 'original': target, 'original_sha256': sha(target),
           'rewrite': rewrite, 'rewrite_sha256': sha(rewrite),
           'metadata': {**row['metadata'], 'openers_stripped': True}}
    return row, {'id': row['id'], 'tier': row['metadata']['tier'], 'split': row['split'],
                 'removed': removed, 'input_removed': ack}


def write(path, rows):
    if path.exists():
        sys.exit(f'{path} exists; refusing to overwrite')
    path.write_text(''.join(json.dumps(r, ensure_ascii=True, sort_keys=True) + '\n' for r in rows), encoding='utf-8')


def main():
    out = Path(sys.argv[1])
    out.mkdir(mode=0o700, exist_ok=True)
    rows, changes = [], []
    for line in (ROOT / 'data' / 'pairs-all.jsonl').read_text(encoding='utf-8').splitlines():
        if line.strip():
            row, change = clean(json.loads(line))
            rows.append(row)
            if change:
                changes.append(change)
    for name, tiers in RUNS.items():
        write(out / f'pairs-{name}.jsonl', [r for r in rows if r['split'] == 'dev' or r['metadata']['tier'] in tiers])
    write(out / 'eval-dev.jsonl', [
        {'id': r['id'], 'source_id': r['source_id'], 'split': r['split'], 'text_type': r['text_type'],
         'subject_labels': r['subject_labels'], 'teacher': r['provenance']['model'],
         'input': r['rewrite'], 'original': r['original']} for r in rows if r['split'] == 'dev'])
    write(out / 'changes.jsonl', changes)
    print(json.dumps({'pairs': len(rows), 'changed': len(changes),
                      'inputs_changed': sum(bool(c['input_removed']) for c in changes)}))


if __name__ == '__main__':
    main()
