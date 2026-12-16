#!/usr/bin/env python3
"""Build the kit's corpus from the author's collected writing in data/sources.jsonl.

Each source line is one piece the author wrote, collected by whatever exporter fits it (sent mail, posts,
notes, messages to coding agents):

  {"id": "x-1785", "family": "x-1785", "tier": "public", "text_type": "social_media_post",
   "register": "an X post", "source": "x.com", "text": "...", "language": "en"}

- tier: public (essays, notes, posts, emails), curated (chosen messages to agents, saved prompts) or
  routine (everyday messages to coding agents). The nested training sets A, B and C add one tier each.
- family: pieces that belong together (a thread, a document's sections, one agent session). A family is
  never split across train, dev and untouched.
- register: the kind of writing, in words ("an email"); used by register conditioning, optional.
- hold: optional reason to keep the piece out, such as mixed authorship. It holds the whole family.

Writes data/corpus.jsonl (every record, held ones included), one corpus file per teacher with that
teacher's train and dev records, data/exclusions.jsonl and data/manifest.json. Refuses to overwrite an
existing corpus: frozen data stays frozen, and a new build needs the old files moved aside on purpose.
"""
import hashlib
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
SEED = 20261105
TEACHERS = ['sonnet', 'opus', 'sol', 'astra']   # config/teacher-<name>.json
MAX_EST_TOKENS = 2800          # chars / 3.6; exact native tokenization rechecks later
MIN_WORDS = 30
SPLIT_SHARE = {                 # (dev, untouched) share of families per tier
    'public': (0.15, 0.10),
    'curated': (0.10, 0.08),
    'routine': (0.03, 0.03),
}
# Redaction tags left by an exporter. A target with one would teach the model to write the tag.
PLACEHOLDER = re.compile(r"\[(?:REDACTED|redacted|email|phone number|name|address|link|number|account number|"
                         r"ip address|user id)\]")
IMAGE_REF = re.compile(r'\s*\[Image #\d+[^\]]*\]')
HEADING = re.compile(r'^(?:#+ |\*\*[^*]+\*\*\s*$)')


def est_tokens(text):
    return len(text) / 3.6


def short_hash(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:12]


def split_sections(text):
    """Split at headings, then pack neighbouring sections up to MAX_EST_TOKENS."""
    blocks, current = [], []
    for line in text.splitlines(keepends=True):
        if HEADING.match(line) and current and ''.join(current).strip():
            blocks.append(''.join(current))
            current = []
        current.append(line)
    if current:
        blocks.append(''.join(current))
    packed, buf = [], ''
    for block in blocks:
        if buf and est_tokens(buf + block) > MAX_EST_TOKENS:
            packed.append(buf)
            buf = ''
        buf += block
    if buf:
        packed.append(buf)
    return [p.strip() + '\n' for p in packed if p.strip()]


def record(rid, family, text, src, **meta):
    return {
        'schema_version': 1, 'id': rid, 'source_id': family, 'split': 'train',
        # The kit takes English only and checks every record, held ones too; the source's own language is in
        # metadata, and a piece in another language is held.
        'text': text, 'language': 'en', 'text_type': src.get('text_type', 'other'),
        'subject_labels': [], 'authorship': 'self_attested', 'held': False, 'hold_reason': '',
        'metadata': {'tier': src['tier'], 'source': src.get('source', ''), 'language': src.get('language', 'en'),
                     **({'register': src['register']} if src.get('register') else {}), **meta},
    }


def hold(rec, reason):
    rec.update(held=True, split='held', hold_reason=reason)
    return rec


def records(sources):
    out = []
    for src in sources:
        if src['tier'] not in SPLIT_SHARE:
            sys.exit(f"{src['id']}: tier must be one of {', '.join(SPLIT_SHARE)}")
        text = IMAGE_REF.sub('', src['text']).strip() + '\n'
        family = src.get('family') or src['id']
        # A long piece splits at its headings; its sections share the family, so they stay in one split.
        parts = split_sections(text) if est_tokens(text) > MAX_EST_TOKENS else [text]
        for i, part in enumerate(parts, 1):
            rid = f"{src['id']}-s{i:02d}" if len(parts) > 1 else src['id']
            rec = record(rid, family, part, src, **({'section': i} if len(parts) > 1 else {}))
            out.append(hold(rec, src['hold']) if src.get('hold') else rec)
    return out


RECORD_LEVEL = {'redaction placeholder in target', 'not English', 'too long for one pair even after splitting'}


def apply_holds(records):
    seen = {}
    for rec in records:
        if rec['held']:
            continue
        text = rec['text']
        if PLACEHOLDER.search(text):
            hold(rec, 'redaction placeholder in target')
        elif rec['metadata']['language'] != 'en':
            hold(rec, 'not English')
        elif len(text.split()) < MIN_WORDS:
            hold(rec, f'under {MIN_WORDS} words')
        elif est_tokens(text) > 3400:
            hold(rec, 'too long for one pair even after splitting')
        else:
            norm = ' '.join(text.casefold().split())
            if norm in seen:
                hold(rec, 'duplicate of ' + seen[norm])
            else:
                seen[norm] = rec['id']
    # A record-level hold (placeholder, language, length, duplicate) says nothing about
    # its siblings, so the held record moves to its own family; held records are never
    # paraphrased, trained on or evaluated. A source-level hold keeps the family whole.
    for rec in records:
        if rec['held'] and rec['hold_reason'] in RECORD_LEVEL or rec['hold_reason'].startswith(('duplicate of', 'under ')):
            rec['metadata']['family'] = rec['source_id']
            rec['source_id'] = rec['source_id'] + '--held-' + short_hash(rec['id'])
    held_families = {r['source_id'] for r in records if r['held']}
    for rec in records:
        if rec['source_id'] in held_families and not rec['held']:
            hold(rec, 'family member held')


def assign_splits(records):
    rng = random.Random(SEED)
    by_tier = defaultdict(list)
    for fam in sorted({r['source_id'] for r in records if not r['held']}):
        tier = next(r['metadata']['tier'] for r in records if r['source_id'] == fam)
        by_tier[tier].append(fam)
    size = Counter(r['source_id'] for r in records if not r['held'])
    split_of = {}
    for tier, fams in by_tier.items():
        dev_share, untouched_share = SPLIT_SHARE[tier]
        n_dev = max(1, round(len(fams) * dev_share))
        n_unt = max(1, round(len(fams) * untouched_share))
        # Public writing is scarce: split long pieces always train, and dev and
        # untouched are drawn from single-record families only.
        if tier == 'public':
            for fam in fams:
                if size[fam] > 1:
                    split_of[fam] = 'train'
            fams = [f for f in fams if size[f] == 1]
        rng.shuffle(fams)
        for i, fam in enumerate(fams):
            split_of[fam] = 'dev' if i < n_dev else 'untouched' if i < n_dev + n_unt else 'train'
    for rec in records:
        if not rec['held']:
            rec['split'] = split_of[rec['source_id']]


def assign_teachers(records):
    rng = random.Random(SEED + 1)
    groups = defaultdict(list)
    for rec in records:
        if not rec['held']:
            groups[(rec['metadata']['tier'], rec['split'])].append(rec)
    for key in sorted(groups):
        recs = sorted(groups[key], key=lambda r: r['id'])
        rng.shuffle(recs)
        for i, rec in enumerate(recs):
            rec['metadata']['teacher'] = TEACHERS[i % len(TEACHERS)]


def main():
    corpus_path = DATA / 'corpus.jsonl'
    if corpus_path.exists():
        sys.exit('data/corpus.jsonl exists; frozen data is not overwritten. Move it aside on purpose to rebuild.')
    sources = [json.loads(l) for l in (DATA / 'sources.jsonl').read_text(encoding='utf-8').split('\n') if l.strip()]
    recs = records(sources)
    ids = Counter(r['id'] for r in recs)
    if any(n > 1 for n in ids.values()):
        sys.exit('duplicate ids: ' + ', '.join(i for i, n in ids.items() if n > 1))
    apply_holds(recs)
    assign_splits(recs)
    assign_teachers(recs)

    def write_jsonl(path, rows):
        # ASCII-escaped: the kit splits lines on any Unicode line break
        path.write_text(''.join(json.dumps(r, ensure_ascii=True, sort_keys=True) + '\n' for r in rows), encoding='utf-8')
        path.chmod(0o600)

    write_jsonl(corpus_path, recs)
    for teacher in TEACHERS:
        rows = [r for r in recs if not r['held'] and r['split'] in {'train', 'dev'} and r['metadata']['teacher'] == teacher]
        write_jsonl(DATA / f'corpus-{teacher}.jsonl', rows)
    write_jsonl(DATA / 'exclusions.jsonl', [
        {'id': r['id'], 'source_id': r['source_id'], 'tier': r['metadata']['tier'], 'source': r['metadata']['source'], 'reason': r['hold_reason']}
        for r in recs if r['held']])

    prompt = (ROOT / 'prompts' / 'paraphrase-p2.txt').read_text(encoding='utf-8')
    system = (ROOT / 'prompts' / 'system.txt').read_text(encoding='utf-8')
    counts = Counter((r['metadata']['tier'], r['split']) for r in recs)
    teacher_counts = Counter((r['metadata'].get('teacher'), r['split']) for r in recs if not r['held'])
    manifest = {
        'schema_version': 1, 'seed': SEED, 'built_from': 'data/sources.jsonl',
        'paraphrase_prompt_sha256': hashlib.sha256(prompt.encode()).hexdigest(),
        'system_prompt_sha256': hashlib.sha256(system.encode()).hexdigest(),
        'teachers': {t: f'config/teacher-{t}.json' for t in TEACHERS},
        'runs': {
            'A': 'train records in tier public, plus every dev record',
            'B': 'train records in tiers public and curated, plus every dev record',
            'C': 'all train records, plus every dev record',
        },
        'rules': {
            'targets': 'exact text; image placeholders removed; long pieces split at headings; no other edits',
            'held': f'redaction placeholders, non-English, under {MIN_WORDS} words, too long, duplicates, source holds; families held whole',
            'splits': {k: {'dev': v[0], 'untouched': v[1]} for k, v in SPLIT_SHARE.items()},
        },
        'counts': {f'{t}/{s}': n for (t, s), n in sorted(counts.items())},
        'teacher_counts': {f'{t}/{s}': n for (t, s), n in sorted(teacher_counts.items())},
        'targets': {r['id']: hashlib.sha256(r['text'].encode()).hexdigest() for r in recs if not r['held']},
    }
    (DATA / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print(json.dumps({'records': len(recs), 'counts': manifest['counts'], 'teacher_counts': manifest['teacher_counts']}, indent=1))


if __name__ == '__main__':
    main()
