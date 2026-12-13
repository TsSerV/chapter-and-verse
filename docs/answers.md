# How it answers

What happens between a question and an answer, how the answer is checked, and a first
look at how well it works.

## Loading the Act

`python -m chapter_and_verse.ingest ukpga/1996/18` downloads the Employment Rights Act
1996 from legislation.gov.uk as one XML document, at its latest revised version. The Act
has 435 sections. 25 are repealed and left out, so 410 are stored, each with its number,
title, text, address on legislation.gov.uk and the date from which that text is in force.
For the version loaded, that date is 30 October 2026.

Add `--file` to load the Act from a saved XML file instead of downloading it. The
[evaluation](evaluation.md) and CI load `evals/ukpga-1996-18-2026-10-30.xml`, the version
in force from 30 October 2026, so a later amendment cannot change their results.

Each section is split into chunks of whole lines, up to 200 words, which keeps a chunk
under the model's limit of 512 tokens. The section title goes in front of each chunk, so a
chunk from the middle of a section keeps its subject. Each chunk then gets a vector of 384
numbers from `BAAI/bge-small-en-v1.5`, a small model that runs on the CPU. The Act gives
887 chunks. Loading it again replaces it in one transaction.

## Finding sections

The question gets a vector from the same model. Postgres, with the pgvector extension,
compares it with every chunk by cosine distance and returns the five sections whose
closest chunk is nearest. There is no index. With under a thousand chunks, an exact search
takes 1 to 4 milliseconds once the chunks are in memory, and unlike an approximate index
it never skips a closer chunk.

The search uses chunks and the answer uses whole sections. A chunk finds the place, and
the model reads the section around it.

## Answering

Claude gets the five sections, then the question. It must reply in JSON: a list of
claims, each with one plain statement, the number of the section it comes from, and a
quote of at least five words copied from that section. Claude's API holds the reply to
that shape with a JSON schema. The model is asked for one unbroken run of the Act's
words, with paragraph letters such as (a) kept, and for a list item quoted on its own,
without the words that open the list. It does not always do so, and the check below
allows for that. If the sections do not answer the question, Claude is told to return no
claims.

The answer text is built from the claims: the text of each one, followed by its section,
such as [s. 86]. So it cannot say more than the claims do. The model is set by
`CLAUDE_MODEL` in the [settings](../README.md#settings).

## Checking the answer

Every claim is checked before the reply goes out, against the same sections the model was
given:

1. The cited section must be one of the five. If not: `unknown_section`.
2. The quote must have at least five words, because a shorter one would match almost any
   section. If not: `quote_too_short`.
3. The words of the quote must be in the section's text, in the same order. A quote may
   skip words: it is then read as up to three parts, each an unbroken run of at least
   three words. If a word fits nowhere, or the quote needs more parts:
   `quote_not_found`.

The comparison uses whole words only, letters and digits, in lower case. The Act has curly
quotes and long dashes, and a model copies them in its own way, so punctuation does not
count. Paragraph letters do: "(a)" is the word "a".

A quote that is one unbroken run is `verified`. A quote in two or three parts is
`verified_in_parts`, and the claim in the reply shows each gap as " ...", so a reader
sees that words were skipped. A gap can change the meaning: "the right ... to be unfairly
dismissed" passes where the section says "the right not to be". The check cannot see
that. The [evaluation](evaluation.md) measures it.

If every claim is `verified` or `verified_in_parts`, the reply has
`"status": "answered"`. If one claim fails, or there are no claims, the reply has
`"status": "refused"`, the answer "I cannot answer this from the sections of the Act that
I found." and no claims. One failed claim refuses the whole answer, because dropping it
could change the meaning of the rest.

A refusal is not lost. The stored answer keeps every claim with its verdict, so
`GET /answers/{id}` shows why the service refused. Answers stored before the check existed
have the status `unverified`.

The check proves that the quoted words are in the cited section. It does not prove that
they support the claim.

## A first look

Measured on 21 November 2026 with `claude-haiku-4-5`. Twelve questions, each with the
section a reader of the Act would expect, and two questions the Act does not answer.

| Question | Expected | In the five | Answer |
| --- | --- | --- | --- |
| How much notice must my employer give me before ending my job? | s. 86 | yes | right |
| How long must I work before I can claim unfair dismissal? | s. 108 | no | refused |
| What must a written statement of employment particulars contain? | s. 1 | yes | right |
| How is a redundancy payment calculated? | s. 162 | yes | right |
| Can I ask my employer for flexible working? | s. 80F | yes | right |
| Can I take time off to care for a dependant in an emergency? | s. 57A | yes | right |
| What counts as a protected disclosure by a whistleblower? | s. 43B | yes | right |
| Do I have a right to an itemised pay statement? | s. 8 | yes | right |
| Who counts as an employee under the Act? | s. 230 | yes | right |
| When is a dismissal for redundancy? | s. 139 | yes | right |
| Can my employer take money out of my wages? | s. 13 | no | refused |
| What reasons make a dismissal fair? | s. 98 | yes | right |
| What is the speed limit on a motorway? | none | | refused |
| How much is the national minimum wage? | none | | refused |

The expected section was in the five returned for 10 of 12. The two misses:

- s. 108 sets the two years of service for unfair dismissal, but it never says "unfair". It
  names the right as "section 94". It ranked 21st, and s. 111, on complaints to a
  tribunal, came first.
- s. 13 was not in the top 50. The question says "take money out of my wages", and the
  Act says "deductions".

Five sections more would not fix either miss. Questions in everyday words miss sections
written in legal words, so a keyword search next to the vector search is the next thing to
test.

Of the twelve answers, 10 were right and cited only sections they were given. In the two
misses the model said it could not answer and invented nothing, but one of those refusals
still cited a section. Both questions with no answer in the Act were refused. No answer
cited a section outside its sources. Answers took 1.2 to 4.1 seconds, median 1.9.

Twelve questions are a first look, not an evaluation. The [evaluation](evaluation.md) has
50.

### With the check

The same fourteen questions on 28 November 2026, with `claude-haiku-4-5`, claims, quotes
and the check, in two runs. After the first run the prompt gained its sentences on
paragraph letters and list items. The second run used the prompt as it is now. Each
question was asked once per run.

| | 21 November, no check | First run | Second run |
| --- | --- | --- | --- |
| Answered and right | 10 | 3 | 6 |
| Answered and wrong | 0 | 0 | 1 |
| Refused, the model found no answer | 4 | 3 | 3 |
| Refused, a claim failed its check | not checked | 8 | 4 |

Every failed check was `quote_not_found`. Each quote starts on the Act's words and leaves
them at one point:

| What the model did | First run | Second run |
| --- | --- | --- |
| Left out a paragraph letter such as (a), and nothing else | 5 | 3 |
| Joined the words that open a list to a later item | 4 | 4 |
| Left out a phrase in the middle | 2 | 1 |
| Left out one word | 1 | 0 |

Nine of the twelve failures in the first run came from lists, which is why the prompt now
asks for letters to be kept and for a list item to be quoted on its own. In the second
run the model kept letters more often, but it still joined list items to the words that
open the list. The second run refused four answers on the check:

- What must a written statement of employment particulars contain? 24 of 25 claims
  verified. One quote from s. 1 joins the words that open a list to item (b).
- Can I ask my employer for flexible working? Both quotes from s. 80F leave out
  paragraph letters.
- What counts as a protected disclosure by a whistleblower? 7 of 8 claims verified. The
  quote from s. 43A leaves out "(as defined by section 43B)".
- When is a dismissal for redundancy? All four quotes from s. 139 fail. One leaves out a
  letter, and three join the words that open a list to a later item.

All four were right on 21 November. That is the cost of the check: one quote that is not
word for word refuses an answer that may be right. Some of the change between the runs is
chance. "What reasons make a dismissal fair?" passed in the second run because the model
copied "of a kind" in full this time, and that was a dropped word, not a list.

One answer passed the check and is wrong. Asked "Can my employer take money out of my
wages?", the model wrote two claims from s. 59, about pay for time off, with quotes copied
exactly. Section 59 covers only time off for pension scheme trustees under s. 58, and
neither claim is about deductions from wages, which are in s. 13. The search did not find
s. 13. In the first run the same question was refused, only because one quote skipped a
phrase.

The seven answered replies of the second run have 22 claims, all verified. Read by hand
against the section, the quote supports the claim in 11, partly in 9, and not in 2.
"Partly" means part of the claim is outside its quote, or the claim drops a condition the
section sets. For example, the claims from s. 98 say that a dismissal for one of its
reasons "is fair", but s. 98(4) still asks whether the employer acted reasonably. The two
that do not are the wrong answer above.

Answers in the second run took 1.2 to 12.2 seconds, median 3.2, against a median of 1.9
on 21 November. The slowest was the reply with 25 claims.

Since then the check accepts a quote that skips words. The [evaluation](evaluation.md)
has both runs.

## What is not there yet

- Nothing in a request checks that a quote supports its claim, or that the claims answer
  the question. The quote can be real and the claim still wrong. The
  [evaluation](evaluation.md) measures how often.
- The prompt does not name the Act. In one refusal the model suggested looking in the
  Employment Rights Act 1996, the Act it was reading.
- One Act, at one version. Earlier versions, and the parts of the UK a section applies
  to, are not stored.
