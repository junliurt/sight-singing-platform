# Reading jianpu scores from photos with Qwen and Gemma

**Purpose, procedure, results and discussion of the site's score OCR**

*Written 2026-11-04 (Beijing time). Production numbers were collected read-only from the server on 2026-11-04 at about 09:35 Beijing time and cover every upload from launch (2026-10-14) to 2026-11-03. Sources: the code (`看图识谱/score_ocr.py`, `看图识谱/marks.py`, `网站/app.py`, `网站/library.py`), the dev log `网站/开发过程记录.md`, chapters 06, 09, 11, 12, 15 and 23 of this series, `模型部署/部署说明.md`, and the regression results on the server. Chinese version: [24-看图识谱-用Qwen和Gemma读简谱.md](24-看图识谱-用Qwen和Gemma读简谱.md).*

---

## Summary

Church members upload a photo, screenshot or PDF of a hymn written in jianpu (numbered musical notation). To analyse their singing, play the melody and synthesise an AI demo, the site needs that score as structured data: every note's pitch and duration, bars, repeats, lyrics and voice parts. No open-source optical music recognition (OMR) tool reads jianpu, so we built our own.

**Approach.** Two open-weight vision-language models run on our own GPU server (one NVIDIA H200):
- **Qwen3.8-27B-FP8** is the main model;
- **Gemma-4-31B**, quantised to FP8 when it loads, is the reviewer.

They sit inside a pipeline where *the program does the geometry and the arithmetic* (finding lines, counting beats, measuring dots, underlines, arcs and parentheses, placing lyrics). *The models only read digits and describe what they see.* Rows the main model is unsure about go to the second model; rows that are still unsure are re-read by the main model with "thinking" switched on.

**Results.**

| Measure | Result |
|---|---|
| First test score, version 1 (whole image to a cloud model) | about 45% of notes exact |
| Same score, current pipeline | 100% |
| 7-case regression suite | 97.6–100% exact (pitch and duration both right) |
| Production runs that succeeded | 27 of 29 (93%) |
| Time per score | median 6 s, 90th percentile 163 s |
| Uploads later corrected by hand | 6 of 39 (15%) |

**Main lessons.**
1. Most of the accuracy came from giving the model less to do, not from a better model.
2. When errors appeared, they were more often in our own post-processing rules than in what the model read.
3. On a faint, thin-lined scan, a model 15 times larger did worse. The bottleneck was pixels, not model size.
4. The second model's main value is speed: it lets most unsure rows avoid slow think mode. Its contribution to accuracy is small.

---

## 1. Purpose and background

### 1.1 What the site needs, and why

The site compares a member's recording note by note with the score. Without a score file there is nothing to compare against. Before this feature, every new song had to be typed by hand in our text format (`.score.txt`), which only the developer could do.

The output has to be a **score**, not text. A wrong digit is a wrong note that the member hears in the piano playback and sees as a red mark in their feedback. A wrong underline is a wrong rhythm. So "nearly right" is not good enough.

### 1.2 Jianpu in one paragraph

Jianpu writes the scale degrees 1–7 (do to ti) as digits and a rest as `0`. Everything else is marks around the digits:
- **Octave:** a dot above a digit raises it an octave; a dot below lowers it.
- **Duration:** each underline halves the duration; a dash after a note adds one beat; a dot after a note makes it 1.5 times as long.
- **Arcs:** an arc joins notes. Over the *same* note it is a tie (held), over different notes it is a slur (one syllable).
- **Structure:** vertical lines are bar lines; `|:` and `:|` are repeat signs; large parentheses often mark a piano intro or interlude that is not sung.
- **Lyrics** sit under the notes, one syllable per note, sometimes in several verse lines.
- **Choir scores** stack two to four parts (S/A/T/B, or unlabelled rows joined by a bracket).

### 1.3 Why this is hard

Every item below was exposed by a real upload that went wrong:

| Difficulty | Real failure that exposed it |
|---|---|
| Octave dots are tiny | Placed on the neighbouring note, read as augmentation dots, or lost when large |
| Underlines can be very faint | Thin red lines; 1–2 px lines on scans; very faint grey lines |
| Ties vs slurs | A tie can cross a bar line and must carry its sharp to the next bar |
| Parentheses around unsung passages | An intro or interlude got "sung" with invented lyrics |
| Repeat signs | Including a mid-bar `:|` for a second ending |
| Choir layouts | S.A.T.B. labels, "S.A." on one row, "男齐" (men in unison) written inside the lyric line, unlabelled parts joined by a bracket, single-melody pages mistaken for parts |
| Lyrics | The number of verse lines decides how often a section is sung; English is split into syllables |
| Image clutter | Sharps counted as notes; page borders; a hand-drawn green box; watermarks; bold digits fused together ("5654"); title strokes that look like bar lines |
| The models themselves | Vision-language models cannot reliably count positions or bars. They invent content, and they copy examples from the prompt into the answer. |

### 1.4 Constraints

- **No closed cloud models.** The owner decided not to use Anthropic, and recordings and score images must not leave our server. That rules out the commercial vision APIs. Cloud APIs were used only to compare models on test scores, never in production.
- **One shared GPU.** One NVIDIA H200 (141 GB) on node3, shared with another production service and with our own separation and singing-synthesis models. The model services run at lower CPU priority with memory caps.
- **Unreliable outbound network.** node3's link to the cloud had occasional DNS failures, slow connects and packet loss. Self-hosting removes that dependency.
- **No existing tool.** We found no open-source jianpu OMR. Staff-notation OMR tools don't read jianpu.

---

## 2. The models

### 2.1 How they were chosen

All tests used the same answer keys and the same pipeline version, so only the model changed. Accuracy is "exact": the share of notes whose pitch *and* duration both match the answer key (see §4). Song abbreviations:

| Short name | Song | What makes it hard |
|---|---|---|
| **KZ** | 快嘴练习 | Printed exercise, 162 notes |
| **YS** | 愿神怜悯 | Screenshot with a hand-drawn green box, 85 notes |
| **YS0** | 愿神怜悯 | Original photo of the same hymn |
| **ZZ** | 扎扎实实练音准八 | Orange background, watermark, bold digits that merge |
| **PW** | 盼望不熄 | Three-page SATB choir PDF, soprano part |

**Round 0 (10-13, cloud APIs, early pipeline, one run each).** Nine Qwen and GLM vision models scored between 55% and 100% on KZ and YS. This narrowed the field to open-weight models that fit on one H200. Qwen 27B and Google's Gemma 31B became the local candidates.

**Round 2 (10-13 evening, local, improved pipeline, repeated runs).**

| Model | KZ | YS | YS0 | ZZ | PW | Key of PW (1=E) |
|---|---|---|---|---|---|---|
| Gemma-4-31B | 100 ×3 | 97.6 ×3 | 97.6 ×3 | 100 ×3 | 100 | read as B ✗ |
| Qwen3.8-27B FP8 | 100 ×6 | 97.6 ×6 | 96.5–100 | 100 ×5 | 100 | E ✓ |
| Qwen3.8-27B BF16 | 100 ×3 | 82.4–83.5 | 97.6–100 | 100 ×3 | 100 | E ✓ |
| Qwen3.6-27B FP8 | 100 ×3 | 83.5–97.6 | 85.9 ×3 | 100 ×3 | — | — |

- The full-precision BF16 version was no better than FP8 and needs about twice the memory, so it was deleted.
- Qwen3.6 sometimes dropped a whole row, so it was dropped too.

**Round 3: pairing the two models.**

| Setup | Accuracy | Speed | Key |
|---|---|---|---|
| Gemma alone | best | sometimes 5 min (think-mode re-reads) | wrong on PW |
| Gemma main + Qwen review | best | image ~10 s, PDF 3–7 min | right |
| **Qwen main + Gemma review (adopted)** | best, two runs identical | image 5–8 s, 3-page PDF 1–4 min | right |

**10-14: Gemma switched to FP8 at load time** to free memory for singing synthesis. Its share of GPU memory dropped from 58% to 40% (about 82 → 56 GB). With Qwen + Gemma-FP8, two runs of the five scores gave KZ 100/100, YS 97.6/97.6, YS0 98.8/98.8, ZZ 100/100 and PW 100/100.

### 2.2 Why this pair

1. **Accuracy was a tie**, so speed and reliability decided.
2. **Qwen** was the fastest and read keys correctly. It also writes better Chinese, so it writes the AI feedback too.
3. **Gemma** was the steadiest (three identical runs) and, being a different model family, makes different mistakes. That is what a reviewer is for.

### 2.3 How they are served

Both models run under vLLM as systemd services, listening only on localhost:

| | Qwen3.8-27B-FP8 (main) | Gemma-4-31B (reviewer) |
|---|---|---|
| Port | 8101 | 8102 |
| Weights | Official FP8 checkpoint (~29 GB) | BF16 checkpoint, `--quantization fp8` at load |
| GPU memory share | 0.36 (~51 GB) | 0.40 (~56 GB) |
| Max context | 32,768 tokens | 16,384 tokens |
| Concurrent sequences | 16 | 16 |
| Images per prompt | 6 | 6 |
| Reasoning parser | `qwen3` | `gemma4` |
| Speculative decoding | MTP, 2 draft tokens (since 10-24) | none |

- On 2026-11-04 the H200 showed about 112 of 140 GiB in use (114,968 of 143,771 MiB), counting our separation and singing-synthesis services.
- Gemma's context is capped at 16k because a 32k request would need 15.8 GB of KV cache and only 15.7 GB was free in its share.

---

## 3. Procedure: the pipeline

### 3.0 The design rule

> **The model describes; the program computes.**

Vision-language models are good at recognising a digit, and at answering a constrained question about an image. They are bad at counting, positions and arithmetic, and they invent content when unsure. So every quantity the program *can* measure or compute is measured or computed: line positions, bar lines, durations, beats per bar, octave dots, arcs, parentheses, where each lyric syllable goes. The model reads digits, answers multiple-choice questions and transcribes text. Its answers are then checked against the geometry.

### 3.1 Overview

```
upload (image / PDF, ≤ 20 MB, ≤ 10 pages)
  │  EXIF-rotate, cap long side 4000 px; PDF pages at 200 dpi
  ▼
1. find text lines ............................... program only
2. layout questions, 3 in parallel ............... Qwen
     HEADER (title, key, time, tempo) · PICK (which lines are note rows)
     · GROUP (voice-part brackets, unsung parentheses)
3. check the picks against measurement ........... program
     choir with ≥ 2 parts and no part chosen → ask the user, stop
4. read every note row, 3 votes, 4 examples ...... Qwen
5. merge votes with image measurement ............ program (marks.py)
6. unsure rows → second model, 3 votes ........... Gemma
   still unsure → think mode ..................... Qwen (thinking on)
7. ties/slurs, unsung bars, choir rest bars ...... program
8. lyrics per row; placed by position ............ Qwen + program
9. repeats from verse-line counts ................ program
  ▼
score text → score library, cache → singing analysis
```

The code entry points are `recognize` → `recognize_document` (one page at a time) → `recognize_rows` in `score_ocr.py`.

### 3.2 Step 1: find the text lines (program only)

`find_lines` builds an "ink mask": every pixel clearly different from the dominant background colour, which also works on coloured paper. It then:
- finds connected blobs and estimates the character height `ch`;
- keeps only character-sized blobs;
- clusters them into lines by vertical centre.

Each line is cropped at full width with a margin above (for high-octave dots) and below (for underlines and low dots).

The first version asked the model for row coordinates instead. It reported ten rows on a nine-row page and invented positions. Cutting lines is a geometry problem, so the program does it.

### 3.3 Step 2: three layout questions (Qwen, in parallel)

- **HEADER:** the top of the page, upscaled so that small text like "1=E" stays readable. The model fills a JSON template: hymn number, title, key, beats per bar and tempo. The template fixes the output form (for example, "1=♭B → `Bb`", "6/8 → 6", "no mark → 0").
- **PICK:** a multiple-choice question. All the line crops are stacked into one image, each with a blue number, and the model answers *which numbers are note rows*. For each row it also gives the bar count, the part label on the left and whether lyrics are sung under it. A choice is much more reliable than a coordinate.
- **GROUP:** the whole page with the blue numbers. The model says which rows are joined by a voice-part bracket and which spans sit inside large parentheses (unsung piano passages).

### 3.4 Step 3: the program checks the model's choices

`marks.measure_row` counts digits and *inner* bar lines (away from the page edges) on every line. Then:
- **A picked row is kept** if it has at least one digit and one inner bar line, or at least 10 digits. The 10-digit rule is for faint scans where bar lines vanish.
- **Rows the model missed are added** if they have at least 4 digits and 2 inner bar lines.
- **Voice groups:**
  - brackets measured on the image (a tall thin stroke in the left margin spanning two or more note rows) override the model's GROUP answer;
  - model groups on evenly spaced pages are discarded, because those are consecutive melody lines, not parts.
- **Choir check:** if the page has two or more voice parts and the user has not chosen one, OCR stops *before reading any rows* and the site asks the user which part they sing. This came from a user who OCR'd all four SATB parts: 189 model calls and 7 minutes, mostly wasted.

### 3.5 Step 4: read each note row (Qwen, 3 votes)

- **Image:** each row crop is upscaled (target 2400 px wide), and contrast is stretched when strokes are thin (`enhance`). The JPEG is then capped at 2000 px by `encode_image`, so the model actually sees rows 2000 px wide (see §6.8).
- **Examples:** every request starts with 4 worked examples (two rows each of KZ and YS, image plus correct answer), so one request carries 5 images.
- **What the model writes:** it describes each note in a small grammar: the digit, one `_` per low dot, one `'` per high dot, `/n` for n underlines, `.` for an augmentation dot, and `-` for each dash. It is told to ignore arcs.
- **Votes:** each row is read 3 times, at temperature 0.1 for the first read and 0.5 for the other two. All rows of a page go out in one burst of up to 24 parallel requests.
- **Parsing is defensive:** it strips `<think>` blocks, takes the last code block, converts full-width symbols and drops commentary lines. If fewer than 80% of the tokens look like notes, the answer is ignored.

### 3.6 Step 5: merge with image measurement (program)

`marks.measure_row` classifies every blob on the row by shape and position:
- digits (fused digits are split; a sharp or flat sitting raised and tight against the next digit is not counted as a digit);
- bar lines, underlines (with a second, low-threshold "faint" pass), dots above and below, augmentation dots, dashes;
- repeat dots, parentheses (recognised by curvature) and arcs.

**It never decides which digit a digit is.** That is the model's job.

`merge_row` then combines the two:
- It uses only the votes whose digit count equals the measured count.
- Each digit is decided by majority vote.
- **Octave dots, underlines, dots and dashes come from the measurement**, not from the model. When the model's octave dots were used as a fallback, accuracy dropped; the model often put a dot on the neighbouring note.
- Durations are computed: beats = 0.5^underlines × 1.5 per dot, plus 1 per dash.
- Bar splits are tried both ways (measured bar lines, or the model's most common split). The one with more bars of the right length wins.

If the merge fails and the measured bar count disagrees with PICK, a second measurer for thin scans (`measure_row_thin`, using column projections) is tried. If everything fails, a vote on the model's answers alone is the fallback.

**A row is "confident" only if the merge succeeded *and* all three votes gave the same digit sequence.**

### 3.7 Step 6: escalation (fast first, slow last)

1. **Second model.** Rows that are not confident go to **Gemma**, 3 votes, with a hint saying which bars had the wrong number of beats last time and asking it to recount underlines, dots and dashes.
2. **Think mode.** Rows still not confident are re-read by **Qwen with thinking on** (up to 12,000 output tokens).
3. **Accept only if better.** A new reading is accepted only if it merges with the measurement without losing correct bars. This protects against empty or truncated think-mode answers, which once overwrote a good result.

Think mode is never used for the layout questions or for lyrics. Before this "fast first, slow last" order, a score took about 5 minutes; afterwards 10 s to 2 min, with no loss in accuracy.

### 3.8 Step 7: clean-up of each bar (program)

- **Arcs:** measured arcs become ties (same note, `~`) or slurs (`( … )`). High-octave dots the model reported at an arc end, but which the image does not show, are removed. A sharp or flat is carried across a tie that crosses a bar line.
- **Repeat signs** written by the model are removed unless repeat dots were measured.
- **Unsung bars** come from parentheses measured on the image (spanning at least 3 notes, possibly across rows) and from muted (piano) voice groups. The model's GROUP parentheses are used only for bars without lyrics at the start of a row.

### 3.9 Step 8: lyrics (Qwen + program)

- **Which rows:** a lyrics request goes only to rows where the program measures ink in the lyric band below. The crop runs down to just above the next note row.
- **What the model does:** it transcribes the line left to right, as written. English stays English, split into syllables like `Hal-le-lu-jah`. A part label at the start ("男齐:") is removed and returned separately.
- **Placement**, in order of preference:
  1. **By character position:** if the number of character centres in the image equals the number of syllables, and each character sits under a different note.
  2. **By ink:** the notes with ink directly below them get the syllables.
  3. **In order:** one syllable per singable note, skipping rests, tied notes and later notes under a slur.
- **Slurs from lyrics:** if every verse was placed by position, slurs are added wherever one syllable spans several notes.
- **Filters against invented lyrics:**
  - a row's lyrics are dropped if the image shows fewer than 30% as many characters as the model wrote;
  - a verse that copies the prompt's example sentence is dropped. The model once "read" the example lyric 清晨阳光照耀山和水 under rows that had no lyrics at all.

### 3.10 Step 9: repeats (program)

The number of verse lines under a bar is min(measured lyric lines, verses actually read). A run of sung bars with two or more verse lines becomes `|: … :|`, with the second-ending tail found from the lyrics. Two rules prevent false repeats:
- a hymn whose verses run from start to end has no repeat;
- "several verses, then a one-verse refrain to the end" has no repeat.

Each rule came from a song that was wrongly repeated.

### 3.11 Choir parts

- **SATB scores:** `satb_plan` goes through the voice groups in page order and gives each one a mode for the chosen part:
  - **sing:** the part has a row in this group;
  - **rest:** another part sings here, so the program writes the same number of full-rest bars, marked unsung;
  - **mute:** piano.

  Groups with missing labels copy the nearest fully labelled group of the same size, and lyric-line prefixes like 男齐 assign rows to the men. This keeps every part the same length as the full score: 96 bars for 盼望不熄, where the men's part had come out with 63 bars and the women's with 67 before the fix.
- **Unlabelled two- or three-row scores** are named 第一声部 / 第二声部 / 第三声部 (first/second/third part); the k-th row of each group is taken.
- **On the site:**
  - after one part is read, the other parts are recognised in the background and added to the score library as separate songs;
  - after the first analysis, the recording is aligned against every part, and if another part fits more than 5% better the job switches automatically (or offers a button);
  - the result page shows the full score with the singer's part highlighted.

### 3.12 Output format

The site stores a "visual" form (what the score looks like) and converts it to the score text the analysis reads. An excerpt from the answer key `感谢诗_第一声部.score.txt`:

```
title: 感谢诗
key: G
beats_per_bar: 4
tempo: 88

( 3:1 1:0.5( 2:0.5) 3:1 2:0.5( 1:0.5) )
3:1 1:0.5 2:0.5 3:1 2:0.5 1:0.5
# 词1: 当 以 感 谢 进 祂
7_:1 2:2 0:1
# 词1: 的 门, _
```

- One bar per line. A note is `label:beats`, with beats counted in quarter notes.
- In the label, `_` marks a low octave, `'` a high octave and `0` a rest.
- `(` and `)` mark a slur and `~` a tie.
- A whole bar inside `( … )` with spaces is not sung (here, the piano intro).
- `# 词1:` gives verse 1's syllables, one per note.

### 3.13 Site integration

- **Cache:** results are cached by the SHA-256 of the uploaded file, per part and per pipeline version (`CACHE_VER`, now `v12`). Re-uploading the same image costs nothing. Changing the pipeline bumps the version, so old results are recomputed.
- **Limits:** 300 OCR runs per day (cache hits are free), at most 4 OCR jobs at once, and 24 parallel requests per job. A failed job is retried once after 60 s, unless the error is "no note rows found".
- **Score library:** if a new result is similar enough to a song already checked by a person (melody similarity ≥ 0.85, or same title and ≥ 0.5), the checked version is used instead. Each upload adds its result as one more version, and the library decides each bar by majority across versions.
- **Editor:** a member or the admin can correct the score in an editor and re-read one region of the original image. Saving re-analyses every recording that uses that score.

---

## 4. Evaluation method

**Answer keys.**
- Each regression song has a hand-transcribed answer key, checked bar by bar against the printed score, with beats per bar verified.
- The YS key was also checked against a recording sung three times: after alignment, 247 of 255 notes matched the strongest or second-strongest pitch at that moment, and the remaining 8 are harmony.
- Keys of the choir songs (盼望不熄, 感谢诗) were rechecked bar by bar after the 11-03 fixes.

**Metric** (`compare_scores.py`).
- Both scores are expanded into note lists: repeats unrolled, unsung bars removed, rests included.
- The two lists are aligned with a sequence matcher.
- **Exact** = matched notes with the same pitch *and* duration ÷ max(notes in key, notes recognised). **Pitch** is the same with pitch only.
- The max() denominator penalises extra notes. An early version did not, and a run that produced 200+ bars still scored well.
- Lyrics, key and tempo are not scored; they are only reported.

**Regression suite** (`看图识谱/ocr_regression.py`, run on the server with the production models and settings).

| # | Case |
|---|---|
| 1 | KZ (printed exercise) |
| 2 | YS, cleaned screenshot |
| 3 | YS0, original photo |
| 4 | ZZ (coloured background) |
| 5 | PW, soprano (3-page choir PDF) |
| 6 | 感谢诗, second part (long two-page phone screenshot) |
| 7 | 感谢诗, first part |

- The song under test is removed from the few-shot examples, so KZ and YS are not tested on their own examples.
- Pass mark: 95% exact for every case. The suite uses the GPU, so it runs only when the site is idle.

---

## 5. Results

### 5.1 How accuracy evolved (2026-10-13, first day)

| Version | Change | KZ exact | YS exact |
|---|---|---|---|
| v1 | Whole image to a cloud model (qwen3-vl-plus) | ~45% | — |
| v2 | Program cuts the lines; model answers "which rows"; model only describes symbols, program computes beats; few-shot examples; 3 votes | 57% | 21% (pitch 79%) |
| v3 | Image measurement (`marks.py`) for dots, underlines and dashes; model reads digits only | 94.4% (qwen3-vl-plus), 100% (qwen3.8-27b) | 55.3% |
| v4 | Model's octave dots no longer used as a fallback; fast first, slow last | 97.5–100% (all models) | 97.6% |
| v5 | Inner bar lines only; faint-underline pass; fused-digit splitting; multi-page; stricter metric | 100% | 97.6% |

The same model (qwen3-vl-plus) went from about 45% to 94% on KZ purely through pipeline changes (v1 → v3).

### 5.2 Regression suite today

| Case | Exact | Pitch only | Last run |
|---|---|---|---|
| KZ | 100 | 100 | 11-01 |
| YS (cleaned) | 97.6 | 97.6 | 11-01 |
| YS0 (photo) | 97.6 | 98.8 | 11-01 |
| ZZ | 100 | 100 | 11-01 |
| PW soprano (96 bars, 67 sung) | 100 | 100 | 11-03 |
| 感谢诗, second part | 100 (4 runs) | 100 | 11-03 |
| 感谢诗, first part | 100 | 100 | 11-03 |

- All seven pass.
- The two YS errors are a missed low dot and a final note one beat short. They come from the green box and the low resolution, not from the model.
- Single runs on the 11-01 suite took 5–10 s per one-page score and 65 s for the three-page PDF.

### 5.3 Would a bigger model help? (a faint, thin-lined scan)

The test score was *Hi-Ne-Ni*, a scan with 1–2 px strokes: 33 bars, 175 notes. The pipeline, prompts and votes were identical for every model; the key is the member's corrected score.

| Model | Exact | Pitch | Time per run |
|---|---|---|---|
| Qwen3.8-27B alone (local) | 84.0 / 86.3 | 97.7 / 97.7 | 3.5 min |
| Qwen3.8-27B + Gemma review (local) | 84.6 / 80.6 | 97.1 / 97.1 | 3.5–4 min |
| Gemma-4-31B alone (local) | 76.0 / 72.6 | 97.1 / 96.6 | 11 min |
| qwen3.6-plus (cloud) | 55.4 / 72.9 | 93.7 / 95.0 | 5–8 min |
| qwen3.5-397b-a17b (cloud, 15× larger) | 54.3 | 93.7 | 14 min |
| qwen3-vl-plus (cloud) | 47.8 | 75.3 | 12 min |

Larger models were *worse*. What fixed this score was image work:
- upscaling the rows: +14 points (68% → about 82–84%);
- a dedicated thin-line measurer: +9 points, to about 93%. Measurement alone got all 175 durations right.

Clean scores were unchanged by both. The full story is in chapter 11.

### 5.4 Production statistics (2026-10-14 to 2026-11-03)

**Volume**

| | |
|---|---|
| Score-image uploads | 39 (32 images, 7 PDFs; 34 one-page, 5 multi-page) |
| Distinct images / titles | 24 / 14 |
| Model actually ran | 29 times (9 cache hits, 1 copy of an earlier score) |
| By week | 17, 14, 6, 2 uploads (heavy at launch, then mostly cache and library reuse) |
| Score library | 18 songs, all from OCR (8 of them choir parts from 3 pieces) |
| Later recordings that used a library song | 61 |

**Outcome**

| | |
|---|---|
| Succeeded | 27 of 29 (93%) |
| Failed | 2, both "no note rows found" at the layout step (a one-page PDF on 10-14 and a PNG on 10-19) |
| Corrected by hand afterwards | 6 of 39 upload jobs (15%), covering 5 distinct scores |
| Library songs checked by a person | 5 of 18 |
| User feedback about OCR | none so far (3 feedback entries exist, about scoring and wording) |

**Time per run (27 successful runs)**

| Path taken | Runs | Median | Max |
|---|---|---|---|
| Fast pass only | 14 (52%) | 5 s | 11 s |
| Gemma review, no think mode | 3 | 6 s | 37 s |
| Think mode used | 10 (37%) | 118.5 s | 434 s |
| **All** | 27 | **6 s** (p90 163 s) | 434 s |

**Rows and escalation**
- 346 rows read in total (median 8 per run).
- Gemma reviewed 52 rows (15%), in 13 runs.
- Think mode re-read 32 rows (9%), in 10 runs.
- Results contained 1,118 bars in total (median 29 per score).
- The queue wait before OCR started was 0 s in every recorded run.

**Tokens** (Qwen only; Gemma's usage is not recorded)

| Per run | Median | p90 | Max | Total (27 runs) |
|---|---|---|---|---|
| Calls | 29 | 97 | 189 | 1,319 |
| Input tokens | 91k | 300k | 606k | 3.99M |
| Output tokens | 1.8k | 93k | 265k | 0.83M |

The 10 think-mode runs produced 94.5% of all output tokens.

For scale: at the cloud price of the same Qwen model in round 0 (3 CNY in / 12 CNY out per million tokens), the main model's whole production workload would have cost about 22 CNY. Self-hosting was chosen for privacy and reliability, not to save money.

### 5.5 Speed: speculative decoding

On a long score, 98% of the model time was spent generating tokens, not reading the prompt. On 10-24, Qwen's built-in MTP draft head was switched on, with 2 draft tokens per step:

| Score | Before | After |
|---|---|---|
| PW (3-page PDF) | 222 s | 164 s (−26%) |
| Hi-Ne-Ni (thin scan) | 205 / 211 s | 121 / 127 s (−40%) |

- Time per token went from 14 to 7.1 ms, about 2.0×.
- Draft acceptance was 76.8% in the 10-24 test and 81.9% over 10-28 to 11-03 in production (all Qwen traffic).
- Accuracy is unchanged by construction (rejection sampling keeps the output distribution).
- The cost was one flag, 6 minutes of downtime and about 0.5 GB of extra memory.

Chapter 12 covers this in detail.

### 5.6 Case studies in brief

| Song | Problem | Fix | Result |
|---|---|---|---|
| 主，我邀请你 (10-15) | Intro, ending and harmony rows strung together: 37 bars for a 16-bar song | GROUP question for brackets and parentheses; first/second-part selection | 16 bars, all correct, 13 s |
| 主，我邀请你 (10-27) | Bars with lyrics inside parentheses dropped | They stay sung | Analysis of the recording went from 64% to 99% of notes matched, mostly from alignment fixes (chapter 15) |
| Hi-Ne-Ni (10-23) | Thin, faint scan | Upscaling + thin-line measurer | 68% → 93% (chapter 11) |
| 感谢诗 (11-03) | Intro in parentheses sung with invented lyrics; lyrics shifted; a sharp counted as a note; arc ends read as high dots; a tie lost its sharp | Measure parentheses, brackets and lyric positions from the image; the model's one-off answers only fill gaps | Four runs, all 100%; lyrics match the original |
| 盼望不熄 (11-03) | Choir parts of different lengths (63 / 67 bars vs 96); the 男齐 row dropped | `satb_plan` (sing / rest / mute) | All four parts 96 bars |

---

## 6. Discussion

### 6.1 Where the accuracy came from

From 45% to 100% on the first test score, changing the model contributed only a small part. The big steps were:
- taking geometry away from the model (line cutting, v2);
- measuring the small marks in the image (v3);
- *not* trusting the model where measurement is better (v4).

The general pattern is to give the model the narrowest question that only it can answer: "which digit is this?", "which of these numbered lines are note rows?". Everything with a definite answer the program can compute stays with the program.

### 6.2 Our errors, not the model's

When a score came out wrong, the cause was more often our own rule than the model's reading:
- the repeat rules (one rule cost 40 points on YS);
- the octave fallback;
- the treatment of parentheses;
- lyric placement.

In the 感谢诗 case the model's digits were almost all correct; every visible error came from post-processing or from a one-off layout answer. On Hi-Ne-Ni, more than half of the member's 20 hand corrections were not model errors at all.

**The practical lesson: classify errors before changing anything, and replay saved model answers through the post-processing to see which stage is at fault.**

### 6.3 What the second model is for

On accuracy alone, Qwen 27B is enough: on the thin scan, Qwen alone and Qwen + Gemma were within noise of each other. Gemma's value is elsewhere:
1. **Speed.** Most unsure rows are settled by Gemma in seconds instead of by think mode in minutes.
2. **Different mistakes.** A different model family breaks ties that three votes from one model cannot.
3. **Fallback.** Either model alone still gives usable results if the other is down.

Its cost is about 56 GB of GPU memory. If memory became the constraint, the measured data say dropping Gemma would mainly cost time, not accuracy.

### 6.4 Model size is not the bottleneck

A 397B-parameter cloud model scored 54% where our local 27B model scored 84–86%, with the same pipeline. Larger general models did not see 1–2 px underlines any better. They also spent more effort and time. Upscaling and better measurement did what model size could not.

For this task, **the first thing to check is what the pixels contain**, then the pipeline, and only then the model.

### 6.5 Variance, votes and one-off answers

Identical runs differ by 3–5 points on hard scans. Row readings are protected by three votes plus the measurement check, and their remaining errors are rare.

The weak spot was the questions asked **only once**: the layout (PICK, GROUP) and the lyrics. A single bad answer there can shift a whole section, as with 感谢诗's intro and lyrics.

The 11-03 fix did not ask these questions more times. Instead it *measured from the image* wherever possible (parentheses by curvature, brackets, lyric positions by character centres), so the one-off answer only fills gaps. Running a one-off question twice and comparing would catch disagreement but doubles the cost and still cannot say which answer is right. Measurement can.

### 6.6 Think mode is the long tail

Think mode ran in 37% of runs, took the median from 5 s to about 2 minutes, and produced 94.5% of all output tokens. Since MTP was enabled, 4.8% of Qwen requests have also hit the output-token cap. Reducing think-mode use is the main remaining lever for speed. Ideas:
- better measurement, so fewer rows are unsure;
- a tighter hint to Gemma;
- a beat-length check that settles more rows without re-reading.

### 6.7 Ask the human what the human knows

Which voice part someone sings cannot be read from the page, but the singer knows it at a glance. Asking first saved 7+ minutes and almost 200 model calls on a four-part PDF.

Now the site goes further. It still asks, but it also checks the recording against every part afterwards and switches when another part fits clearly better. Where neither the program nor the model can know something, a one-tap question is the cheapest accurate answer.

### 6.8 Limitations and threats to validity

- **Small test set.** Seven cases from six songs, and few-shot examples come from two of them (excluded during their own test). Production has only 14 distinct titles. The numbers show the pipeline works on the kinds of scores the church uses, not that it generalises to all jianpu.
- **No production accuracy.** Production uploads have no answer keys. The 15% hand-correction rate is a proxy: some scores may be wrong without anyone correcting them, and some edits are lyric or layout changes rather than note errors.
- **The metric ignores lyrics, key and tempo.** A score can be 100% "exact" with misplaced lyrics. 感谢诗 was checked for lyrics by hand.
- **Not handled:** triplets; ties across a bar line (the accidental is carried, but the `~` is not written). **Untested:** handwritten scores.
- **Discrepancies found while writing this report** (none affect today's measured results, since all numbers were measured with the code as it is):
  - **Row images reach the model at 2000 px, not 2400 px.** `enhance` upscales row and lyric crops to 2400 px, but `encode_image` then caps them at 2000 px. The improvement measured on Hi-Ne-Ni was obtained with this code, so the 2400 in the comment is simply not what happens. Whether a true 2400 px helps is an open experiment.
  - `replay.py` (re-running post-processing on saved answers) no longer matches the current function signatures and would record every vote as empty. It needs updating before it is used again.
  - The repository copy of `模型部署/vllm-qwen.service` lacks the `--speculative-config` flag that the live service has.
  - Gemma's token usage, and the timing of background part OCR, are not recorded.
  - Pages 2+ of a PDF still send a HEADER request whose answer is then discarded.
  - The GROUP prompt is never `.format`-ted, so its doubled braces `{{ }}` reach the model as written. It has worked anyway.

### 6.9 Future work

1. Reduce think-mode use (see §6.6) and investigate the 4.8% of requests that hit the output cap.
2. Try sending rows at a true 2400 px, measured on the regression suite and the thin scan.
3. Add a thin-scan song and a second choir PDF to the regression suite.
4. Record Gemma's usage and per-phase timing, so the next report can break down where time goes.
5. Score lyrics in the regression metric.
6. Add an upload hint ("photograph straight on; 200–300 dpi for scans"), since the hardest failures were image quality.

---

## Appendix: where things are

| What | Where |
|---|---|
| Pipeline | `看图识谱/score_ocr.py` (`recognize` → `recognize_document` → `recognize_rows`; `get_layout`, `read_row`, `merge_row`, `read_lyrics`, `lyrics_by_position`, `mark_repeats`, `satb_plan`) |
| Image measurement | `看图识谱/marks.py` (`measure_row`, `measure_row_thin`, `paren_side`, `paren_bars`, `tokens_for`) |
| Evaluation | `看图识谱/compare_scores.py`, `看图识谱/ocr_regression.py` (results in `/data/singing/ocr_regression/results.jsonl` on node3), `测试/test_ocr.py` |
| Answer keys | `看图识谱/*.score.txt` |
| Site integration | `网站/app.py` (`_run_ocr`, `start_analysis`, `run_other_parts`, `part_check`, editor), `网站/library.py` (cache, `CACHE_VER`) |
| Model services | `模型部署/部署说明.md`, `模型部署/vllm-*.service` |
| Related chapters | 06 (calling the models), 09 §4.11 (regression tests), 11 (thin scan case), 12 (speculative decoding), 15 (主，我邀请你 case), 23 (CPU vs GPU cost) |
