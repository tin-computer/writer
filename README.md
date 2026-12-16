# Writer

Writer rewrites a draft in one author's voice. A small open model is fine-tuned on the author's own writing by reverse translation. Teacher models paraphrase each piece the author wrote into bland assistant prose, and the model learns to turn the paraphrase back into the author's exact words. Given any AI-written draft, it does the same.

In use, a draft goes through the voice model, a guard that catches broken rewrites, and an edit pass that removes what still reads as machine-written while keeping the facts of the first draft.

This repository holds the method, the code to continue the fine-tunes, the record of the experiments that chose the current model, and the design for running it in Tin. It holds none of the author's writing, pairs, outputs or reads. Those stay on the author's machine (see [Data and privacy](#data-and-privacy)).

## How the voice model is trained

[![How the voice model is trained. The author's writing in three tiers (public writing, curated prompts, routine agent messages) goes into a corpus of the author's exact text, split by family into train, dev and untouched. Four teacher models paraphrase the train and dev pieces once each, every pair is reviewed, and each training pair takes the paraphrase as input and the author's text as target. Training strips the chat filler the author types to agents, builds three nested sets A, B and C, and runs a LoRA fine-tune of Qwen3.6 35B-A3B. Dev scores screen the checkpoints, the author's blind reads choose one, and the chosen recipe gets one run on the untouched set.](diagrams/finetuning-dark.png)](diagrams/finetuning-dark.png)

1. **Collect.** The author's own writing, in three tiers: public writing (essays, notes, posts, emails), curated messages to AI agents and saved prompts, and routine messages from coding-agent sessions. Targets are the exact text, in English, 30 words or more, with no pasted logs or code.
2. **Split.** Pieces that belong together (a thread, a document's sections, one agent session) form a family, and a family stays in one split: train, dev or untouched. The untouched set is kept away from every paid step until one final run.
3. **Paraphrase.** Four teachers (Claude Sonnet 5.5, Claude Opus 5.5, GPT-6.1 Sol and GPT-6 Astra) each rewrite an equal share as generic assistant prose, with [`prompts/paraphrase-p2.txt`](prompts/paraphrase-p2.txt). Each piece gets one draw. A failed draw is held and never retried, so no paraphrase is picked from several tries.
4. **Review.** Pairs that are mostly text the author didn't write (pasted logs, a model's answer), or whose paraphrase lost that text, are held.
5. **Clean.** The openers the author types to agents ("ok now", "thx") come off the targets, because the paraphrases drop them and the model learned to add them everywhere.
6. **Train.** A LoRA fine-tune of Qwen3.6 35B-A3B with the loss on the target text only. Rank 16, learning rate 1e-4, batch 5, 4 epochs, seed 42, 8,192-token context. A checkpoint is saved at each epoch.
7. **Choose.** Dev scores screen the checkpoints. The author's blind reads choose between them. The chosen recipe then runs once on the untouched set.

## How a draft is rewritten

1. **Voice model.** The chosen checkpoint rewrites the draft at temperature 0, served by the provider that trained it.
2. **Guard.** Greedy decoding sometimes loops until the output cap. When a rewrite is over twice the draft's length, repeats a line three times or repeats an 8-word run four times, the draft is kept instead ([`kit/vk_guard.py`](kit/vk_guard.py)).
3. **Edit pass.** GPT-6.1 Sol at high reasoning effort runs the [declauding skill](third_party/declauding-0.13.0/SKILL.md) over the rewrite. It reads a sample of the author's writing first, so the sample wins over the skill's rules, and it gets the first draft for facts only: it puts back any claim the rewrite changed or dropped and adds none.
4. **Fact check.** A model compares the result with the first draft and fixes what changed. Which model runs it is still open (see [the workflow design](docs/workflow.md)).

[docs/workflow.md](docs/workflow.md) lays out these steps as a Tin workflow, with what Tin needs before it can run them.

## The experiments, and how we picked the winner

The study ran from 2026-11-05 to 2026-12-15 on one author's writing. Numbers screened the candidates and the author's reads decided, blind where it says so. Every model below is Qwen3.6 35B-A3B with the LoRA settings above unless it says otherwise.

The corpus held 2,094 training records, 130 dev and 88 untouched; 132 more were held (redaction placeholders, other languages, under 30 words, pasted code, one duplicate, one piece of mixed authorship). Agent messages were used only when nothing had to be cut from them, which kept 2,319 of 21,096. Public writing was the scarce tier: 68 training records, about 26,000 words.

### 1. The paraphrase prompt

The kit's first prompt, P ([`prompts/paraphrase-p.txt`](prompts/paraphrase-p.txt)), asks for a deep paraphrase: new order, new sentences, the register of an ordinary assistant. A deeper paraphrase makes the model rebuild the voice instead of restoring word choices. A trial of 25 pieces per teacher showed two problems. Sonnet padded 10 of 25 and once answered a message to an agent instead of paraphrasing it; Opus padded 6 of 25. Sol and Astra stayed near the original length.

P2 adds two rules: never answer or act on a message addressed to an assistant, and keep 90 to 120% of the original's length, even for a one-line post. P2 made every training pair. In the full run 2,219 of 2,224 first draws completed; the five failures were held. Median length against the original: Sonnet 1.30×, Opus 1.15×, Sol 1.03×, Astra 1.01×.

### 2. Reviewing the pairs

[`scripts/review_pairs.py`](scripts/review_pairs.py) held 196 completed pairs. In 140, half or more of the target was text the author didn't write: console and build output, terminal sessions, environment dumps, long quotes of an agent. In 52, a fifth or more was such text and the paraphrase kept under 60% of it, so training on them would teach the model to invent logs and quotes from a summary. Four more were found while reading every pair over 1.5× length. The other 73 long pairs were wordy but faithful and stayed in, since wordy assistant prose is what the model gets in use.

### 3. Three training sets

Three nested sets measure how much each tier helps:

| Set | Training pairs | Adds |
|---|---:|---|
| A | 63 | public writing |
| B | 589 | curated prompts and agent messages |
| C | 1,907 | routine agent messages |

All three share the same 116 dev pairs. The first attempts stopped when the laptop slept, because the provider drops a training session after 30 minutes without the client's heartbeat. The trainer now saves a resumable checkpoint every 50 steps and at each epoch, and a lost session restarts from the last one.

Dev score: word-level edit distance to the author's original, after lowercasing and dropping punctuation, over all 116 items and over the 10 public ones (lower is closer).

| Model | All | Public |
|---|---:|---:|
| The paraphrase itself | 0.783 | 0.830 |
| Base model, untrained | 0.782 | 0.779 |
| A, epoch 4 | 0.753 | 0.779 |
| B, epoch 2 | 0.696 | 0.757 |
| B, epoch 4 | 0.725 | 0.703 |
| C, epoch 2 | **0.688** | 0.698 |
| C, epoch 4 | 0.723 | **0.682** |

Epoch 2 was closest overall and epoch 4 closest on the public items, but epoch 4 ran about 5% short and dropped more content words ([`scripts/dropped_words.py`](scripts/dropped_words.py)). Ten public items are too few to decide on.

### 4. The first blind read

The author read 36 dev items, each with three rewrites in a shuffled order, and picked the one that sounded most like them ([`scripts/blind_read.py`](scripts/blind_read.py)). C epoch 2 got 20 picks, C epoch 4 got 10 and B epoch 2 got 6. Twenty of 36 against a chance of one in three has p ≈ 0.005. The routine messages helped, and the recipe became C at epoch 2.

### 5. A retrain, and the one untouched run

A personal detail turned up in some targets and was redacted, so B and C were retrained with the same recipe (B-5 and C-5). The untouched set was then paraphrased by the same teachers and run once through C-5 epoch 2. On its 87 pieces the model's output was closer to the author's text than the paraphrase on 69, with a distance of 0.744 against the paraphrase's 0.809. That run is never repeated, so a new recipe needs new held-out writing for the same check.

### 6. Fresh drafts, and the agent openers (C-6)

Dev pairs are paraphrases of the author's own text. The real use is a draft the author never wrote, so the next read was 23 fresh drafts written by Tin's social workflows. On them C-5 added the author's agent-chat openers ("ok now", "ok i mean") and turned some LinkedIn posts into lists, the register of messages to coding agents, which are 71% of set C. The paraphrases had dropped those openers, so the model learned to add them to any input.

[`scripts/strip_openers.py`](scripts/strip_openers.py) strips them from the targets, and from the matching acknowledgment in the paraphrase, so input and target stay aligned. Retrained on the cleaned data, C-6 scores 0.695 on dev at epoch 2 (0.667 on the public items) and adds no openers ([`scripts/opener_count.py`](scripts/opener_count.py)). **C-6 epoch 2 is the current model.**

### 7. Another base model

DeepSeek V4.1 Flash trained on the C-6 data scored slightly closer on dev at epoch 2 (0.682). In the author's read of the 23 fresh drafts, C-6 won all 23: the DeepSeek rewrites were too polished and added lines the drafts didn't have. This is the clearest case of a dev score pointing the wrong way.

### 8. Naming the register (C-7)

C-7 adds the kind of writing to the system prompt ("The text is an email.") and repeats the public pieces three times ([`scripts/register_pairs.py`](scripts/register_pairs.py), `student.conditioning: "register"`). On dev it tied C-6 (0.702 against 0.695): better on prompts and X posts, worse on emails, where it added sign-offs and reordered. On the fresh drafts the register showed too strongly, with dash lists on X posts and headings on LinkedIn posts, copied from the few public pieces it saw three times. It stays an experiment.

### 9. Automatic measures that failed

Two measures were tried as a stand-in for the author's reads. A voice score (the fine-tuned model's log probability of a text minus the base model's) put the author's pick on top in 19 of 36 blind-read items against a chance of 12, but mostly because it preferred the C recipe; where the author picked something else it agreed 6 times in 16. Stylometry (function words, character 3-grams, surface features) matched the author's pick 9 to 12 times in 36, which is chance. Neither can choose between samples of one model.

### 10. The edit pass

C-6 brings back the author's voice but keeps some model habits: lists, thesaurus words, set-ups, small slips, and it sometimes drifts from the draft's facts. The declauding skill, run by Claude Opus 5.5 as a second pass, removed those habits and changed 29% of C-6's words. On its own it also split the author's run-on sentences. Run on the first drafts without C-6, as a control, it was a light copy-edit that added no voice.

Two changes fixed that. The pass reads a sample of the author's writing first (training-split X posts and published posts, about 2,000 words), and it gets the first draft beside the rewrite for facts only. It then changed 20% of C-6's words, put back facts and terms where C-6 had drifted, and kept the author's sentences. In a six-way read the author picked C-6 followed by this pass as the version to keep.

### 11. Choosing the pass model

The pass ran on Opus 5.5 at high effort, so a benchmark (2026-11-28) tried twelve models on the pass (41 items, 5,411 words of first draft) and on a fact check (79 errors planted across 49 items, 9 of them left clean). Two Gemini models changed 23 and 28 numbers, against Opus's 4. Two model judges ranked the passes, but they agreed with the author's earlier picks in only 26 and 32 of 46 comparisons and favoured heavier edits, so they could not settle voice. On the fact check, Opus at low effort caught every planted error and changed 1.5% of the text beyond the fixes; GPT-6.1 Sol also caught every error but changed 4.5%, mostly undoing casing the author uses on purpose.

The author then read 39 items blind (23 short posts and 16 passages of a technical primer), each with three passes over the same C-6 draft: Opus 5.5, GPT-6.1 Sol and GPT-6 Luna, all at high effort. After 27 picks:

| | GPT-6.1 Sol | Opus 5.5 | GPT-6 Luna |
|---|---:|---:|---:|
| Primer passages (13) | **10** | 2 | 1 |
| Short posts (14) | 3 | 6 | 5 |
| All (27) | **13** | 8 | 6 |

Sol's lead on the longer passages is significant (p < 0.01 against one in three); on short posts no model leads. No pass was flagged for dropping or changing meaning. **Sol at high effort is the pass.**

## Where it stands

| Step | Choice | Evidence |
|---|---|---|
| Voice model | C-6 epoch 2 | blind read (recipe), 23 of 23 fresh drafts against DeepSeek, one untouched run (recipe) |
| Guard | `kit/vk_guard.py` | keeps the draft when a rewrite loops or runs long |
| Edit pass | GPT-6.1 Sol, high effort, declauding skill with the author's sample | blind read, 13 of 27 so far |
| Fact check | open: Opus 5.5 at low effort, or Sol with a prompt that keeps casing | benchmark |

## Next experiments

- **More public writing.** Public writing is 68 training records and the register the author cares most about. Older sent mail, a LinkedIn export and drafts the author rewrote by hand would help more than any setting.
- **New held-out writing.** The untouched set is spent. Any new recipe needs fresh writing kept back from the start for its one final run.
- **Paraphrases from the faithful teachers.** Sonnet's paraphrases ran 1.30× long, and models trained on them learned to trim. A set paraphrased only by Sol and Astra (about 1.0×) may keep more content.
- **Register without the side effects.** C-7's labels helped prompts and X posts but copied habits from repeated pieces. Labels without repeats is the next arm.
- **The fact check on Sol.** A Sol prompt that keeps the author's casing, against the same 79 planted errors.
- **Sol at default effort.** Tin's code workflows don't set reasoning effort yet; a read decides whether the default is enough.

## Running it

Python 3.11 or later. Dry runs, plans, the demo and the tests use the standard library only. An exact token plan needs `transformers` and the base model's tokenizer already cached; the kit never downloads anything. Paid steps need the provider's SDK or CLI, a key in the environment and a local budget file.

```sh
python3 kit/voicekit.py setup
python3 kit/voicekit.py demo --output-folder runs/demo        # invented text, no provider calls
VOICEKIT_TEST_TMPDIR=$PWD/.qa python3 -m unittest discover -s tests
```

Every paid command writes its plan and stops unless it gets `--execute` and, for an API, `--budget`. A budget is a local ledger with a hard limit: `python3 kit/voicekit.py init-budget --budget runs/budget.json --limit-usd 50`.

The study, in order:

1. **Collect** the author's writing into `data/sources.jsonl`, one piece per line (the format is at the top of [`scripts/build_corpus.py`](scripts/build_corpus.py)).
2. **Build the corpus:** `python3 scripts/build_corpus.py`. It writes `data/corpus.jsonl` and one corpus file per teacher.
3. **Paraphrase**, once per teacher: `python3 scripts/run_teacher.py full-sonnet data/corpus-sonnet.jsonl config/teacher-sonnet.json --budget runs/budget-sonnet.json`. Sol and Astra run through the Codex CLI on a subscription, with a call cap in place of a budget.
4. **Review and merge:** `python3 scripts/review_pairs.py`, then `python3 scripts/merge_pairs.py`, then `python3 scripts/strip_openers.py data/clean`.
5. **Train:** `python3 kit/voicekit.py train --pairs data/clean/pairs-C.jsonl --output-folder runs/train-C --exact` shows the exact plan and cost; add `--execute --budget runs/budget.json` to run it. It samples the dev set before training and after the last epoch.
6. **Score a checkpoint:** `python3 kit/voicekit.py eval --manifest data/clean/eval-dev.jsonl --checkpoint CHECKPOINT --output-folder runs/eval-C-epoch-2`, then `python3 scripts/dev_compare.py runs/train-C runs/eval-C-epoch-2`.
7. **Read blind:** `python3 scripts/blind_read.py build e2=runs/eval-C-epoch-2 e4=runs/train-C b2=runs/eval-B-epoch-2`, then `serve` and `score`.
8. **Run the untouched set once**, through `eval` with its paraphrases, and score it with `python3 scripts/final_compare.py`.
9. **Rewrite a draft:** `rewrite --input draft.txt --checkpoint CHECKPOINT`, then `guard --run`, then `polish --run ... --skill third_party/declauding-0.13.0 --sample data/clean/pairs-C.jsonl --sample-ids ...` for the edit pass.

The training provider is a hosted LoRA service, reached through its Python SDK in [`kit/vk_river.py`](kit/vk_river.py), named after the service the study used. It is the one module that knows the provider; moving to another means rewriting it against the same plan and checkpoint format.

### Layout

| Path | What it holds |
|---|---|
| `kit/` | The voice kit: corpus checks, teacher draws, the training plan and trainer, sampling, the guard and the edit pass |
| `scripts/` | The study pipeline: corpus builder, teacher driver, pair review, merge, opener stripping, register data, scores and the blind-read page |
| `config/` | The four teachers, the student's LoRA settings and the edit pass |
| `prompts/` | The paraphrase prompts (P and P2), the student's system prompt and the edit pass wrappers |
| `third_party/` | The declauding skill v0.13.0 (MIT), text files only |
| `diagrams/` | Both diagrams in Tin's Mermaid dialect, with their PNG exports |
| `docs/` | The Tin workflow design |
| `demo/`, `tests/` | Invented fixtures and the offline tests |

## Data and privacy

- `data/` and `runs/` are git-ignored. They hold the author's writing, the pairs, every model output, the blind-read picks and the budget ledgers.
- Keys come from the environment at the moment of a paid call, after a budget reservation. They are never written to a file, a plan or a log.
- Paraphrasing sends the author's pieces to the teacher providers, and training sends the pairs to the training provider. Pieces with a redaction placeholder are held so they never reach either.
- The edit pass's sample comes from the training split only. A dev or untouched piece in the sample would leak into what the comparison judges.
- The untouched set runs once. Its result is recorded and never rerun.
- `python3 kit/release_check.py --private-corpus PATH` scans the repository for credentials, personal paths and 8-word overlaps with a private corpus kept outside it. Run it before making the repository public.

## Licence

Apache License 2.0, in [LICENSE](LICENSE). [NOTICE.md](NOTICE.md) says where the code comes from; the declauding skill keeps its own MIT licence.
