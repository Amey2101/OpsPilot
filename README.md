# OpsPilot

**An AI-powered incident response and SRE agent.**

OpsPilot investigates production incidents the way a senior SRE would: it reads
logs, metrics and deployment history, searches runbooks and past incidents,
forms evidence-backed hypotheses, proposes a remediation, asks a human to
approve it, executes the approved action, verifies the outcome, and writes up
an incident report.

> **Status: domain model phase.**
> The incident domain is now defined and migrated: seven tables, UUID keys,
> native PostgreSQL enums, JSONB where the shape is open-ended. The
> LangChain / LangGraph agent, the RAG layer and the observability tool
> integrations are **not implemented yet**, and no action is ever executed.

---

## 1. What this phase contains

| Included                                                     | Purpose                                                  |
| ------------------------------------------------------------ | -------------------------------------------------------- |
| FastAPI app with a single `GET /health` endpoint               | Proves the service starts and serves HTTP                |
| Layered package layout (`api` / `application` / `domain` / `infrastructure`) | Establishes the boundaries the agent will be built behind |
| **Incident domain: 7 tables, UUID keys, native enums, JSONB**  | **The durable record of an incident**                    |
| `pydantic-settings` configuration                             | One typed source of truth for all environment variables  |
| SQLAlchemy 2.x engine, session factory, declarative base      | Typed 2.x mappings for the domain model                  |
| Alembic wired to the same `Base` and the same `DATABASE_URL`  | Schema changes become reviewable version-control files   |
| Docker + Docker Compose (`api`, `postgres`)                   | Reproducible environment with persistent storage         |
| pytest: one HTTP test plus 17 model/database tests            | A working test loop, including against real PostgreSQL   |

---

## 2. Current architecture

Requests flow strictly downwards; each layer only knows about the one below it.

```
                    HTTP request
                         |
                         v
  +--------------------------------------------------+
  | app/api            routes, HTTP concerns only     |  <- /health only
  |                    (no DB calls, no agent logic)  |
  +--------------------------------------------------+
                         |
                         v
  +--------------------------------------------------+
  | app/application    use-case services,             |  <- empty by design
  |                    LangGraph orchestration        |
  +--------------------------------------------------+
                         |
                         v
  +--------------------------------------------------+
  | app/domain         vocabularies & business rules  |  <- enums defined
  |                    (pure Python, no I/O)          |
  +--------------------------------------------------+
                         |
                         v
  +--------------------------------------------------+
  | app/infrastructure PostgreSQL engine, sessions    |  <- 7 domain tables
  |                    and the ORM models             |
  +--------------------------------------------------+
```

Supporting layers:

* `app/core` — configuration and logging. No feature logic.

**The rule that matters:** an API route may never contain agent logic, LLM
calls, or raw SQL. It validates input, calls one application service, and maps
the result to a response. Today there is no application layer, so `/health` has
nothing to delegate to and is deliberately trivial.

---

## 3. Directory structure

```
opspilot/
├── app/
│   ├── api/                        # HTTP layer
│   │   ├── routes/
│   │   │   └── health.py           # GET /health
│   │   └── router.py               # aggregates all routes into one router
│   ├── core/                       # cross-cutting concerns
│   │   ├── config.py               # pydantic-settings, cached singleton
│   │   └── logging.py              # stdout logging setup
│   ├── domain/                     # pure Python: no SQLAlchemy, no I/O
│   │   ├── enums.py                # Severity, IncidentStatus, EvidenceType, ...
│   │   └── README.md
│   ├── application/                # use cases + future LangGraph layer (empty)
│   │   └── README.md
│   ├── infrastructure/
│   │   └── database/
│   │       ├── base.py             # DeclarativeBase, read by Alembic
│   │       ├── models.py           # the 7 domain tables
│   │       └── session.py          # engine, session factory, get_db()
│   └── main.py                     # app factory + entry point
├── tests/
│   ├── conftest.py                 # hermetic test env + database fixtures
│   ├── test_health.py
│   └── test_models.py              # domain model against real PostgreSQL
├── migrations/
│   ├── env.py                      # Alembic environment
│   ├── script.py.mako
│   └── versions/
│       ├── 4a6ceb31bb10_create_incident_domain_tables.py
│       └── README.md
├── .dockerignore
├── .env.example
├── .gitignore
├── Dockerfile
├── alembic.ini
├── docker-compose.yml
├── pyproject.toml
└── README.md
```

**One deviation from the original sketch:** `app/__init__.py` was added. Every
other package in the tree has one, and without it the project is an implicit
namespace package, which makes `pip install .` and some tooling behave
inconsistently. The cost is one empty-ish file.

---

## 4. How Docker Compose works

`docker-compose.yml` describes two services and the resources they share.
`docker compose up` reads that description and turns it into running
containers; you never have to run `docker run` by hand.

```yaml
services:
  postgres:      # the database container
  api:           # this application, built from ./Dockerfile
volumes:
  postgres_data: # named volume for durable database files
networks:
  opspilot:      # bridge network the two containers talk over
```

Three mechanisms are worth understanding:

* **Build vs. image.** `postgres` pulls a published image (`postgres:16-alpine`).
  `api` has no `image:` key, only `build:`, so Compose builds it from the local
  `Dockerfile` and tags it `opspilot-api`.
* **Interpolation.** `${POSTGRES_USER}` is not a container variable — Compose
  substitutes it from the `.env` file in the project directory before starting
  anything. The `${POSTGRES_PASSWORD:?...}` form makes the variable
  *required*: if `.env` is missing, Compose aborts with that message. Without
  the `:?` suffix Compose only warns and substitutes a blank string, which
  would quietly start a passwordless database.
* **Ordering.** `depends_on` controls start order. See section 6 for why it is
  not enough on its own.

---

## 5. How the API container talks to PostgreSQL

Inside a container, `localhost` means *that container*. The API process and
the database are two different containers, so `localhost:5432` would resolve to
the API container itself and fail.

Compose puts both containers on the shared `opspilot` network and gives every
service a DNS entry named after the service. Docker's embedded DNS server
resolves the name `postgres` to the database container's IP address on that
network. The URL is therefore assembled in `docker-compose.yml`:

```yaml
DATABASE_URL: postgresql+psycopg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB}
```

Only the API's port is published to the host (`"${API_PORT}:8000"`).

PostgreSQL *is* published too, but deliberately bound to loopback only:

```yaml
ports:
  - "127.0.0.1:${POSTGRES_PORT:-5432}:5432"
```

Application traffic never uses that mapping — the `api` container reaches the
database over the Compose network by service name. The mapping exists so that
host-side tooling can reach it: running `pytest`, `alembic` or `psql` from your
laptop. Binding to `127.0.0.1` rather than `0.0.0.0` keeps the database
unreachable from the rest of your network, so this convenience does not become
an exposure.

On your laptop, outside Docker, the same app uses `localhost` because there is
a single machine. That difference is the only reason the host part of the URL is
configuration rather than a constant.

---

## 6. Readiness: why `depends_on` alone is not enough

By default `depends_on: [postgres]` only waits for the container to be *created
and started*. The PostgreSQL entrypoint still has to initialise the data
directory, run `initdb`, and start accepting connections — often several
seconds. An API that connects during that window gets
`Connection refused`, which looks like a bug in the application.

The fix is a **healthcheck**: Compose polls the container and treats it as ready
only once the check passes.

```yaml
healthcheck:
  test: ["CMD-SHELL", "pg_isready -U $$POSTGRES_USER -d $$POSTGRES_DB"]
  interval: 5s
  timeout: 5s
  retries: 10
  start_period: 10s
```

* `pg_isready` is a real connection attempt, not a "is the process alive" check.
* `$$` escapes the `$` so Compose passes the literal `$POSTGRES_USER` to the
  shell *inside* the container, where the postgres image defines it. A single
  `$` would be interpolated by Compose on the host, where the variable is
  unset.
* `retries: 10` at `interval: 5s` gives 50 seconds for first-boot
  initialisation; exceeding it marks the container unhealthy.
* `start_period: 10s` gives a grace window so early failures do not burn retries.

Combined with `condition: service_healthy`, the API is only started once
PostgreSQL genuinely serves connections. Note this is a *startup* guarantee
only — if Postgres dies later, `restart: unless-stopped` restarts the API
container too, and the SQLAlchemy `pool_pre_ping=True` handles dropped pooled
connections.

---

## 7. How PostgreSQL storage persists

A container's writable layer is disposable: `docker compose down` deletes the
containers, and any data written inside them is lost.

The named volume `postgres_data` is managed by Docker and lives outside the
container filesystem. It is mounted at `/var/lib/postgresql/data`, the official
location the postgres image stores its cluster in. Consequences:

* `docker compose down` → data survives.
* `docker compose down -v` → the volume is deleted, database is wiped.
* `docker compose up --build` → the API image is rebuilt, the data is not.

Resetting the database to a clean state is therefore one command:

```bash
docker compose down -v
```

---

## 8. Running it

### With Docker (recommended)

Prerequisite: the **Compose v2 plugin**, so that `docker compose` (with a space)
works. Check with `docker compose version`. The legacy Python `docker-compose`
v1 binary is not supported — it is unmaintained and breaks against current
Docker Engine releases.

```bash
cp .env.example .env          # then edit POSTGRES_PASSWORD
docker compose up -d --build  # build the image, start both containers
docker compose ps             # confirm both services are "Up" / "healthy"
curl http://localhost:8000/health
```

Expected response:

```json
{"status":"ok","service":"OpsPilot","environment":"docker"}
```

Watch the start-up order when you run it — this is the readiness gating from
section 6, made visible:

```
 Container opspilot-postgres-1  Started
 Container opspilot-postgres-1  Waiting      <- depends_on: service_healthy
 Container opspilot-postgres-1  Healthy      <- healthcheck passed
 Container opspilot-api-1       Started      <- only now does the API start
```

### Everyday commands

```bash
# Build images only
docker compose build

# Rebuild after changing Python code
docker compose up -d --build

# Start / stop (stop keeps containers and data)
docker compose up -d
docker compose stop

# Stop and remove containers (keeps the database volume)
docker compose down

# Stop and remove containers AND the database volume
docker compose down -v

# Follow logs (both services, live)
docker compose logs -f

# Logs for one service, last 100 lines
docker compose logs --tail=100 api

# Shell inside the running API container
docker compose exec api bash

# Open psql inside the database container
docker compose exec postgres psql -U opspilot -d opspilot

# Inspect running containers / images / volumes
docker compose ps
docker ps
docker images
docker volume ls

# Inspect the network a container is attached to
docker inspect opspilot-api-1 | grep -A5 NetworkSettings
```

### Alembic

```bash
docker compose exec api alembic current
docker compose exec api alembic revision --autogenerate -m "add <table>"
docker compose exec api alembic upgrade head
docker compose exec api alembic downgrade -1
```

Host-side Alembic works too, and reads `DATABASE_URL` from `.env` via
pydantic-settings:

```bash
alembic check                # is the schema in sync with the models?
alembic upgrade head
alembic downgrade base
```

> **Always read a generated migration before applying it.** The first one here is
> the proof: `alembic revision --autogenerate` produced a `downgrade` that
> dropped the seven tables but left the six native PostgreSQL `ENUM` types
> behind, so the *next* `upgrade head` failed with
> `DuplicateObject: type "severity" already exists`. The fix — explicit
> `DROP TYPE` statements after the tables — is in the revision file, with a
> comment explaining why. Autogenerate is a first draft, not an answer.

### Without Docker (local development)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env          # point DATABASE_URL at localhost (see .env.example)
alembic upgrade head
python -m app.main
```

---

## 9. Running tests

```bash
# from the project root, with the virtualenv active
pytest
```

Or in one line:

```bash
python -m pytest
```

Test-only tooling lives in the `dev` extra and is **not** installed in the
runtime image, so the container has no test runner. `tests/` is also excluded
by `.dockerignore`. If you want the suite to run in the same environment as the
app, mount the directory into a throwaway container:

```bash
docker compose run --rm \
  -v "$(pwd)/tests:/code/tests" \
  api sh -c "pip install '.[dev]' && python -m pytest"
```

The database tests need a real PostgreSQL, because the model uses JSONB,
native enum columns, UUID keys and server-side `CHECK` constraints — none of
which SQLite has. Postgres reaches the host on `127.0.0.1:5432` (see section
5), and the suite creates the `opspilot_test` database itself on first run, so
there is no manual setup:

```bash
docker compose up -d          # the database must be running
cp .env.example .env          # must contain TEST_DATABASE_URL
pytest
```

`tests/conftest.py` forces `APP_ENVIRONMENT=test` and a dummy `DATABASE_URL`
before the app is imported, so the HTTP test is hermetic and needs no `.env` at
all. Each database test runs inside a transaction that is rolled back, so tests
are order-independent and leave no rows behind. If `TEST_DATABASE_URL` is unset
or unreachable, the model tests are **skipped with a message** rather than
failing — 17 skipped, not a red build.

---

## 10. The incident domain model

Seven tables, created by the initial Alembic revision:

```
                      incidents
                          |
   +---------+------------+------------+-----------+------------+---------+
   |         |            |            |           |            |         |
evidence  hypotheses   actions     approvals   verifications audit_logs  |
   |         |            |            |           |            |         |
   +---------+------------+-----+------+           |            |         |
                                    |              |            |         |
                                    +--- action_id +            |         |
                                          (Approval also has its own incident_id)
```

| Table           | Holds                                                        |
| --------------- | ------------------------------------------------------------ |
| `incidents`     | identity, affected service, severity, lifecycle status        |
| `evidence`      | individual observations (log line, metric sample, deployment)  |
| `hypotheses`    | candidate explanations and how confident they are              |
| `actions`       | proposed remediations, their parameters, their status         |
| `approvals`     | a human's decision on an action                               |
| `verifications` | whether the mitigation actually fixed anything                |
| `audit_logs`    | append-only record of what happened and who caused it          |

### Why the incident is split across seven tables

Because these things have genuinely different lifetimes and different
provenance, and collapsing them into one wide `incidents` table would be wrong
in ways that only surface later.

* **Evidence accumulates during an investigation; conclusions arrive after.**
  A hypothesis is formed once enough evidence exists, and may be revised or
  retracted as contradictory evidence arrives. A single row cannot represent
  "three log lines, one metric, and two competing explanations" without either
  a JSON blob that nobody can query or an ever-growing pile of nullable
  columns.
* **Evidence grows without bound; an incident does not.** One noisy service can
  produce tens of thousands of log lines. Keeping them in separate rows means
  they can be filtered, indexed, paginated and later archived independently of
  the incident record itself.
* **Different things write to them, at different times, with different trust.**
  Evidence is written by collectors that observed something. Hypotheses are
  written by the reasoning layer. Approvals are written by humans. If they
  shared a table, every write would be a chance to blur that distinction, and
  the audit trail would stop being trustworthy.
* **Independent access patterns.** "All open SEV1 incidents for service X" is a
  query on one narrow table. "Which hypotheses across all incidents were
  contradicted?" is a query on another. A single wide table forces both to scan
  the union.

The same reasoning is why `Verification` is separate from `Action`: a rollback
command can execute perfectly and leave users just as broken. "The command
succeeded" and "the service recovered" are different claims, and only the
second one means the incident is over.

### Why evidence records observations, not conclusions

Because an SRE debugging an incident has to be able to separate *what was
observed* from *what was inferred*. The moment a conclusion is written into the
evidence table, the two become indistinguishable, and every later question
degrades into "how much do I trust this?".

Concretely, `evidence` rows are falsifiable: a log line either is or is not in
the log stream; a metric sample either was or was not reported at that
timestamp. A hypothesis is not — it is a judgement, and the whole point of
`confidence` and `contradicting_evidence` is to make that uncertainty explicit
rather than hide it inside a fact-shaped record.

This is also what makes the eventual agent auditable. When OpsPilot gets it
wrong, the question "what did it actually see?" has a precise answer, because
observations and inferences were never mixed.

### Why hypotheses are separate from evidence

A hypothesis is a *claim about causation* that must be able to change without
rewriting history. If conclusions were stored as evidence rows, then discovering
a contradiction would mean either deleting or editing rows that a human may
already have read — destroying the record of what the system believed and when.

Keeping them apart means:

* A hypothesis can be **revised**: a new row supersedes an old one, and both
  remain readable.
* Support and contradiction are **first-class and citable**:
  `supporting_evidence` and `contradicting_evidence` point at specific
  evidence ids, and `missing_information` states what would raise or lower
  confidence. That is the difference between a claim and a guess.
* **Confidence is auditable.** Re-running the reasoning can produce a different
  number for the same evidence, and the progression is a useful signal about
  how well the investigation is converging.

In this first version those three lists are JSONB arrays of evidence ids, not
join tables. The trade-off is explicit: the database cannot enforce that an id
inside a JSONB array points at a real `evidence` row. That becomes worth
fixing — as a `hypothesis_evidence` join table — once hypotheses need to be
queried or cited across incidents. The change is local to one entity.

### Why PostgreSQL holds the domain state

Because an incident outlives every process that touches it. The investigation
starts in an API request, continues in a background worker, may pause for a
human approval that takes hours, and must still be readable after a restart, a
deploy, or a crash. Only durable state can do that, and that is the requirement
driving the choice — not novelty.

PostgreSQL specifically earns its place here on four counts:

* **Real constraints in the database.** `confidence` between 0 and 1 is a
  `CHECK` constraint, so it holds no matter which language or service writes
  the row. Application-layer validation is a convention; a constraint is a
  guarantee.
* **JSONB where the shape is genuinely open.** Evidence metadata, action
  parameters, action results, audit details and verification observations differ
  per source and per action type. JSONB gives them a home today, and they stay
  queryable with `->>` and GIN indexes, without inventing columns for fields
  nobody has defined.
* **Native enums.** `severity`, `incident_status` and friends are real
  PostgreSQL types, so an invalid value cannot reach the disk even via raw SQL
  or a different client.
* **One transactional store.** An incident, its evidence, a hypothesis and an
  audit entry are written together, atomically. There is no window where an
  audit record claims something the transaction rolled back.

### Database state is not LangGraph state

This distinction matters enough to state explicitly, because conflating the two
is the most common way an agent-backed system becomes impossible to reason
about.

|                    | Database state (this phase)                     | LangGraph runtime state (later)                                  |
| ------------------ | ----------------------------------------------- | ---------------------------------------------------------------- |
| **What**           | the durable record of what was concluded        | the working state of one in-flight investigation                 |
| **Lifetime**       | outlives the process; months                    | lives for one run; discarded when the run ends                    |
| **Shape**          | normalised, queryable, constrained              | whatever the graph steps need; changes freely between releases    |
| **Written by**     | deliberate persistence at clear points          | every node transition                                             |
| **Optimised for**  | querying, reporting, auditing                   | passing context between steps                                      |

When the agent arrives, a LangGraph `IncidentState` will exist and it will **not**
be this schema. It is the scratch space of a running graph — partial evidence,
in-flight tool results, retry counters, the current node. The database is where
conclusions land, at deliberate checkpoints, in a shape designed to be queried
and audited years later.

The practical rule: the graph reads from the database and writes to it, but the
graph's own state is never the database's schema. Keeping them separate is what
lets the agent implementation change without a migration.

---

## 11. What is intentionally NOT implemented yet

Nothing below is missing by accident. Each item is a deliberate later phase.

* **No CRUD or incident endpoints** — only `/health`. Nothing writes to the
  database yet; the tables are reached by the tests and by Alembic.
* **No LangChain, LangGraph, LangSmith** — the agent and its state graph do not
  exist yet, and no `IncidentState` is defined.
* **No LLM provider** — no OpenAI, Anthropic, embeddings, or prompts.
* **No RAG** — no vector store, embeddings, or retrieval over runbooks and past
  incidents, so `EvidenceType.RUNBOOK` and `HISTORICAL_INCIDENT` exist as
  vocabulary with nothing populating them yet.
* **No tool integrations** — no log, metrics, trace, or deployment API clients.
* **No action execution** — `Action.status`, `result` and `executed_at` are
  persisted shape only. Nothing executes anything, and `EXECUTING`/`SUCCEEDED`
  are currently unreachable.
* **No human-in-the-loop workflow** — `Approval` is a record, not a gate. There
  is no endpoint to approve anything and no rule preventing execution without
  approval, because nothing executes.
* **No application layer** — `app/application/` is still empty, so there are no
  use cases and no repository or service abstractions. Adding them before there
  is a use case to serve would be scaffolding.
* **No Redis, Celery, Kubernetes, Prometheus, Grafana** — deliberately excluded
  from `pyproject.toml` so the dependency list reflects what the code actually
  uses.

Also missing on purpose: authentication/authorisation (the approval gate needs
real identity before it means anything), rate limiting, structured logging,
incident archival, and CI.

### Known limitations of this version

Chosen deliberately, and each is a known gap rather than an oversight:

* `Approval.incident_id` duplicates `Approval.action.incident_id`. Nothing
  prevents an approval pointing at an unrelated incident. Closing that needs a
  composite foreign key, which is not worth the ceremony until an approval
  workflow exists to be wrong.
* Hypothesis evidence references are JSONB arrays, so they are not
  referentially enforced (see above).
* `Action.action_type` and `AuditLog.event_type` are free text. Their
  vocabularies are open-ended by nature and will keep growing, so a closed
  enum would mean a migration each time.
* Deleting an incident cascades to every child row, including `audit_logs`. A
  real system archives incidents instead of deleting them; that is a retention
  policy decision for when authentication exists.

---

## Appendix: the Dockerfile, instruction by instruction

Single-stage on purpose: the app and its client library need the same Python
runtime, and a multi-stage build would add complexity without shrinking
anything meaningful.

| Instruction | Why |
| --- | --- |
| `FROM python:3.12-slim` | Official, maintained, Debian-based. `slim` is far smaller than the full image. |
| `ENV PYTHONDONTWRITEBYTECODE=1` | No `__pycache__` written into the image; smaller and cleaner. |
| `ENV PYTHONUNBUFFERED=1` | stdout is flushed immediately, so `docker logs` is live rather than batched. |
| `ENV PIP_NO_CACHE_DIR=1` | pip's download cache is not baked into the layer. |
| `WORKDIR /code` | Sets the working directory for all later commands and is where the app lives. |
| `COPY pyproject.toml README.md ./` | Only the dependency manifest. Docker caches this layer separately, so `pip install` reruns only when dependencies change. |
| `RUN mkdir -p app && touch app/__init__.py && pip install . && rm -rf app` | A Python build backend must be able to see the `app` package to build the project, so an empty placeholder is created, dependencies are installed, and the placeholder is removed before the real source is copied. This is what gives the dependency-caching behaviour above without a second `requirements.txt` to drift. |
| `COPY app ./app`, `COPY migrations ./migrations`, `COPY alembic.ini ./` | Application code and migration tooling — copied *after* the dependency layer so edits do not invalidate it. |
| `RUN adduser ... && chown -R appuser /code` | Creates an unprivileged user and gives it ownership of the app directory. |
| `USER appuser` | Everything after this runs as non-root. A container never needs root; running as root is one of the most common Docker security mistakes. |
| `EXPOSE 8000` | Documentation only. It does not publish the port — that is what `ports:` in Compose does. |
| `CMD ["uvicorn", ...]` | Exec form, so uvicorn becomes PID 1 and receives `SIGTERM` directly, making `docker compose stop` a graceful shutdown. No shell is involved. |

The `CMD` hardcodes `0.0.0.0:8000` on purpose: inside a container the server
*must* bind `0.0.0.0`, and Compose maps `${API_PORT}` to container port `8000`.
The `API_HOST` / `API_PORT` settings exist for running the app outside Docker,
where uvicorn is started from `app.main.run()` instead.

---

## Design decisions worth knowing

**Sync SQLAlchemy, not async.** `psycopg` (v3) with the standard
`sessionmaker` is the pattern with the most documentation and the fewest moving
parts, which is what this phase needs. The switch to `asyncpg` +
`AsyncSession` later is mechanical and localised to
`app/infrastructure/database/session.py`.

**Flat `Settings` class.** No nested `DatabaseSettings` / `CacheSettings`
sub-models. A dozen variables do not justify the indirection; split them when
the list grows.

**`DATABASE_URL` is required, with no default.** A missing value raises at
startup instead of silently defaulting to something wrong. `Settings` uses
`Literal` for the environment name and `int` for the port, so a typo in `.env`
fails immediately rather than at the first request.

**Alembic reads the URL from `app.core.config`.** The connection string is
defined exactly once. `alembic.ini` deliberately contains no `sqlalchemy.url`.

**Healthcheck-based readiness, not a `restart:` hack.** Waiting for
`service_healthy` is explicit and inspectable (`docker compose ps` shows the
status); a retry loop inside the application would hide the ordering problem
inside application code.

**Enums in `app/domain`, ORM in `app/infrastructure/database/models.py`.** The
dependency points inwards. `models.py` imports from `app.domain.enums`; nothing
in `app.domain` imports SQLAlchemy, so the agent and API layers can use
`Severity.SEV1` without dragging in the persistence layer. The alternative —
declaring the enums next to the models — would make the domain depend on its own
storage technology.

**One module for all seven models, not a package.** The relationships are
bidirectional (`Incident` ↔ each child, and `Action` ↔ `Approval`), so splitting
them across files would mean import cycles for no benefit. The whole schema is
readable in one sitting, which is the point of a schema this size.

**Timestamps come from the database.** Every `created_at` uses
`server_default=now()` rather than a Python-side `datetime.now()`, so rows get
the same clock regardless of which host or language wrote them.
`Incident.updated_at` adds `onupdate=func.now()`; note this fires on ORM/Core
`UPDATE`s, not on raw SQL.

**UUID keys generated by Python (`default=uuid.uuid4`).** Ids are assigned
client-side so an object is usable before it is flushed. `gen_random_uuid()` on
the server is the alternative if writes ever come from more than one service.

**`evidence.metadata` is mapped as `evidence_metadata` in Python.** `metadata`
is reserved on a declarative class — using it would shadow
`DeclarativeBase.metadata`, which is exactly what Alembic autogenerate reads.
The database column is still called `metadata`; only the Python attribute
differs.

**The tests run against real PostgreSQL.** The model leans on JSONB, native
enums, UUID keys and server-side `CHECK` constraints. A test suite on SQLite
would either fail to import the models or, worse, quietly skip the very
constraints the model exists to enforce. The cost is a database dependency in
the test loop; the `postgres` container is already part of the dev setup, and
`127.0.0.1:5432` makes it reachable from the host.

**`CHECK` constraints over Python validators.** `confidence` is validated by
PostgreSQL, not by a Pydantic model or an `__init__`. A constraint holds for
every writer — including raw SQL and a future service in another language — and
it fails loudly with an `IntegrityError` that a test can assert on.
