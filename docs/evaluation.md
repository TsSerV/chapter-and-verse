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

Each row of `notes/eval-answers.jsonl` keeps the stored answer with its prompt version.
Two runs with the same version used the same prompt, so a change in their results came
from somewhere else.

Measured on 5 December 2026 with `claude-haiku-4-5` answering, one run:

| Questions the Act answers | 40 |
| --- | --- |
| Answered and right | 16 |
| Answered and wrong | 3 |
| Refused, the model found no answer | 2 |
| Refused, a claim failed its check | 17 |
| Error, the judge did not give one verdict per claim | 2 |

| Questions the Act does not answer | 10 |
| --- | --- |
| Refused | 10 |
| Answered | 0 |

The search decided the outcome. All 16 right answers, and 15 of the 17 refusals on the
check, came from questions where a section that answers was among the five. All three
wrong answers came from questions the search missed. No answer was wrong when the search
found the section.

The largest group is the refusals on the check. Every failed claim was `quote_not_found`,
and in 8 of the 17 answers one claim alone refused the answer.
[How it answers](answers.md#with-the-check) shows how such quotes leave the Act's words.

Answers took 0.7 to 10.5 seconds, median 2.2.

The three wrong answers:

- "Can my employer take money out of my wages?" was answered from s. 59 and s. 130. The
  judge marked two claims "no": s. 59 is about pay for time off under s. 58 only, and
  s. 130 is about pay under a tribunal's order to continue a contract. Neither is about
  deductions from wages, which are in s. 13.
- "Can I take time off work to serve as a magistrate?" was answered from s. 52, time off
  to look for work when made redundant, and s. 57ZE, time off for ante-natal appointments.
  The judge marked both "partly", for conditions they leave out, and found that neither is
  about a magistrate. Time off for public duties is in s. 50.
- "Can my contract make me give up my right to claim unfair dismissal?" got one claim from
  s. 94: the right not to be unfairly dismissed exists. The judge found that it does not
  say whether a contract can take the right away. That is s. 203, which the search did not
  find.

Each of these quotes its sections word for word, so the check in the service passes it.
Only the judge catches it.

## How far to trust the judge

15 claims from the answered replies were read by hand against the Act, without the
judge's verdict.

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

## Limits

- One run. The same question can get different claims on another run. With 40 questions,
  a difference under about 15 points between two runs is noise.
- One Act, and questions written by one person, with five expected sections checked by
  hand.
- The judge is a model, checked against one reader on 15 claims.
- The check in CI covers the search only. The answers need a key and differ between runs,
  so that run is started by hand.
- Each row of `notes/eval-answers.jsonl` has the model and the token counts of the answer
  and of the judgement, but nothing turns them into a cost per answer yet. If the judge
  model declines and another model judges, only the second one's tokens are counted.
