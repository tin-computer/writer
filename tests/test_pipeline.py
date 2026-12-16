"""The study scripts on invented text: corpus holds and splits, opener stripping, foreign text and the dev distance."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import build_corpus  # noqa: E402
from dev_compare import dist, norm  # noqa: E402
from foreign_share import foreign_share  # noqa: E402
from strip_openers import strip_input, strip_text  # noqa: E402

WORDS = ' '.join(f'word{i}' for i in range(40))


def source(i, tier='routine', **kw):
    return {'id': f'piece-{i}', 'family': kw.pop('family', f'family-{i}'), 'tier': tier, 'text': f'{WORDS} {i}.', **kw}


class Corpus(unittest.TestCase):
    def build(self, sources):
        recs = build_corpus.records(sources)
        build_corpus.apply_holds(recs)
        build_corpus.assign_splits(recs)
        build_corpus.assign_teachers(recs)
        return {r['id']: r for r in recs}

    def test_record_holds_move_alone_and_source_holds_take_the_family(self):
        sources = [source(i) for i in range(40)]
        sources += [source(40, text='too short for a pair'), source(41, family='family-0', text=f'{WORDS} [phone number]'),
                    source(42, language='tr'), source(43, text=f'{WORDS} 1.'),
                    source(44, family='shared', hold='mixed authorship'), source(45, family='shared')]
        recs = self.build(sources)
        self.assertEqual(recs['piece-40']['hold_reason'], 'under 30 words')
        self.assertEqual(recs['piece-41']['hold_reason'], 'redaction placeholder in target')
        self.assertEqual(recs['piece-42']['hold_reason'], 'not English')
        self.assertEqual(recs['piece-43']['hold_reason'], 'duplicate of piece-1')
        # A record-level hold leaves its family usable; a source hold holds every member.
        self.assertFalse(recs['piece-0']['held'])
        self.assertEqual(recs['piece-45']['hold_reason'], 'family member held')
        self.assertTrue(all(r['language'] == 'en' for r in recs.values()))

    def test_families_stay_in_one_split_and_teachers_share_the_work(self):
        recs = self.build([source(i, family=f'family-{i // 2}') for i in range(200)])
        splits = {}
        for r in recs.values():
            self.assertEqual(splits.setdefault(r['source_id'], r['split']), r['split'])
        self.assertEqual({r['split'] for r in recs.values()}, {'train', 'dev', 'untouched'})
        teachers = [r['metadata']['teacher'] for r in recs.values() if r['split'] == 'train']
        self.assertLessEqual(max(map(teachers.count, build_corpus.TEACHERS)) - min(map(teachers.count, build_corpus.TEACHERS)), 1)

    def test_a_long_piece_splits_at_headings_and_public_sections_train(self):
        long = '\n'.join(f'## Part {i}\n' + ' '.join(['sentence'] * 600) for i in range(4))
        recs = self.build([source('long', tier='public', text=long)] + [source(i, tier='public') for i in range(20)])
        parts = [r for r in recs.values() if r['id'].startswith('piece-long-s')]
        self.assertGreater(len(parts), 1)
        self.assertEqual({r['split'] for r in parts}, {'train'})


class Openers(unittest.TestCase):
    def test_strips_filler_runs_and_keeps_content(self):
        self.assertEqual(strip_text("ok now let's fix the build."), ("let's fix the build.", ['ok now'], True))
        self.assertEqual(strip_text('Hmm ok so i mean the colors are off')[0], 'The colors are off')
        self.assertEqual(strip_text('thx! ultrathink the parser bug')[0], 'the parser bug')

    def test_leaves_content_words_and_numbered_answers(self):
        self.assertEqual(strip_text('now that we have the data, plot it.')[0], 'now that we have the data, plot it.')
        self.assertTrue(strip_text('Great, thanks. wait for the build.\n1. yes\n2. no')[0].endswith('1. yes\n2. no'))

    def test_the_paraphrase_loses_its_matching_acknowledgment(self):
        self.assertEqual(strip_input('Thanks. Next, please fix the build.'), ('Please fix the build.', 'Thanks. Next,'))


class Measures(unittest.TestCase):
    def test_foreign_share_counts_pasted_logs(self):
        log = 'fix this error\nTraceback (most recent call last):\n  at foo.js:12\nERROR: build failed at 2026-11-05 10:00\n'
        self.assertGreater(foreign_share(log), 0.5)
        self.assertEqual(foreign_share('please make the header smaller and keep the colors'), 0.0)

    def test_dist_is_word_edits_over_the_longer_text(self):
        self.assertAlmostEqual(dist('a b c', 'a b d'), 1 / 3)
        self.assertEqual(dist(norm('Hello, World!'), norm('hello world')), 0.0)


if __name__ == '__main__':
    unittest.main()
