# Notice

Writer is released under the Apache License 2.0 (see [LICENSE](LICENSE)), except the declauding skill, which keeps its MIT licence.

## Kit-derived files

These files are adapted from voice-kit, written by Emre (GitHub `aemrebarut`) for Tin, with fixes made during this study:

- everything in `kit/`
- `tests/test_voicekit.py`, `tests/test_polish.py`, `tests/test_register_conditioning.py`, `tests/test_river_native.py` and `tests/test_river_resume.py`
- `demo/` (invented text)
- `prompts/paraphrase-p.txt`, `prompts/system.txt`, `prompts/polish-draft.txt` and `prompts/polish-voice.txt`

They are released here under the Apache License 2.0 with the rest of the repository.

## The declauding skill

`third_party/declauding-0.13.0/` is declauding v0.13.0 by Oskar Austegard, under the MIT licence in that folder. Only its text files are included; they are the instructions for the edit pass. None of its scripts are copied or run.

## Everything else

The study scripts in `scripts/`, `tests/test_pipeline.py`, `prompts/paraphrase-p2.txt`, `config/` and `diagrams/` were written for this study at Tin.

The PNG exports in `diagrams/` are drawn by Tin's diagram renderer in Geist and Geist Mono (SIL Open Font License). `diagrams/render.mjs` screenshots the renderer's SVG at twice its size.

Provider SDKs, CLIs, tokenizers and model weights are separate dependencies under their own terms. None are bundled.
