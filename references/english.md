# English rules

<!-- toc -->
Contents: What the evidence is · Do not edit for these reasons · Rules · Report only, do not edit · Acceptance
<!-- /toc -->

Read this file when the text is English: a paper, an abstract, a review, a rebuttal, an English slide deck. The Chinese rules 1–11 in zh-rules.md do not apply to English text. The hard boundaries in SKILL.md apply unchanged: edit only what a rule here names, keep every fact and every hedge, keep the document structure.

Word list date: 2026-11-13. Model habits change with each release, so re-check the lists every six months against a fresh sample.

Locate hits with the script, then read each hit before you change it. The script keeps the key names from the distillation: `E1`–`E3` are rules E1–E3, `S7` is E4, `S1`–`S3` are E5, `S6` is E6, `S5` is E7, `S4` is E8, `S8` is E9, `T6` is E10, `T4` is E11, `T1` is E12. `S9`, `T2`, `T3` and `T5` are report-only.

```bash
python3 ~/.claude/skills/deslop/scripts/scan-english.py --density paper.txt
python3 ~/.claude/skills/deslop/scripts/scan-english.py --show 20 paper.txt
python3 ~/.claude/skills/deslop/scripts/scan-english.py --blog post.md      # E14–E20, blog posts only
python3 ~/.claude/skills/deslop/scripts/scan-english.py --paper main.tex     # E21–E23, abstract plus introduction of a paper
```

## What the evidence is

Three kinds of evidence stand behind the rules, and each rule says which kind it has.

- **Measured**: a peer-reviewed or arXiv corpus study with counts. The main ones are Kobak et al. on 15 million PubMed abstracts ([arXiv 2406.07016](https://arxiv.org/abs/2406.07016)), Liang et al. on ICML, NeurIPS and ICLR reviews ([arXiv 2403.07183](https://arxiv.org/abs/2403.07183)), and Reinhart et al. on grammatical features ([arXiv 2410.16107](https://arxiv.org/abs/2410.16107)).
- **Listed**: a curated checklist without counts, mainly [Wikipedia: Signs of AI writing](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing).
- **Vendor**: figures a detection vendor published about its own corpus, without the corpus. Treat these as a hint.

A human baseline comes from 17 papers measured for this skill on 2026-11-13: nine best-paper winners from NeurIPS, ICML, ICLR, CVPR, ACL, OSDI and STOC, four classics, and four MCM Outstanding papers, about 83,000 words. Eight of them predate November 2022.

## Do not edit for these reasons

This table is a hard constraint, the same as the Chinese table in zh-rules.md.

| Feature | Why it stays |
|---|---|
| Plain vocabulary, narrow word choice | Seven detectors misjudged 61% of TOEFL essays as AI ([arXiv 2304.02819](https://arxiv.org/abs/2304.02819)). Plain words are how non-native authors write. Never enrich vocabulary to sound native |
| Correct grammar, formal register | Non-expert readers who treat formal wording as an AI signal score near chance |
| A single However, Moreover, Furthermore, Therefore or Thus at the start of a sentence | In PubMed abstracts their post-2023 ratio is 0.8 to 1.2. In the human baseline, sentence-initial However appears in 14 of 17 papers, up to 1.27 per thousand words |
| A single em dash | See rule E9. Judge by density |
| Sentence-initial But, And, So, Yet | In literary prose they total 6.0 per thousand words, against 0.42 for However, Moreover, Thus and the like |
| A list of three items | Human papers carry 1.6 to 2.3 three-item lists per thousand words. A regex cannot separate them from model output |
| Even sentence length | Studies disagree, and the Chinese corpus measurement (629 articles) found no difference |
| Passive voice | GPT-4o uses about half as many agentless passives as humans do |
| novel, state-of-the-art, significantly | Six of 17 human abstracts say state-of-the-art. Check that a number supports the word; do not delete it for being the word |
| A term of art that is also on a word list | See the term table under E1 |

The goal of this skill is readable text. It is not a way to pass a detector, and a report must not claim that the result will pass one.

## Rules

### E1. Strong-signal words

Measured. These words rose 5 to 35 times in PubMed abstracts after 2023, and the human baseline has zero hits for delve, underscore, intricate and tapestry.

Trigger: delve, underscore (figurative), showcasing, intricate, intricacies, meticulous, meticulously, commendable, tapestry (figurative), realm, garner, boasts (meaning has).

Fix: put the plain word with the same meaning and the same strength.

| Found | Use |
|---|---|
| delve into | examine, study |
| underscores | shows |
| showcasing | showing |
| intricate | detailed, or complex. Pick the one the sentence means |
| meticulously | carefully |
| boasts | has |
| garnered | received |

Keep the word when it is a term of art:

| Word | Term use |
|---|---|
| significant | statistical significance |
| landscape | loss landscape, energy landscape, fitness landscape |
| potential | electric potential, potential outcome |
| underscore | the character `_` |
| robust | robust standard errors, robust optimization |
| pivotal | pivotal trial |
| realm | realm of matter, realm of imagination in philosophy and literary prose |

### E2. Weak-signal words, only when they cluster

Measured for the ratio (2 to 3.5 times); the threshold of three is a design choice and is not yet tested.

Trigger: three or more different words from this list inside one paragraph of about 200 words: crucial, pivotal, notably, enhancing, fostering, leveraging, multifaceted, nuanced, interplay, valuable insights, highlighting, emphasizing, comprehensive, vibrant, testament, bolstered.

Fix: replace each with a plain word. A paragraph with one or two of them stays as it is. The human baseline has crucial at 0.08 per thousand words and leverage at 0.11, so a lone hit proves nothing.

### E3. Sentence-initial Additionally

Measured. Among sentence-initial connectives, only Additionally shows an excess (ratio 2.0).

Trigger: two or more sentences that start with "Additionally," in one section.

Fix: keep one. Delete the others, or join the sentence to the one before it.

### E4. serves as, stands as, represents, boasts, offers in place of is or has

Measured. Use of is and are fell more than 10% in 2023 arXiv abstracts while these replacements rose.

Trigger: "serves as a", "stands as a", "functions as a", "represents a", "boasts", "offers a" where the verb adds no meaning.

Fix: write is or has.

> ❌ The encoder serves as a bridge between the two modalities.
>
> ✅ The encoder connects the two modalities.

### E5. Negative parallelism

Measured, about 3 times the human rate; this is the English form of Chinese rule 1. The human baseline has "not only … but also" at 0.11 per thousand words.

Trigger: "not only X but also Y", "It's not just X, it's Y", "It isn't X; it's Y", "This is not about X. It is about Y", "The [real/main] problem/goal/challenge isn't X — it's Y".

Fix: when X is a strawman that nobody claimed, state Y directly. When X and Y are both real claims of the text, keep both and join them plainly ("X and Y"). Keep the construction when the text has already described X as a real misreading that it then corrects. Keep it when Y is stronger, wider or more specific than X (test: "even Y" still reads true); 15 of 19 literary cases are of this kind. Keep "It is not A. It is B." when A is what the reader would really infer from the text just before. In 57 argumentative cases from literary prose, none had an invented X.

> ❌ Attention is not merely a routing mechanism; it is a form of soft retrieval.
>
> ✅ Attention performs soft retrieval.

> ❌ The method not only reduces latency but also improves accuracy.
>
> ✅ The method reduces latency and improves accuracy.

### E6. Trailing participle that only claims importance

Measured. GPT-4o uses present-participle clauses 5.3 times as often as humans.

Trigger: a sentence ends with a comma and then highlighting, underscoring, emphasizing, showcasing, reflecting, ensuring, fostering or contributing to, and the phrase only says that something matters.

Fix: delete the phrase. Keep it when it states a mechanism or a fact. Density means something only in papers and argumentative prose (0.4 per thousand words); narrative and fiction run 1.8 to 2.0, and all 96 literary cases carry a fact. Human papers use the form 0.43 times per thousand words, mostly with content, so read each hit.

> ❌ Accuracy drops by 12 points without the adapter, highlighting the importance of this component.
>
> ✅ Accuracy drops by 12 points without the adapter.

### E7. Importance formulas

Listed, with vendor figures.

Trigger: plays a crucial role in, plays a pivotal role in, is a testament to, underscores the importance of, evolving landscape, sets the stage for, paving the way for, in today's fast-paced world, when it comes to.

Fix: delete the formula and keep the fact. When the sentence holds nothing else, leave it and tell the author that the sentence has no content.

### E8. It is worth noting that

Listed. The human baseline has it at 0.05 per thousand words.

Trigger: It is worth noting that, It is important to note that, It should be noted that, It's crucial to.

Fix: delete the opener and start with the statement.

### E9. Em dashes, by density

Measured, with large differences between models: from near zero to about 10 per thousand words. In the human baseline, 12 of 17 papers have no em dash and the highest paper has 1.89 per thousand words.

Trigger: more than 2 em dashes per thousand words in a paper or report. Below that, leave every dash alone. The threshold applies to papers and reports only: essays, narrative and fiction by human authors run from 1.2 to 17.1 per thousand words, so judge those by use, never by density.

Fix: at each dash that reveals a point after a pause, or that holds an aside a comma could hold, write a full sentence or use a comma. Leave a pair of dashes that encloses an aside containing its own commas. Leave dashes in quotations, in number ranges and in an author whose style guide shows the habit.

### E10. Chatbot residue

Measured.

Trigger: "Certainly! Here's", "Sure! Here is", "I'd be happy to", "I hope this helps", "Let me know if", "As an AI language model", a knowledge-cutoff statement.

Fix: delete. These carry no information.

### E11. Markdown left in a non-Markdown target

Measured.

Trigger: literal `**bold**`, `## heading` or backticks in LaTeX, Word or slide text.

Fix: convert to the target format's own emphasis and heading, or remove.

### E12. Section-end summaries

Listed.

Trigger: a sentence inside a paragraph or at the end of a section that starts with In conclusion, In summary or Overall and only restates the paragraph.

Fix: delete it. The paper's Conclusion section itself stays.

### E13. General praise in a review or a rebuttal

Measured on reviews: AI-modified reviews cite fewer specific sections and papers.

Trigger: a review or rebuttal paragraph says "lacks novelty", "is unclear" or "is well written" and names no section, table, figure, equation or reference.

Fix: move a specific that the text already contains to the front. When the text has none, change nothing and tell the author which paragraph lacks one.

### E14–E16. Blog checks from "Good writing, with or without an agent"

Measured on this skill's corpora on 2026-12-11; the rules come from Addy Osmani's post on X (2026-12-08). They apply to English blog posts and personal essays only, never to papers, abstracts, reviews or rebuttals. Run `scan-english.py --blog <file>`.

- **E14. No hedge anywhere.** Trigger: 1000 words or more and not one of probably, maybe, perhaps, might, I think, I suspect, likely, seems. Osmani: removing every "probably" and "I think" makes the text read as though no one wrote it. Fix in your own draft: where you are really unsure, say so; leave confident claims alone. Never add a hedge to a claim the author stated as fact, and never add one to pass the check. Whole posts: human 4 of 87, Codex 4 of 10, Claude 1 of 9 (only 3 of the 9 Claude posts reach 1000 words). In 1200-word human windows the rate is 12%.
- **E15. No first person.** Trigger: 1000 words or more and no I, my or me. Fix in your own draft: say what the author did, measured or decided, taken from the conversation or the source material. Whole posts: human 4 of 87, Codex 5 of 10, Claude 1 of 9.
- **E16. Generic paragraphs (the paste test).** Trigger: six or more paragraphs of 40 words or more, and over a third of them have no number, quotation, mid-sentence proper noun, first person, question or time anchor ("last year"). The script lists them. Fix in your own draft: add what only the author has, taken from the conversation, the source material or the user. Never invent a number, an event or a source to pass the check; when none exists, ask the user or cut the paragraph. Whole posts: human 6 of 87, Codex 7 of 10, Claude 2 of 9.

Hedges in short windows cluster: 27% of 600-word human windows have none, so the floors start at 1000 words. When you clean someone else's text, E14–E20 are report-only.

### E17–E20. Blog syntactic compression, rhythm, and cohesion checks

Measured on 2026-12-29 across 88 human English blog posts (172 thousand-word windows), 25 classic English essays, 17 award papers, 9 Claude blog posts, 10 Codex blog posts, and 492 public human/AI control texts (data.md). Like E14–E16, these apply to English blog posts and personal essays only (`scan-english.py --blog <file>`), never to academic papers.

- **E17. Triad overload (`A, B, and/or C`).** Trigger: three or more inline three-item lists and more than 3.8 per thousand words. Fix: keep lists where all three items carry distinct facts; collapse padded filler triads ("standardization, instrumentation, and synchronization") into what actually happened. Whole posts: human 3 of 88 (3%, 1000w windows 7%), Claude 4 of 9 (AUC 0.73), Codex 10 of 10 (AUC 1.00), public AI 48% (AUC 0.74).
- **E18. Flat sentence-length rhythm.** Trigger: 12 or more prose sentences, and fewer than 34% of adjacent sentence pairs differ by 10 words or more. Fix: inspect the uniform-length runs the script prints; merge two adjacent medium sentences on one point, or pair a short 5–8 word verdict with a longer mechanism sentence. Whole posts: human 7 of 88 (8%, 1000w windows 13%), Claude 8 of 9 (1−AUC 0.96), Codex 9 of 10 (1−AUC 0.97), public AI 59%.
- **E19. Derived nominalization overload.** Trigger: 15 or more derived abstract nouns ending in `-tion/-sion/-ment/-ness/-ity/-ance/-ence` (excluding basic nouns such as *question, section, function, version, moment, business, system*) and more than 36 per thousand words. Academic papers average 39.6 per thousand words (Chafe & Danielewicz 1987), so papers skip this check. Fix: rewrite the repeated abstract nouns the script lists as concrete verbs and agents (Williams Principle 2). Whole posts: human 8 of 88 (9%, 1000w windows 10%), Codex 8 of 10 (AUC 0.96), public AI 78% (AUC 0.86).
- **E20. Unlinked subject switches.** Trigger: 8 or more intra-paragraph sentence transitions, and over 36% of non-initial sentences start with a new noun phrase that has no initial connective or preposition (*but, so, while, in, when*), no anaphoric pronoun or demonstrative (*it, this, that, they, we, I, such*), and no content-word overlap in its first five words with the preceding sentence (Centering Theory, Grosz et al. 1995; direct English counterpart of Chinese `clause.py`). Fix: where a real contrast, cause, or concession holds, write the short link (*but, so, while*) or anchor the subject with *this/that* or a shared topic word; leave genuine apposition or examples alone. Whole posts: human 6 of 88 (7%, 1000w windows 14%), Claude 7 of 9 (AUC 0.96), Codex 10 of 10 (AUC 0.99).

Across all seven blog checks (E14–E20), human blog posts have a median of 0 flags and P90 of 1 flag (only 8 of 88 posts, 9.1%, trigger 2 or more), compared with a median of 3 flags on Claude blogs (7 of 9 ≥2) and 5 flags on Codex blogs (10 of 10 ≥4).

### E21–E23. Paper front-matter checks

Measured on 2027-01-01 on the abstract plus introduction of 6,541 human texts from 2022 or earlier (5,249 to fit, 1,292 held out; 5,041 papers plus 1,500 blocks of arXiv introduction paragraphs). Run `scan-english.py --paper <file>`; numbers and limits are in paper-corpus.md. A rule fires only when the count is improbable for a human paper of the same length, so read the listed hits and fix the empty ones; single uses stay.

- **E21. Result participle at the sentence end** (`…, enabling / highlighting / ensuring / achieving …`). Held-out human papers 4.9%, held-out 2024–2026 conference papers 50%. Fix: give the consequence its own clause with a subject and a finite verb, or delete it when no result supports it. This widens E6 for papers.
- **E22. Marker-word density** (52 word families, among them enhance, leverage, comprehensive, crucial, underscore, seamless, scalable, "these findings"). Held-out human papers 3.6%, held-out 2024–2026 conference papers 50%, current Claude drafts 0%. Fix: use the plain verb or the measured fact. Keep technical uses such as "scalable" next to a scaling result.
- **E23. Triad overload in a paper** (`A, B, and C`). Held-out human papers 3.0%, Claude drafts 34–50%. Fix: keep the items the paper returns to; name one or two, or give the full list once.

> ❌ We add a cache, enabling faster, cheaper, and more reliable inference.
>
> ✅ We add a cache. It cuts median latency from 80 ms to 31 ms. (made-up example)

Rules E7, E8, E10 and E12 delete phrases. They are allowed to, because the phrases carry no claim, fact or hedge. After such a deletion every claim of the original is still present.

## Report only, do not edit

- **"Despite its …, X faces several challenges" and a Future Work paragraph with no named item.** Listed, no counts. Point the author to the paragraph. Writing the missing items would add information.
- **Bullets that are a bold phrase, a colon and a full sentence.** Listed. Changing them alters the document structure, which the hard boundaries forbid unless the user asks.
- **Three-item lists.** Mark a paragraph only when it has more than 4 per thousand words in a row.

## Acceptance

- Every change maps to one rule above by number.
- No change was made for a reason in the "do not edit" table.
- Hedges such as may, might, suggests and likely are all still present.
- Each replaced word has the same strength as the word it replaced.
- The report names the genre and the word list date.
