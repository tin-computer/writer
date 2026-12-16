# The voice_rewrite workflow in Tin

This is the design for running the voice model inside Tin as a private code workflow, `custom.voice_rewrite`. Nothing here is built yet. The steps are the ones the study settled on, run by hand so far: the voice model, the guard, the edit pass and the fact check.

[![The voice_rewrite workflow: a file from Files is split into paragraphs, the voice model rewrites each one, a guard keeps the original paragraph when a rewrite breaks, GPT-6.1 Sol runs the edit pass with the declauding skill and a sample of the author's writing, a model checks the facts against the original, and code checks numbers, links and terms. The result goes to Files for the author to review.](../diagrams/workflow-dark.png)](../diagrams/workflow-dark.png)

Source: [`diagrams/workflow.mmd`](../diagrams/workflow.mmd), in Tin's diagram dialect. Open the image for full size.

## Steps

1. **Read the file.** An agent starts the run over MCP, or the author starts it from the dashboard, with a Markdown file in Files and optional terms and facts to keep. Code splits it into paragraphs, up to 16 per run.
2. **Rewrite.** The voice model rewrites each paragraph, one call per paragraph, at temperature 0 with the training system prompt.
3. **Guard.** Code keeps the original paragraph when a rewrite runs away: over twice the draft's length, a line repeated three times, or an 8-word run repeated four times. This is `kit/vk_guard.py`.
4. **Edit pass.** GPT-6.1 Sol at high reasoning effort runs the declauding skill in embedded mode. It gets the guarded rewrite, the first draft for facts only, and a sample of the author's writing from the training split. This is `kit/voicekit.py polish` with `config/default.json`.
5. **Fact check.** A model compares the result with the first draft and fixes changed claims, numbers, names, links and terms with the smallest edits.
6. **Checks in code.** Numbers, links, bold leads, the given terms and paragraph length. A step that fails keeps the last good text and records why, so a paid run never ends with nothing.
7. **Output.** `name.voice.md` goes to Files, with `name.voice-notes.md` holding the issues found, the checks and the cost. The author approves it or asks for changes. Approving publishes nothing.

Every paid call's usage and cost is recorded once, and a retry reuses that record.

## What Tin needs first

- **A route to the voice model.** Tin's code workflows reach OpenAI and Gemini models today. The voice model is a LoRA checkpoint served by the provider that trained it, so Tin needs a model route to that provider, with its credential kept on Tin's side.
- **The fact check model.** The benchmark picked Opus 5.5 at low effort: it caught every planted error and changed 1.5% of the text beyond the fixes. Tin has no Anthropic route for code workflows. GPT-6.1 Sol also caught every planted error but changed 4.5%, mostly casing the author writes on purpose (a lowercase product name, "pr" for "PR"). A Sol prompt that keeps the casing is untested. If it works, the workflow needs no Anthropic route.
- **Sol's reasoning effort.** The author's blind read compared Sol at high effort. Tin's code workflows don't set reasoning effort, so Sol would run at the provider's default. Either a route sets its effort, or we check Sol at the default against the read first.
