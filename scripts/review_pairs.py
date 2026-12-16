#!/usr/bin/env python3
"""Write data/pair-holds.jsonl: completed pairs left out of training, each with a reason.

Rules, applied to the four teachers' final pairs:
- mostly_not_theirs: half or more of the target is text the author did not write (pasted logs,
  console or build output, env dumps, a model's response, long quotes of an agent).
- foreign_text_dropped: a fifth or more is such text and the paraphrase kept under 60%
  of it, so training would teach the model to invent it.
- read_in_review: found while reading every pair over 1.5x length; listed in data/review-holds.json
  as {"id": "reason"}.

Refuses to overwrite.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_corpus import TEACHERS  # noqa: E402
from foreign_share import foreign_segments, foreign_share, kept_in  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def main():
    out = ROOT / 'data' / 'pair-holds.jsonl'
    if out.exists():
        sys.exit(f'{out} exists; refusing to overwrite')
    review = ROOT / 'data' / 'review-holds.json'
    read_in_review = json.loads(review.read_text()) if review.exists() else {}
    holds = []
    for t in TEACHERS:
        final = (ROOT / 'runs' / f'full-{t}-final.txt').read_text().strip()
        for line in Path(final).read_text(encoding='utf-8').split('\n'):
            if not line.strip():
                continue
            p = json.loads(line)
            share = foreign_share(p['original'])
            kept = kept_in(p['rewrite'], foreign_segments(p['original'])) if share >= 0.2 else 1.0
            if share >= 0.5:
                rule, reason = 'mostly_not_theirs', f'{share:.0%} of the target is text the author did not write'
            elif kept < 0.6:
                rule, reason = 'foreign_text_dropped', f'{share:.0%} is text the author did not write and the paraphrase kept {kept:.0%} of it'
            elif p['id'] in read_in_review:
                rule, reason = 'read_in_review', read_in_review[p['id']]
            else:
                continue
            holds.append({'id': p['id'], 'teacher': t, 'tier': p['metadata']['tier'], 'split': p['split'], 'rule': rule, 'reason': reason})
    out.write_text(''.join(json.dumps(h, ensure_ascii=True, sort_keys=True) + '\n' for h in holds), encoding='utf-8')
    print(json.dumps({'holds': len(holds)}))


if __name__ == '__main__':
    main()
