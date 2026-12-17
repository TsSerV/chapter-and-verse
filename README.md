[![CI](https://github.com/TsSerV/chapter-and-verse/actions/workflows/ci.yml/badge.svg)](https://github.com/TsSerV/chapter-and-verse/actions/workflows/ci.yml)

# Chapter and Verse

Chapter and Verse will answer questions about UK legislation. Each answer will cite the
exact provision behind every claim, at the version in force on the date you ask about.
If no provision supports a claim, it will not answer.

## Status

Early. Currently an HTTP API with three endpoints. `POST /ask` finds the sections of the
Employment Rights Act 1996 closest in meaning to the question and gives them to Claude with
the question. Claude returns claims, each with the section it comes from and a quote
copied from that section. The service checks every quote against the section's text. If
a claim fails its check, or there are no claims, it refuses. All requests share one pooled
connection to Claude. A call that gets no response, such as a timeout or a dropped
connection, is retried up to three times with backoff. An error status from Claude is not
retried. Every answer, refused or not, is stored with its question, its claims and what
each check found, the sections it was given, the date their text is in force from and the
version of the index they were searched in, the model that wrote it, the version of the
prompt, its token counts, latency and request ID, and `GET /answers/{answer_id}` reads it
back. With `ASK_DAILY_LIMIT` set, `/ask` replies 429 once that many answers are stored in
one UTC day, so the cost of a public address has a ceiling.
`GET /health` reports that the process can serve requests.

Open models now run on a GPU in AWS, served by vLLM behind KServe on an EKS cluster that
exists only while it is in use. Karpenter starts a GPU node when a model needs one, and
KEDA adds a second replica under load. An MLflow model registry records which model is
served, at which exact commit, with which settings. A benchmark in `serving/benchmark.py`
measures time to first token, time per output token and throughput for each version, and
each measurement is its own run in MLflow. `/ask` does not use the open models yet. It
still calls Claude.

One Act is loaded: the Employment Rights Act 1996, 410 sections at the version in force
from 30 October 2026. The check proves that the quoted words are in the cited section,
also when a quote skips words between its parts. It does not prove that they support the
claim. A set of 50 questions measures the search on
every pull request, and a judged run measures the answers. [How it answers](docs/answers.md)
has the steps and the check, and [Evaluation](docs/evaluation.md) has the method and the
results.

The service is not public yet.

## Results

Measured on AWS, on `g6.xlarge` nodes with one NVIDIA L4 GPU each. Each result links to
how it was measured.

| Measure | Model | Result |
| --- | --- | --- |
| Requests of 8,192 tokens at once on one L4 | Qwen3-8B in bf16 | [2.80](docs/measurements.md#what-one-l4-holds) |
| Requests of 8,192 tokens at once on one L4 | Qwen3-8B-FP8 | [8.39](docs/measurements.md#what-one-l4-holds) |
| Time to first token at p95, 16 clients on one L4 | Qwen3-8B in bf16 | [23.7 seconds](docs/measurements.md#how-fast-it-answers) |
| Time to first token at p95, 16 clients on one L4 | Qwen3-8B-FP8 | [2.5 seconds](docs/measurements.md#how-fast-it-answers) |
| Output tokens per second, 16 clients on one L4 | Qwen3-8B in bf16 | [106.9](docs/measurements.md#how-fast-it-answers) |
| Output tokens per second, 16 clients on one L4 | Qwen3-8B-FP8 | [151.4](docs/measurements.md#how-fast-it-answers) |
| `kubectl apply` to a Ready model through KServe | Qwen3-1.7B | [485 seconds](docs/measurements.md#how-long-a-start-takes) |
| Load start to a second replica Ready, on a new GPU node | Qwen3-1.7B | [512 seconds](docs/measurements.md#how-it-scales) |

## Run it

Clone the repository and copy the example settings file:

```sh
git clone https://github.com/TsSerV/chapter-and-verse.git
cd chapter-and-verse
cp .env.example .env
```

`POST /ask` calls the Claude API, so put your own key in `.env` as `CLAUDE_API_TOKEN`.

### With Docker Compose

This is the quickest way to run everything. You need
[Docker with Compose](https://docs.docker.com/compose/install/). It runs the API with
Postgres, the database it will use when deployed.

Set `POSTGRES_PASSWORD` in `.env` to a new password of letters and digits, for example
from `openssl rand -hex 24`. Then:

```sh
docker compose up --build
```

Compose starts Postgres and waits until it is healthy. Then it applies the migrations and
starts the API. The data stays in a Docker volume between runs. `docker compose down -v`
deletes it.

Load the Act once, from a second terminal. It stays in the volume:

```sh
docker compose run --rm api python -m chapter_and_verse.ingest ukpga/1996/18
```

### With uv, for development

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). It installs
Python 3.13 for you. You also need Docker, because `/ask` searches with pgvector and the
Postgres from Compose has it.

```sh
uv sync
```

Set `POSTGRES_PASSWORD` in `.env` as for Compose. Start Postgres, and point the service at
it for this terminal. Compose publishes it on port 5433, on your own machine only:

```sh
docker compose up -d db
export DATABASE_URL="postgresql+asyncpg://postgres:$(grep '^POSTGRES_PASSWORD=' .env | cut -d= -f2-)@127.0.0.1:5433/postgres"
```

Create the tables and load the Act. The first run also downloads the embedding model:

```sh
uv run alembic upgrade head
uv run python -m chapter_and_verse.ingest ukpga/1996/18
```

Then start the server. `--reload` restarts it when you change the code:

```sh
uv run uvicorn chapter_and_verse.main:app --reload
```

Without `DATABASE_URL` the service uses a SQLite file, which is enough for the unit tests
and not for `/ask`.

### Ask it something

Compose, uv and [kind](docs/kubernetes.md) all serve the API on port 8000, reachable only
from your own machine.

```sh
curl -X POST http://127.0.0.1:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "How much notice must my employer give me before ending my job?"}'
```

The reply looks like this. It has three claims and five sources, cut to two of each here:

```json
{
  "answer_id": 153,
  "status": "answered",
  "answer": "If you have been continuously employed for less than two years, your employer must give you at least one week's notice. [s. 86] If you have been continuously employed for two years or more but less than twelve years, your employer must give you at least one week's notice for each year of continuous employment. [s. 86] If you have been continuously employed for twelve years or more, your employer must give you at least twelve weeks' notice. [s. 86]",
  "claims": [
    {"text": "If you have been continuously employed for less than two years, your employer must give you at least one week's notice.", "section": "86", "quote": "is not less than one week's notice if his period of continuous employment is less than two years", "verdict": "verified"},
    {"text": "If you have been continuously employed for two years or more but less than twelve years, your employer must give you at least one week's notice for each year of continuous employment.", "section": "86", "quote": "is not less than one week's notice for each year of continuous employment if his period of continuous employment is two years or more but less than twelve years", "verdict": "verified"}
  ],
  "sources": [
    {"act": "ukpga/1996/18", "number": "86", "title": "Rights of employer and employee to minimum notice.", "uri": "http://www.legislation.gov.uk/ukpga/1996/18/section/86", "valid_from": "2026-10-30", "index_version": "b322764dcff4"},
    {"act": "ukpga/1996/18", "number": "150", "title": "Resignation.", "uri": "http://www.legislation.gov.uk/ukpga/1996/18/section/150", "valid_from": "2026-10-30", "index_version": "b322764dcff4"}
  ],
  "latency_ms": 3387
}
```

Read the stored answer back by its ID:

```sh
curl http://127.0.0.1:8000/answers/153
```

It has the same answer, claims and sources, shortened here, with the question, the request
ID, the model that served it, the version of the prompt, the token counts and the time it
was stored:

```json
{
  "id": 153,
  "request_id": "e6f728c1-3c6a-4f65-b1c5-6e38b6f929c0",
  "question": "How much notice must my employer give me before ending my job?",
  "status": "answered",
  "answer": "If you have been continuously employed for less than two years, your employer must give you at least one week's notice. [s. 86] ...",
  "claims": [
    {"text": "If you have been continuously employed for less than two years, your employer must give you at least one week's notice.", "section": "86", "quote": "is not less than one week's notice if his period of continuous employment is less than two years", "verdict": "verified"}
  ],
  "sources": [
    {"act": "ukpga/1996/18", "number": "86", "title": "Rights of employer and employee to minimum notice.", "uri": "http://www.legislation.gov.uk/ukpga/1996/18/section/86", "valid_from": "2026-10-30", "index_version": "b322764dcff4"}
  ],
  "model": "claude-haiku-4-5-20251001",
  "prompt_version": "c46d15226a96",
  "input_tokens": 2288,
  "output_tokens": 192,
  "latency_ms": 3387,
  "created_at": "2026-12-13T06:39:38.425091Z"
}
```

When a claim fails its check, the reply has `"status": "refused"` and no claims. The
stored answer keeps them, with the check that failed. Shortened here to one claim and one
source:

```json
{
  "id": 155,
  "request_id": "103d540a-88d8-46f4-923b-29082a9ba587",
  "question": "When is a dismissal for redundancy?",
  "status": "refused",
  "answer": "I cannot answer this from the sections of the Act that I found.",
  "claims": [
    {"text": "A dismissal is for redundancy when it is wholly or mainly attributable to the requirements of the business for employees to carry out work of a particular kind having ceased or diminished.", "section": "139", "quote": "the dismissal is wholly or mainly attributable to the fact that the requirements of that business for employees to carry out work of a particular kind have ceased or diminished", "verdict": "quote_not_found"}
  ],
  "sources": [
    {"act": "ukpga/1996/18", "number": "139", "title": "Redundancy.", "uri": "http://www.legislation.gov.uk/ukpga/1996/18/section/139", "valid_from": "2026-10-30", "index_version": "b322764dcff4"}
  ],
  "model": "claude-haiku-4-5-20251001",
  "prompt_version": "c46d15226a96",
  "input_tokens": 3531,
  "output_tokens": 241,
  "latency_ms": 2162,
  "created_at": "2026-12-13T06:39:52.831791Z"
}
```

Every word of this quote is in s. 139, in order, but it needs four parts: it skips all of
paragraph (a) with the letter (b), then the number (i), then item (ii). The check allows
three.
[Checking the answer](docs/answers.md#checking-the-answer) has the rule.

An ID that does not exist returns 404.

Logs are structured JSON, one object per line. Every line written during a request has a
`request_id`, and the response returns the same value in its `X-Request-ID` header, so
quote it when you report a problem. One `/ask` call logs a line like this:

```json
{"outcome": "ok", "status": "answered", "question_length": 62, "sections": ["86", "150", "52", "142", "136"], "verdicts": ["verified", "verified", "verified"], "latency_ms": 3387, "event": "ask", "request_id": "e6f728c1-3c6a-4f65-b1c5-6e38b6f929c0", "level": "info", "timestamp": "2026-12-13T06:39:41.757247Z"}
```

The question itself is never logged, only its length, the sections found for it and what
each check found.

Interactive API docs are at http://127.0.0.1:8000/docs.

### Settings

Read from the environment, or from `.env`. The environment wins. On kind, the chart sets
them from `values.yaml` and [the two Secrets](docs/kubernetes.md).

| Name | Required | Default | What it does |
| --- | --- | --- | --- |
| `CLAUDE_API_TOKEN` | yes | none | Your Claude API key. |
| `CLAUDE_MODEL` | no | `claude-haiku-4-5` | Which model answers. |
| `CLAUDE_TIMEOUT_SECONDS` | no | `60.0` | How long to wait for Claude. |
| `ASK_DAILY_LIMIT` | no | none | How many answers one UTC day may store. After that `/ask` replies 429 with a `Retry-After` header. No limit when unset. |
| `DATABASE_URL` | no | `sqlite+aiosqlite:///./chapter_and_verse.db` | Which database to use. `/ask` needs Postgres with pgvector. Compose sets it to its own Postgres. |
| `POSTGRES_PASSWORD` | with compose or kind | none | Password for Postgres. Compose passes it to its container. On kind, it goes into the `postgres` Secret. |
| `TEST_DATABASE_URL` | no | none | A Postgres server for the retrieval tests. They create and drop a database of their own on it. |
| `FASTEMBED_CACHE_PATH` | no | the temp folder | Where the embedding model is kept. The image sets it to the copy inside the image. |

The last two are read from the environment only, not from `.env`.

## Guides

- [How it answers](docs/answers.md): loading an Act, finding sections, checking each
  claim, and a first look at the results.
- [Evaluation](docs/evaluation.md): the 50 questions, the check of the search in CI, and
  the judged answers.
- [Running on Kubernetes](docs/kubernetes.md): the service on a local kind cluster,
  with a Job that loads an Act.
- [Registering models in MLflow](docs/model-registry.md): which model is served, at which
  commit, with which settings.
- [Serving models on a GPU in AWS](docs/gpu-on-aws.md): a temporary EKS cluster, what it
  costs, and how to create and destroy it.
- [Measurements](docs/measurements.md): what one NVIDIA L4 holds, how long a model takes
  to start, and how it scales.

## Test it

```sh
uv run pytest
```

The tests never call Claude, so they need no key. Requests to the API are mocked with
`respx`, and the endpoint tests replace the answerer with a fake. Each test gets its own
SQLite file. A test also checks that every relative link in the README and in `docs/`
leads to a file and a heading that exist.

The search needs pgvector, so its tests run against a real Postgres, in a database of
their own. They are skipped unless `TEST_DATABASE_URL` is set. CI sets it. To run them
against the Postgres from Compose:

```sh
docker compose up -d db
export TEST_DATABASE_URL="postgresql+asyncpg://postgres:$(grep '^POSTGRES_PASSWORD=' .env | cut -d= -f2-)@127.0.0.1:5433/postgres"
uv run pytest
```

To run the same three checks CI runs:

```sh
make check
```

That is `ruff check`, `mypy` in strict mode, then `pytest`. CI runs them on every pull
request and on every push to `main`. CI also builds the Docker image and imports the app
inside it, so a change that breaks the image fails too. It also runs
`helm lint --strict` on the chart, and `terraform fmt -check` and `terraform validate` on
the Terraform, with no AWS credentials.

CI also measures the search. It loads a saved copy of the Act, at the version in force
from 30 October 2026, and runs `evals/search.py` on the 40 questions in
`evals/questions.jsonl` that the Act answers. A question is found when a section that
answers it is among the five the search returns. The job fails when fewer than 33 are
found. The search needs no API key, and on the saved copy it gives the same result every
run. To run it against the Postgres from Compose, with `DATABASE_URL` set as above:

```sh
uv run python -m chapter_and_verse.ingest ukpga/1996/18 --file evals/ukpga-1996-18-2026-10-30.xml
uv run python -m evals.search --min-hit-rate 0.825
```

## Layout

```
src/chapter_and_verse/   the package
  main.py                FastAPI app, startup (client pool, database, logging), the endpoints
  models.py              request and response shapes, with input limits
  llm.py                 the prompt, the claims schema, the Claude call and its retries
  legislation.py         downloads an Act from legislation.gov.uk and reads its sections
  embeddings.py          text to vectors, with a small model on the CPU
  ingest.py              loads an Act: sections, chunks and their vectors
  retrieval.py           finds the sections closest in meaning to a question
  verify.py              checks that each claim quotes the section it cites
  db.py                  the answers, sections and chunks tables, and a database session per request
  config.py              settings read from the environment
  errors.py              exception types and the handlers that hide internals
  middleware.py          gives each request an ID for the logs and a header
tests/                   tests per module, a concurrency test, shared fixtures
evals/                   the evaluation questions, the search check, the judge and the answers run, and the saved copy of the Act
migrations/              Alembic migrations, one file per schema change
Dockerfile               two-stage image that runs as a non-root user
compose.yaml             Postgres with pgvector, then the migrations, then the API
charts/                  Helm chart: migrations as a Job, then the API and its Service
serving/                 registry commands, KServe manifests from an alias, a load generator, and a benchmark
deploy/kind/             Postgres for a local kind cluster only
deploy/mlflow/           the MLflow server for the model registry, on your own machine
deploy/grafana/          Grafana settings and the dashboard for vLLM
deploy/aws/              Karpenter's GPU node pool, and the GPU check Job, for EKS
infra/aws/               Terraform for a temporary EKS cluster, and the IAM and queue for Karpenter
infra/vm/                Terraform for one VM with k3s, no inbound port and no SSH
docs/                    how it answers, the evaluation, guides for kind, the model registry and the GPU cluster, and the measurements
.github/workflows/       CI: the checks, the search hit rate, the image build, the chart lint, the Terraform checks
```

## License

MIT. See [LICENSE](LICENSE).

The copy of the Employment Rights Act 1996 in `evals/` comes from legislation.gov.uk. It
contains public sector information licensed under the
[Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
