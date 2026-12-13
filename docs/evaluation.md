# Evaluation

How the service is measured: a fixed set of questions, a check of the search that runs in
CI, and a judged run of the answers.

## The questions

[`evals/questions.jsonl`](../evals/questions.jsonl) has 50 questions about rights at work,
in everyday words.

- 40 have an answer in the Employment Rights Act 1996. Each lists the section or sections
  that answer it. Finding one of them counts.
- 10 have no answer in the Act. Three are far from it, such as the speed limit on a
  motorway. Seven are close: the minimum wage, holiday, working hours and sick pay are
  about work, but other Acts set them. The right reply to all ten is a refusal.

Fourteen are the questions of the [first look](answers.md#a-first-look). The other 36 were
drafted with an AI assistant from the Act's list of sections, before the search was run on
them. Five of the expected sections were read by hand against the Act.

## The search, checked in CI

With `DATABASE_URL` set, load the saved copy of the Act, then run the search:

```sh
uv run python -m chapter_and_verse.ingest ukpga/1996/18 --file evals/ukpga-1996-18-2026-10-30.xml
uv run python -m evals.search
```

For each of the 40 questions the search returns five sections, as it does for `/ask`. A
question counts as found when one of its expected sections is among the five. That share
is the hit rate at 5.

**33 of 40 found, a hit rate of 0.825.**

The `check` job in CI loads the same copy, runs the search with `--min-hit-rate 0.825`,
and fails when the hit rate is below that. It calls no model and needs no key. It gives
the same result on every run, so a red check means a change made the search worse. The
copy is the version of the Act in force from 30 October 2026, so a later amendment cannot
change the result.

The seven misses:

| Question | Expected | Returned, closest first |
| --- | --- | --- |
| How long must I work before I can claim unfair dismissal? | s. 108 | s. 111, s. 51, s. 52, s. 60, s. 164 |
| Can my employer take money out of my wages? | s. 13 | s. 135, s. 130, s. 59, s. 151, s. 163 |
| Does it count as dismissal if I resign because of how my employer treated me? | s. 95 | s. 140, s. 104C, s. 98, s. 103A, s. 100 |
| How is the basic award for unfair dismissal worked out? | s. 119 | s. 118, s. 122, s. 120, s. 121, s. 123 |
| Can I take time off work to serve as a magistrate? | s. 50 | s. 191, s. 52, s. 57ZG, s. 57ZE, s. 63 |
| What can I claim if my employer goes bust owing me wages? | s. 182, s. 184 | s. 166, s. 23, s. 25, s. 164, s. 135 |
| Can my contract make me give up my right to claim unfair dismissal? | s. 203 | s. 140, s. 104, s. 94, s. 104C, s. 164 |

Six of the seven use everyday words where the section uses legal ones: "magistrate"
against "justice of the peace" (s. 50), "take money out of my wages" against "deduction"
(s. 13), "goes bust" against "insolvency" (s. 182), "give up my right" against "exclude or
limit" (s. 203), "resign" against "terminates the contract" (s. 95), and s. 108 never says
"unfair". The seventh is different: for the basic award the search returned the five
sections around s. 119, but not s. 119 itself.

### What did not help

A keyword search was the first thing to try for the misses. Measured on the same 40
questions, as sections found in the first five:

| Search | Found |
| --- | --- |
| Vector search, as the service runs it | 33 |
| Keyword search alone, Postgres full text | 17 |
| Both, joined by reciprocal rank fusion | 25 |

The keyword search finds one of the seven misses, the question about resigning. The other
six use everyday words where the section uses legal ones, so their words lead a keyword
search to other sections. Joined by rank, the two lists did worse than the vector search
alone: nine sections that answer fell out of the first five, and one came in. In eight of
the nine the keyword list did not have the section at all, so sections that both lists
returned ranked above it.

The vector search has a section that answers in its first twenty for 37 of 40. Four of the
seven misses are there, at ranks 7 to 16, so they are a matter of order. The other three,
s. 13, s. 108 and s. 203, are not found at all. The service still gives the model five
sections: ten would find 35 instead of 33, with a prompt about twice as long for every
question.

## The answers, judged

With the service running on the loaded Act, and `DATABASE_URL` and `CLAUDE_API_TOKEN`
set:

```sh
make eval-answers
```

This asks the running service all 50 questions through `POST /ask` and reads each stored
answer back. Every answered reply then goes to a judge: `claude-opus-5-5`, a different
model from the one that answers. The judge gets the sections the claims cite, the question
and the claims. For each claim it says whether the section supports it: yes, partly or no.
Then it says whether the claims together answer the question.
[`evals/judge.py`](../evals/judge.py) has its instructions.

An answer counts as right when the judge marks no claim "no" and does not say that the
claims fail to answer the question. An answer to a question the Act does not answer is
wrong, whatever it says. A question whose request or judgement fails is listed as an
error and counted nowhere.

Each row of `notes/eval-answers.jsonl` keeps the stored answer with the model that served
it, the version of the prompt and the version of the index its sections came from. The
report starts with these three. Two runs with the same three values used the same model,
prompt and index, so a change in their results came from somewhere else.

Two runs with `claude-haiku-4-5` answering, one on 5 December 2026 and one on 12 December
2026. Between them the check changed: a quote may now skip words of its section
([Checking the answer](answers.md#checking-the-answer)). The search, the prompt and the
model stayed the same.

| Questions the Act answers: 40 | 5 December | 12 December |
| --- | --- | --- |
| Answered and right | 16 | 29 |
| Answered and wrong | 3 | 3 |
| Refused, the model found no answer | 2 | 2 |
| Refused, a claim failed its check | 17 | 4 |
| Error, the judge did not give one verdict per claim | 2 | 2 |

| Questions the Act does not answer: 10 | 5 December | 12 December |
| --- | --- | --- |
| Refused | 10 | 10 |
| Answered | 0 | 0 |

The second run, as its report names it: model `claude-haiku-4-5-20251001`, prompt
`c46d15226a96`, index `b322764dcff4`. Every stored answer of the run carries the same
three values.

The search still decides most outcomes. As in the first run, all three wrong answers came
from questions the search missed, and no answer was wrong when a section that answers was
among the five. Two missed questions counted as right, though the judge found that their
claims answer the question only in part: the basic award from s. 118, s. 120 and s. 121,
without the method in s. 119, and an insolvent employer from s. 166, which covers
redundancy pay, not wages.

Refusals on the check fell from 17 to 4, and right answers rose from 16 to 29. In each of
the four refusals, one claim alone refused the answer. One quote had four words, under
the five the check needs. The other three skipped words in more places than the check
allows. The quote from s. 139 needed four parts. The quotes from s. 29 and s. 55 left out
paragraph letters together with a bracket or a phrase, which left a single word between
two gaps. A part needs at least three.

Answers took 0.7 to 6.4 seconds, median 2.1.

### Quotes that skip words

In the first run, 17 answers were refused on the check. Their 38 failed quotes had every
word in the cited section, in order: 27 joined two runs of the section's words, and 11
joined three or more. The same replies, checked again with the rule as it is now: 15 of
the 17 pass.

A gap can change what a quote says, so the report of the second run splits the judge's
verdicts by what the check found:

| Claims of answered replies | Yes | Partly | No |
| --- | --- | --- | --- |
| Quote in one unbroken run | 29 | 38 | 1 |
| Quote in two or three parts | 13 | 5 | 1 |

A claim in parts got "no" in 1 of 19, a whole claim in 1 of 68: 5% against 1.5%. With
one "no" on each side, that difference is a single claim, too few to say that gaps make
claims worse. Claims in parts got "yes" more often, 13 of 19 against 29 of 68. The one
"no" in parts is the claim from s. 130 in the wrong answer about wages, below.

### The three wrong answers

The same three questions as in the first run, all missed by the search:

- "Can my employer take money out of my wages?" was answered from s. 59 and s. 130. The
  judge marked the claim from s. 130 "no", and its quote is in two parts. Section 130(5)
  is about pay under a tribunal's order to continue a contract. The gap skips words that
  include "in respect of a normal pay period", and the quote ends before "under subsection
  (2)", the order.
  Without those words the claim reads it as a general rule on offsetting payments.
  Deductions from wages are in s. 13.
- "Can I take time off work to serve as a magistrate?" was answered from s. 52, s. 57ZE
  and s. 191. The judge marked the claim from s. 191 "no": s. 191(5) applies only to
  Crown employment, and the claim makes it a general rule. The other two claims are about
  time off for other reasons. Time off for public duties is in s. 50.
- "Can my contract make me give up my right to claim unfair dismissal?" got one claim from
  s. 94, that the right exists. The judge marked it "yes" and found that it does not say
  whether a contract can take the right away. That is s. 203.

The check in the service passes all three, because every quote is in its section. Only
the judge catches them. The first is the failure that a quote with a gap makes possible:
the check marked the gap, and the words the quote left out held the limit that the claim
dropped.

## How far to trust the judge

15 claims from the answered replies of the first run were read by hand against the Act,
without the judge's verdict.

| Hand reading against the judge | Claims |
| --- | --- |
| Same verdict | 8 |
| One step apart: yes by hand, partly by the judge | 5 |
| Opposite: yes by hand, no by the judge | 2 |

The judge was the stricter reader in all seven differences, and each of its reasons
matches the text of the section. Four of its "partly" verdicts mark something the claim
leaves out: two years of service in s. 52(2), the limit on industrial action in s. 29(3),
the blacklist exception in s. 111(5), and that s. 230 also covers someone whose employment
has ended. The fifth is a real error: the claim says employees
under 22 get half a week's pay per year, but s. 162(2) gives that rate for the years
worked under 22. The two "no" verdicts are the wrong answer about wages: each quote is in
its section, but s. 59 and s. 130 cover narrower cases than the claims say.

On these 15, every "yes" from the judge was also a yes by hand. Its "partly" is worth
reading: it found conditions that a reading by hand passed.

10 claims whose quote is in parts, from six questions of the second run, were read by hand
in the same way. They hold every such claim that the judge marked "no" or "partly", and
four of its "yes", so they lean towards disagreement.

| Hand reading against the judge | Claims |
| --- | --- |
| Same verdict | 4 |
| One step apart: yes by hand, partly by the judge | 5 |
| Opposite: yes by hand, no by the judge | 1 |

The judge was again the stricter reader in all six differences. The opposite one is the
claim from s. 130 in the wrong answer about wages: the reading by hand passed it, and the
judge found the limit that the quote left out. In three of the ten, the reading by hand
found that the skipped words change what the quote says. The judge marked one of them
"no", one "partly" and one "yes". The "yes" is a claim from s. 43B whose quote skips items
(a) to (d) of a list to reach item (e). The claim names only item (e), and the reading by
hand said "yes" too. On these ten, no claim got "yes" from the judge where its gap made it
wrong.

## What an answer costs

The median answer used 2,504 input tokens and 154 output tokens. At the list price of
`claude-haiku-4-5` on 13 December 2026, 1 dollar for a million input tokens and 5 dollars
for a million output tokens, that is about 0.33 cents an answer, or about 3.30 dollars for
a thousand answers. The count covers the answering model only. The judge runs in the
evaluation, not in a request. In the second run its 32 judgements used 60,088 input and
14,007 output tokens, about 52 cents at the list price of `claude-opus-5-5`, against 18
cents for all 48 answers.

## Limits

- Two runs, one before and one after the change to the check. The same question can get
  different claims on another run. With 40 questions, a difference under about 15 points
  between two runs is noise. The rise in right answers, from 16 to 29 of 40, is 32.5
  points.
- One Act, and questions written by one person, with five expected sections checked by
  hand.
- The judge is a model, checked against one reader on 25 claims, 10 of them quotes in
  parts.
- The check in CI covers the search only. The answers need a key and differ between runs,
  so that run is started by hand.
- A quote in parts can leave out a word that changes its meaning. The mark shows the gap,
  and only the judge or a reader can say whether it matters.
- The search is unchanged since the first run. Its seven misses are still there.
- The judge's tokens count the model that wrote the judgement. If `claude-opus-5-5`
  declines and another model judges, the declined attempt is not counted.
