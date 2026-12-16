#!/usr/bin/env python3
"""Run one teacher's first draws to completion through the kit.

The kit stops at the first failed draw and refuses to retry it. This driver holds
each failed record (reason logged in runs/<name>-held.jsonl), then starts a fresh
run folder; completed draws come from the shared first-draw registry and cost no
new calls. It never retries a failed draw.

usage: run_teacher.py NAME CORPUS CONFIG [--budget PATH]
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit'))
from vk_common import config_at, digest, text_hash  # noqa: E402


def arm(row, config):
    teacher = config['teacher']
    return digest({'id': row['id'], 'source': text_hash(row['text']), 'prompt': text_hash(config['_paraphrase_prompt']),
                   'provider': teacher['provider'], 'model': teacher['model']})


def main():
    name, corpus, config_path = sys.argv[1:4]
    budget = sys.argv[sys.argv.index('--budget') + 1] if '--budget' in sys.argv else None
    config = config_at(config_path)
    registry = (Path(config['_config_path']).parent / config['first_draw_registry']).resolve()
    rows = [json.loads(l) for l in Path(corpus).read_text(encoding='utf-8').split('\n') if l.strip()]
    held_log = ROOT / 'runs' / f'{name}-held.jsonl'
    held = {json.loads(l)['id'] for l in held_log.read_text().split('\n') if l.strip()} if held_log.exists() else set()
    attempt = 0
    while True:
        attempt += 1
        live = [r for r in rows if r['id'] not in held]
        folder = ROOT / 'runs' / f'{name}-{attempt:02d}'
        part = ROOT / 'runs' / f'{name}-{attempt:02d}.corpus.jsonl'
        part.write_text(''.join(json.dumps(r, ensure_ascii=True, sort_keys=True) + '\n' for r in live), encoding='utf-8')
        cmd = [sys.executable, str(ROOT / 'kit' / 'voicekit.py'), 'paraphrase', '--corpus', str(part),
               '--config', config_path, '--output-folder', str(folder), '--execute']
        if budget:
            cmd += ['--budget', budget]
        out = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
        result = json.loads(out.stdout.strip().splitlines()[-1]) if out.stdout.strip() else {'status': 'no_output', 'stderr': out.stderr[-500:]}
        print(json.dumps({'run': folder.name, 'items': len(live), **result}), flush=True)
        if result.get('status') == 'completed':
            (ROOT / 'runs' / f'{name}-final.txt').write_text(str(folder / 'pairs.jsonl') + '\n')
            return 0
        failed = []
        for r in live:
            claim = registry / (arm(r, config) + '.json')
            if claim.exists() and json.loads(claim.read_text()).get('status') != 'completed' and r['id'] not in held:
                failed.append(r['id'])
        if not failed:
            print(json.dumps({'run': folder.name, 'stopped': 'refused without a failed draw; not continuing', 'reason': result.get('reason')}), flush=True)
            return 2
        with held_log.open('a') as log:
            for rid in failed:
                held.add(rid)
                log.write(json.dumps({'id': rid, 'run': folder.name, 'reason': 'teacher first draw failed or unknown; held, never retried'}) + '\n')


if __name__ == '__main__':
    sys.exit(main())
