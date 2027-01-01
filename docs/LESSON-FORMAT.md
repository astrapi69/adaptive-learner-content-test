# Lesson format: local summary

> **The canonical, test-validated format reference is the engine's**
> **[`docs/lesson-format.md`](https://github.com/astrapi69/learn-content-engine/blob/main/docs/lesson-format.md)**
> (every JSON example there is validated by the engine's test suite, so it
> cannot rot). This page is a convenience summary for people forking this
> starter kit; on any conflict the engine reference wins, and this page must
> not diverge from it. The bundled, pinned schema lives in
> [`../schema/`](../schema/) (version in
> [`../schema/engine-version.txt`](../schema/engine-version.txt)).

This is a field-by-field summary of the lesson format used by this repository.
Lessons that follow it pass `scripts/validate_content.py` and load in the
Adaptive Learner app.

The lesson format is **one JSON file per lesson**: this is what the app loads
and the validator checks. It is summarised below.

New to this? Start with [GETTING-STARTED.md](GETTING-STARTED.md) and copy a
[template](../templates/).

---

## Where files live

```
sets/<source_language>/<set-folder>/
  manifest.yaml          # the set: id, title, version, lesson_count, lesson list
  lessons/
    01-....json          # one JSON file per lesson
manifest.yaml            # root: lists every set
```

- **Language sets** live at `sets/<source>/<target>-<level>/`
  (e.g. `sets/en/es-a1/`: Spanish for English speakers, level A1).
- **Non-language sets** (e.g. psychology, programming) use a topic folder name
  (e.g. `sets/de/psych-intro/`), because material and explanation share one
  language.

## A lesson file (top level)

```jsonc
{
  "id": "01-greetings",            // kebab-case; match the filename (without .json)
  "title": "Greetings",            // shown in the app
  "description": "…",              // one or two sentences
  "target_language": "es",         // BCP 47 tag, the language being LEARNED
  "source_language": "en",         // BCP 47 tag, the explanation language
  "domain": "language",            // "language" (default) | "psychology" | "programming" | …
  "estimated_minutes": 10,         // integer
  "cards": [ … ],                  // see below
  "steps": [ … ]                   // theory + exercises, in display order
}
```

Rules:

- For **`domain: language`**, `target_language` **must differ** from
  `source_language`.
- For **non-language domains**, `source_language == target_language` is expected
  and allowed.
- Write accents and umlauts as **real UTF-8 characters** (`á é í ó ú ñ ü ä ö ß`),
  not ASCII substitutes (`ae`, `ss`, …).

## Cards

A card is one fact (a word, a term, a Q/A, a code snippet).

```jsonc
{
  "id": "gracias",                 // unique, kebab-case; exercises reference it
  "front": "gracias",              // language: TARGET word | knowledge: term/question
  "back": "thank you",             // language: SOURCE gloss | knowledge: definition/answer
  "notes": "Optional note (Markdown), in the source language.",
  "media_type": "text",            // "text" (default) | "code" | "formula" | "diagram"
  "difficulty": 1,                 // optional, 1–5
  "tags": ["greetings"],           // optional
  "hint": "Optional hint."         // optional
}
```

**Code cards** (schema v1.3) add:

```jsonc
{
  "id": "py-print",
  "front": "print()",
  "back": "Prints text to the console.",
  "media_type": "code",
  "code_snippet": "print('Hello')",
  "code_language": "python",
  "expected_output": "Hello"
}
```

Don't leave `front` or `back` empty.

## Steps: theory and exercises

`steps` is a flat, ordered list. Two kinds:

### Theory

```jsonc
{ "id": "intro", "type": "theory", "title": "…", "body": "# Markdown here\n…" }
```

`body` is Markdown (headings, lists, tables, blockquotes). At least **one**
theory step is required per lesson.

### Exercise (wrapper)

```jsonc
{
  "id": "ex-match",
  "type": "exercise",
  "title": "…",
  "exercise": { "id": "ex-match", "type": "matching", … }   // inner id repeats the wrapper id
}
```

The inner `exercise` object's `type` picks one of the six exercise types below.
Most carry `card_ids` (the cards they draw on) and a `direction`.

**`direction`** (productive vs receptive):
- `source_to_target`: learner produces the target language (harder).
- `target_to_source`: learner recognises/translates into the source (easier).

**`variables`** (schema v1.14, optional, any exercise type): makes one
authored exercise stand for many concrete instances. Each entry is sampled
(`min`/`max`, optional `step`) or computed (`expression` over earlier
entries, optional `tolerance`); any string field of the exercise may
reference one as `{{name}}`, and the app draws, computes and substitutes per
attempt. Only an exercise that declares `variables` is parametric: without
it, `{{` is ordinary text (a lesson about Jinja2 templates is not
parametric). Rules and a full example: `docs/lesson-format.md`, section
"Variables (parametric exercises)", in the engine repo.

## The six exercise types

Since schema 1.7 the engine additionally defines an opt-in `ext:` namespace
for extension exercise types (see `docs/extensions.md` in the engine repo);
this content repo uses core types only.

### matching
```jsonc
{ "type": "matching", "prompt": "…", "card_ids": [ … ],
  "pairs": [ {"left": "hola", "right": "hello"}, … ],   // >= 3 pairs
  "direction": "target_to_source" }
```

**`from_cards`** (schema v1.5): set `"from_cards": true` and **omit** `pairs`
to avoid repeating definitions that already live in the cards. The engine
derives the pairs from the referenced `card_ids` (left = card `front`,
right = card `back`). Requires non-empty `card_ids` and forbids an explicit
`pairs` list; the >= 3 minimum then applies to the derived pairs, i.e. the
`card_ids`.

```jsonc
{ "type": "matching", "prompt": "…",
  "card_ids": ["hola", "gracias", "adios"],   // >= 3, pairs are derived from these cards
  "from_cards": true,
  "direction": "target_to_source" }
```

### free_text
```jsonc
{ "type": "free_text", "prompt": "Translate: thank you", "card_ids": [ … ],
  "accept": ["gracias", "Gracias"],        // >= 2 accepted answers
  "hint": "…",
  "distractors": ["hola", "por favor"],    // optional: plausible wrong answers
  "direction": "source_to_target" }
```

Case is not an error. An exercise that teaches case (capitalisation)
declares `"case_sensitive": true` (schema 1.19), and the app then grades
it in case. No distractor may also be an accepted answer
(`E-FREETEXT-DISJOINT`); they are compared without case unless the
exercise declares `case_sensitive`, so `i am Anna` can be a distractor
for `I am Anna` only there.

### cloze
```jsonc
{ "type": "cloze", "prompt": "…", "card_ids": [ … ],
  "sentence": "Un café, ___ .",            // ___ marks the gap
  "blanks": [ {"accept": ["por favor"]} ],
  "cloze_mode": "type",
  "hint": "…" }
```

`"cloze_mode": "tiles"` gives the learner a word bank instead of input
fields: the first `accept` entry of every blank plus `distractors`,
shuffled. With `examples` (sentences shown before the answer) it is a
pattern drill; `ex-drill-al-a-la` in the lesson `10-stadt-wegbeschreibung`
of the set `de/es-a1` in adaptive-learner-content is one. App versions up
to 2.19.0 do not know this mode: the server refuses the whole lesson, the
browser version shows input fields.

### word_tiles
```jsonc
{ "type": "word_tiles", "prompt": "Build: Hello, thank you", "card_ids": [ … ],
  "tiles": ["Hola", "gracias"],            // the correct sequence (the app shuffles)
  "hint": "…",
  "direction": "source_to_target" }
```

### picture_choice
```jsonc
{ "type": "picture_choice", "prompt": "Which word means 'goodbye'?", "card_ids": [ … ],
  "images": [
    {"src": "assets/img/adios.png", "label": "adiós", "is_correct": "true"},  // exactly one correct
    {"src": "assets/img/hola.png",  "label": "hola"},
    … ],
  "hint": "…",
  "distractors": ["hola", "gracias"],      // optional: the images not marked correct are the distractors
  "direction": "target_to_source" }
```

`is_correct` is the string `"true"` on exactly one image. Image files are
optional in practice (the label text is what's shown); use `assets/img/<name>.png`
paths as elsewhere in the repo.

### multiple_choice
```jsonc
{ "type": "multiple_choice", "prompt": "Which number is prime?",
  "options": [
    {"text": "7", "correct": true},          // exactly one correct (single mode)
    {"text": "8"},
    {"text": "9"}
  ],
  "card_ids": [ … ],
  "hint": "…" }
```

First-class text multiple choice (schema v1.6). `options` is a list of
`{text, correct?}`; at least two options, option texts must be unique (the
text IS the option). `multiple` picks the mode:

- **`multiple: false`** (default): single choice, exactly **one** option
  carries `"correct": true` and the learner picks one.
- **`multiple: true`**: "select all that apply", at least **one** option is
  correct; graded by exact-set match, no partial credit (the same contract
  as `cloze` `multiselect`).

Correctness is a per-option flag, so there are no separate accept/distractor
lists. `multiple_choice` **coexists** with the legacy `cloze`
`select`/`multiselect` vehicle; existing cloze-based multiple choice stays
valid.

## Validation rules (the quality gate)

Two gates run on every pull request. The **engine gate**
(`scripts/validate_with_engine.mjs`, the `Engine conformance` workflow, `make
lint` locally) applies every rule about the content itself: the pinned
learn-content-engine's validity rules and, for a valid lesson, its quality
minimums (`validateLessonQuality`). Per lesson:

| Rule | Minimum |
|---|---|
| exercises | ≥ 5, unless `"purpose": "bridge"` |
| distinct exercise types | ≥ 2, unless `"purpose": "quiz"` or `"bridge"` |
| theory steps | ≥ 1 |
| `free_text` accepts | ≥ 2 |
| `matching` pairs | ≥ 3 (explicit, or the cards `from_cards` names) |
| `picture_choice` | exactly one `is_correct: "true"` |
| `multiple_choice` options | ≥ 2, no duplicate option texts |
| `multiple_choice` correct count | exactly 1 (single) / ≥ 1 (`multiple: true`) |
| card, step and exercise ids | unique within the lesson, each kind on its own |
| language tags | well-formed BCP 47 (`gsw`, `pt-BR` are fine; `en_US` is not) |

A lesson's optional `purpose` says what it is for: `practice` (the default),
`bridge` (an introduction or part divider that carries theory and leads over)
or `quiz` (a check of what was taught). The engine also warns, without
blocking, on a non-canonical language tag (`deu` for `de`), a language set
whose source and target are one language or that has no `title_native`, and
card backs written in another script than the source language. The full
catalog is in the engine's
[rule catalog](https://github.com/astrapi69/learn-content-engine/blob/main/docs/lesson-format.md#rule-catalog).

The **structure gate** (`scripts/validate_content.py`) checks what the engine
cannot see: the lesson shape against the mirrored schema, the correct `path`
for the domain, and every lesson listed in the set manifest's
`metadata.lessons` existing and parsing.

## Registering a set

`sets/<…>/manifest.yaml`:

```yaml
schema_version: '1.7'
name: My Set
sets:
  - id: my-set-from-en
    title: My Set
    target_language: es
    source_language: en
    level: A1
    path: sets/en/my-set
    version: '1.0.0'
    lesson_count: 1
    domain: language
metadata:
  author: your-handle
  license: CC-BY-SA-4.0
  lessons:
    - 01-greetings.json
```

Then add the same set block to the **root** `manifest.yaml` under `sets:`, plus
the set's `description`. If the README lists the sets, add a row there too (and
keep a totals line in sync where the README has one).

A set is described twice, so each field has one home:

- The **root** entry carries the `description`. Write it there only; a reader
  of the set manifest inherits it, so a second copy can only drift. A copy in
  the set manifest is flagged (`W-MANIFEST-DESCRIPTION-COPY`, engine 0.42.0),
  also an identical one.
- The **set manifest** carries the lesson list (`metadata.lessons`).
- Every other field appears in both and must be **identical**: `title`,
  `title_native`, `tags`, `visibility`, `version`, `lesson_count` and the
  rest. `make lint` compares the two entries of every set
  (`validateManifestPair`, `MANIFEST-ENTRY-MISMATCH`).
- A change to a lesson of an existing set raises the set's `version`, in both
  manifests: an installed set fetches changed lessons only when its version
  changes. On a pull request `set-versions.yml` fails when files under
  `<path>/lessons/` changed and the root entry's version is not higher than
  on the base (`python scripts/check_set_versions.py --base origin/main`).
  How big a step the change deserves stays your call.
- Leave the lesson count out of the `title` and `description` prose, or keep
  it equal to `lesson_count`: a digit count that differs is flagged
  (`W-LESSON-COUNT-CLAIM`).

Run `python scripts/validate_content.py` until it prints
`All N set(s) passed validation.`

## Evaluating a lesson run (optional)

Without further declaration a consumer scores a lesson run its own way (the
app: percent correct plus stars). A set whose pass mark is part of the
subject, an exam preparation for example, declares it with an `evaluation`
block on the set entry (schema 1.15). Like every field but `description`, it
goes into **both** manifests, identically:

```yaml
    evaluation:
      scheme: pass_fail      # percent (default) | pass_fail | grades
      pass_percent: 60       # 0-100, a run at the mark passes
      title: Theorieprüfung  # optional, shown instead of a generic wording
```

| Field | Notes |
|---|---|
| `scheme` | `percent` (the default), `pass_fail` (needs `pass_percent`) or `grades` (needs `grades`). |
| `pass_percent` | Integer 0-100, inclusive. Under `percent` an advisory mark. |
| `grades` | At least two rows `{ min_percent, label, label_native? }`; a run earns the row with the highest `min_percent` it reaches. Add a row at 0, or a run below the lowest row earns no grade (`W-EVAL-GRADES-NO-FLOOR`). |
| `report` | `compact` (default) or `detailed`: how much the run summary shows. |
| `title` | Optional name of the evaluation as the learner reads it. |

The engine checks the declaration (`E-EVAL-PASS-MISSING`,
`E-EVAL-GRADES-MISSING`, `E-EVAL-GRADES-DUP`) and, since 0.41.0, maps a run's
percent to the verdict (`gradeFor`), so every consumer draws the same
boundaries. The app shows the author's mark in the exam result of the lesson
summary, in place of the learner's own threshold
([adaptive-learner#3736](https://github.com/astrapi69/adaptive-learner/issues/3736)).
Instead of typing a grade table, copy one from the engine's
[grading presets](https://github.com/astrapi69/learn-content-engine/blob/main/schema/grading-presets.json)
(national school and exam scales, each with its source). A working example
is the `evaluation-pilot` set in
[adaptive-learner-content-test](https://github.com/astrapi69/adaptive-learner-content-test).
Details: the engine reference,
[Evaluation](https://github.com/astrapi69/learn-content-engine/blob/main/docs/lesson-format.md#evaluation).
