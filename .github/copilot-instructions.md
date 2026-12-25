# OpsPilot Repository Instructions

## Purpose

OpsPilot is an AI-powered SRE incident-investigation and remediation prototype.
It investigates an incident for a named Kubernetes service by collecting logs,
metrics, and deployment history, asking an LLM to propose a root-cause
hypothesis, validating the hypothesis and remediation against deterministic
policy, requesting human approval, and optionally executing and verifying one
supported Kubernetes remediation.

The primary safety rule is: **the LLM recommends; deterministic policy and the
approval gate control execution**. The current approval endpoint accepts an
unauthenticated boolean and does not establish who approved or whether they are
authorized. An LLM-generated proposal must pass validation and must not be able
to perform arbitrary infrastructure operations.

## Architecture

The code uses a layered FastAPI structure:

```text
HTTP request
  -> app/api
  -> app/application/investigation
  -> app/tools
  -> Loki / Prometheus / Kubernetes / Ollama
  -> LangGraph Postgres checkpointer

app/domain
  -> controlled enum vocabularies

app/infrastructure/database
  -> SQLAlchemy models, engine, sessions, migrations, LangGraph checkpointer
```

Request flow:

1. `app/main.py` creates the FastAPI app and, during lifespan startup, creates
   the async PostgreSQL LangGraph checkpointer and investigation graph.
2. `app/api/routes/incidents.py` creates a unique incident ID/thread ID and
   invokes the graph asynchronously.
3. `app/application/investigation/graph.py` collects evidence in parallel and
   routes through hypothesis, remediation, approval, execution, and verification
   nodes.
4. LangGraph interrupts at `request_approval` until the unauthenticated
   `POST /incidents/{id}/approve` endpoint resumes it with
   `Command(resume={"approved": bool})`. This is a boolean approval signal, not
   authenticated human authorization.
5. The graph state is persisted through `AsyncPostgresSaver`; incident workflow
   scratch state is separate from the SQLAlchemy incident-domain tables.
6. `app/tools/observability.py` queries Loki and Prometheus and reads Kubernetes
   Deployment/ReplicaSet state.
7. `app/tools/remediation.py` can patch a Kubernetes Deployment to initiate a
   restart and poll for rollout completion.

## Technology Stack

- Python 3.12
- FastAPI and Pydantic/Pydantic Settings
- LangChain and LangGraph
- LangChain Ollama with `llama3.2:latest`
- PostgreSQL 16
- SQLAlchemy 2 typed mappings
- Alembic
- Psycopg 3 async connections for LangGraph
- Loki for logs
- Prometheus for metrics
- Grafana Alloy for Kubernetes pod log collection
- Kubernetes Python client
- Docker and Docker Compose
- Minikube as the local Kubernetes target
- pytest

## Existing Application Structure

- `app/main.py`: FastAPI app factory and lifespan wiring.
- `app/api/router.py`: aggregates route modules.
- `app/api/routes/health.py`: liveness-only health endpoint.
- `app/api/routes/incidents.py`: investigate and approve incident endpoints.
- `app/api/schemas.py`: incident request and approval request Pydantic schemas.
- `app/application/investigation/graph.py`: LangGraph nodes and edges.
- `app/application/investigation/state.py`: in-flight `InvestigationState`.
- `app/application/investigation/nodes.py`: evidence, LLM, approval, execution,
  and verification implementations.
- `app/application/investigation/schemas.py`: structured hypothesis/remediation
  Pydantic models.
- `app/application/investigation/policies.py`: deterministic remediation policy.
- `app/application/investigation/routing.py`: conditional graph routing.
- `app/tools/observability.py`: Loki, Prometheus, and Kubernetes reads.
- `app/tools/remediation.py`: Kubernetes mutation and rollout verification.
- `app/domain/enums.py`: framework-independent incident enums.
- `app/infrastructure/database/models.py`: SQLAlchemy incident-domain tables.
- `app/infrastructure/database/session.py`: SQLAlchemy engine/session lifecycle.
- `app/infrastructure/database/checkpointer.py`: LangGraph PostgreSQL setup.
- `migrations/`: Alembic migration environment and incident schema migration.
- `k8s/`: Loki, Alloy, and demo deployment manifests/configuration.
- `tests/`: API, graph, model, and PostgreSQL integration tests.

## Implemented Components

- FastAPI application lifecycle and health endpoint.
- `POST /incidents/investigate`.
- `POST /incidents/{incident_id}/approve`.
- Parallel Loki, Prometheus, and Kubernetes evidence collection.
- Structured root-cause hypothesis generation with Ollama.
- Structured remediation proposal generation.
- Evidence-reference and completeness validation for hypotheses.
- Allowlist and parameter validation for remediation proposals.
- LangGraph human approval interrupt and resume via `Command`.
- Async PostgreSQL checkpoint persistence.
- Kubernetes `RESTART_SERVICE` execution by patching the Deployment restart
  annotation.
- Polling Kubernetes rollout status until available/updated/unavailable counts
  match.
- SQLAlchemy domain model for Incident, Evidence, Hypothesis, Action, Approval,
  Verification, and AuditLog.
- PostgreSQL migration, native enums, UUID keys, JSONB fields, constraints,
  relationships, and cascading deletes.
- Docker Compose for PostgreSQL and the API.

## Incomplete or Missing Components

- The SQLAlchemy domain tables are not currently written by the incident API or
  graph. `/incidents/investigate` persists LangGraph checkpoint state but does
  not create Incident, Evidence, Hypothesis, Action, Approval, Verification, or
  AuditLog rows.
- `InvestigationState` contains a `status` field, but graph nodes do not
  currently maintain a complete workflow lifecycle status. The domain status
  enums are not persisted or synchronized with graph execution. The API
  separately derives an initial response status from whether the graph
  interrupted; the approval response uses `approval_status` (`APPROVED` or
  `REJECTED`), which is distinct from both graph lifecycle status and execution
  or verification outcome.
- RAG/runbook and historical-incident retrieval are not implemented.
- Investigation proposals currently terminate the graph; they do not execute
  tools to perform additional investigation.
- Policy allows other action names, but the executor implements only
  `RESTART_SERVICE`.
- Rollback and replica scaling proposals are not implemented by the executor.
- The API does not expose execution/result/verification fields in its response,
  despite the graph state containing them.
- Authentication and authorization are absent. The approval endpoint accepts
  only a boolean; it does not identify or authenticate a decision maker or
  enforce that the caller is authorized to approve.
- There is no incident CRUD, incident listing, or application service/repository
  layer between routes and infrastructure.
- There is no readiness endpoint that checks PostgreSQL; `/health` is liveness
  only.
- The Ollama model and base URL are hard-coded in
  `app/application/investigation/nodes.py`; they should be moved to typed
  configuration if configuration behavior changes.
- The README and application/domain README files contain substantial text
  describing earlier implementation phases. Do not treat those documents as
  authoritative where they conflict with executable code.

## Investigation Workflow

Initial graph state includes incident description, service, evidence, hypothesis,
remediation, approval, execution, verification, status, and errors.

Evidence collection is fan-out/fan-in:

```text
START -> collect_logs
      -> collect_metrics
      -> collect_deployments
          -> generate_hypothesis
          -> validate_hypothesis
          -> generate_remediation
          -> validate_remediation
          -> request_approval or investigation/END
          -> execute_remediation
          -> verify_remediation
          -> END
```

Evidence lists use `operator.add` in `InvestigationState` so parallel collector
outputs merge.

Hypothesis validation requires:

- Evidence references to exist in successful evidence entries.
- A non-empty cause of at least ten characters.
- At least one supporting evidence ID.

Remediation validation requires an allowlisted category/action pair, valid
parameters, the expected service as both target and parameter service, allowed
scale bounds, and rejection of `HIGH` risk remediation. Unknown policy or
proposal shapes fail validation.

The approval node raises LangGraph's `interrupt`. Invalid approval payloads raise
`ValueError`; the graph's execution node checks approval status and remediation
validity before calling the executor. The executor itself does not independently
enforce approval.

## API Behavior

- `GET /health` is liveness only.
- `POST /incidents/investigate` returns a generated incident/thread ID and
  `WAITING_FOR_APPROVAL` if the graph interrupts, otherwise `COMPLETED`.
- `InvestigationState.status` is not maintained as a complete workflow lifecycle
  by graph nodes. The initial response status is derived by the API from whether
  the graph returned an interrupt; this is separate from the graph state and
  from `approval_status`.
- `POST /incidents/{incident_id}/approve` verifies that the checkpointer state
  exists and that `request_approval` is waiting, then resumes the graph.
- This endpoint accepts only `{"approved": bool}` and has no authentication or
  authorization. On resume, the route reports `approval_status` (or
  `"COMPLETED"` as a fallback); it does not report execution or verification
  results. Approval status is not the graph's overall lifecycle status.

Tests use fake graphs for these route behaviors. Do not assume the fake graph
responses prove real graph/Kubernetes behavior.

## PostgreSQL and Migrations

SQLAlchemy 2 typed mappings are in `app/infrastructure/database/models.py`.
PostgreSQL-specific features include UUID keys, native enum types, JSONB,
timezone-aware timestamps, check constraints, indexes, relationships, and
database-side defaults.

Alembic loads `Base.metadata` and imports the models to perform autogeneration.
The migration URL comes from settings, not `alembic.ini`.

The LangGraph checkpointer uses a separate async Psycopg connection and creates
its own checkpointer tables through `AsyncPostgresSaver.setup()`.

Do not use ORM `drop_all()`, database downgrade operations, or destructive
PostgreSQL commands as routine fixes. Test fixtures are the only code that
uses `create_all`/`drop_all`, and even those should be limited to the dedicated
test database. `tests/conftest.py` uses `TEST_DATABASE_URL` for
`create_all()`/`drop_all()` and database creation, but does not independently
verify that this URL names a dedicated test database. Confirm the configured
URL is safe before running database tests; the fixture's safety depends on that
configuration.

## Infrastructure Configuration

Docker Compose provides `postgres` and `api`.

- PostgreSQL 16 uses a named persistent volume.
- PostgreSQL is reachable by the API through Docker Compose service DNS as
  `postgres`.
- PostgreSQL's host port mapping is currently commented out, so the database is
  not published on the host. Host-side tests must not assume
  `localhost:5432` is available; configure an intentional loopback-only mapping
  or another safe connection path if host access is needed.
- API container port is `${API_PORT:-8000}:8000`.
- Compose currently sets Loki to `172.19.0.1:3100` and Prometheus to
  `172.19.0.1:9090`; these gateway addresses are environment-specific.
- Ollama is configured in `app/application/investigation/nodes.py` with the
  hard-coded endpoint `http://172.19.0.1:11435`; it is not configured through
  Pydantic Settings or as a Compose service.
- Kubernetes namespace selection currently reuses
  `settings.prometheus_namespace` in observability and remediation code; there
  is no separate Kubernetes namespace setting.
- Kubernetes config is mounted read-only at `/run/secrets/k8s/config`.
- Do not add environment-specific host-gateway addresses to application
  defaults or tests; existing addresses in Compose and the Ollama URL above are
  known hard-coded configuration that should be made configurable when that
  configuration is changed.
- The demo Kubernetes Deployment is `demo-api` in `opspilot-demo`.
- Alloy collects pod logs for `opspilot-demo` and forwards them to Loki.
- Loki is configured as single-binary with filesystem storage.

Environment variables are documented in `.env.example` and loaded by
Pydantic Settings and Docker Compose. `DATABASE_URL` is required and must point
at a valid PostgreSQL database.

## Kubernetes and Remediation Security

- Remediation is real infrastructure mutation on the normal graph path only
  after the graph's approval node and validity checks.
- `execute_remediation` is allowlisted, checks target and parameter service, and
  rejects zero-replica deployments and unsupported actions. It does not itself
  verify approval; the graph execution node enforces approval before calling it.
- The executor patches `kubectl.kubernetes.io/restartedAt` to start a rolling
  restart.
- Verification polls for observed generation, desired/updated/available replicas,
  and no unavailable replicas.
- Automated tests that resume remediation must mock the executor and verifier.
- Never run a live remediation test against a shared or production cluster.
- The current local Minikube credentials are highly privileged
  (`system:masters`). They are acceptable only for the local demo and must be
  replaced with least-privilege RBAC for production.
- Kubernetes credentials and private keys are in `.secrets/k8s/` and must not
  be read, printed, copied, committed, or included in build context.
- `.secrets/` and `.env*` except `.env.example` must remain excluded from Git
  and Docker build context.

## Important Never-Reset or Never-Delete Rules

- Never delete or recreate the PostgreSQL persistent volume.
- Never reset or drop the primary PostgreSQL database.
- Never delete or recreate the Minikube cluster during ordinary development.
  Exceptional recovery requires explicit user authorization and confirmation
  that the user understands the impact.
- Never delete Kubernetes credentials under `.secrets/k8s/`.
- Never restart or recreate infrastructure unless the user explicitly requests
  that operation and understands the impact.
- Never run a database migration as a routine test or build step.
- Never run `execute_remediation`, approve a live graph, or trigger a Kubernetes
  restart unless explicitly requested and in an approved test environment.
- Never modify or expose `.env`, certificates, keys, passwords, or kubeconfig
  contents.
- Never hard-code container IP addresses or credentials in future test fixes.

## Development and Testing Commands

Use the repository virtual environment or an existing containerized environment.

```bash
# Static test suite
pytest -v

# Targeted graph tests
pytest -v tests/test_investigation_graph.py

# Targeted API tests
pytest -v tests/test_incident_api.py tests/test_health.py

# Read-only PostgreSQL test address search
grep -Rn '172.19.0.3' tests/

# Docker status
docker compose ps

# Alembic inspection only
alembic current
alembic history
alembic heads
```

The current Docker image excludes `tests/` from its build context and installs
only the runtime package, not pytest or the optional test dependencies.
Therefore, `docker compose run --rm api pytest` is not a supported test command
for this image. Run pytest in the repository development environment after
checking that any configured `TEST_DATABASE_URL` is dedicated to testing.

Do not run `alembic upgrade/downgrade`, `docker compose down -v`,
`docker compose restart`, `docker volume rm`, or live approval/resume commands
while completing ordinary code work.

Tests that resume the real graph must patch:

- `execute_remediation_node`/`execute_remediation`
- `verify_remediation_node`/`verify_remediation`

and preferably patch all external evidence and LLM calls.

## Current Test Failure Knowledge

The pytest cache records these failures:

1. `test_incident_api.py::test_investigate_incident_returns_response`
   - The test expects `INVESTIGATING`.
   - `FakeGraph` has no `__interrupt__`, so the actual route correctly derives
     `COMPLETED`.
   - This is an outdated test expectation, not a database or graph defect.

2. `test_postgres_checkpointer.py::test_postgres_checkpoint_survives_connection_restart`
   - The test converts `localhost` to the hard-coded address `172.19.0.3`.
   - The current PostgreSQL container IP may differ, currently known to have
     been `172.19.0.2`.
   - This is a connectivity-address defect in the test.

3. `test_opspilot_postgres_integration.py::test_real_opspilot_graph_postgres_resume`
   - It contains the same hard-coded `172.19.0.3` replacement.
   - It resumes an approved real remediation graph without mocking
     `execute_remediation` and `verify_remediation`, so it is also unsafe and
     could perform a live Kubernetes restart if connectivity and state permit.

Many model tests require a reachable dedicated PostgreSQL test database and are
skipped when `TEST_DATABASE_URL` is absent or unreachable.

## Development Conventions

- Follow the existing package boundaries: routes validate HTTP and call application
  behavior; application code coordinates use cases and graph state; domain code
  contains framework-independent vocabulary/decisions; infrastructure contains
  database, external APIs, and SDK integration.
- Routes must not contain agent logic, LLM calls, raw SQL, or Kubernetes mutation.
- Keep evidence separate from hypotheses and conclusions.
- Keep graph scratch state separate from persistent SQLAlchemy records unless a
  deliberate persistence integration is implemented.
- Validate every LLM-produced proposal with deterministic code in addition to
  Pydantic structured output.
- Preserve defense-in-depth: validate service/target/parameters in the graph
  policy and again in the remediation executor.
- Use Pydantic models and typed functions; preserve async use in graph/API/database
  checkpointer code where it exists.
- Use timezone-aware database timestamps and PostgreSQL-native types as established.
- Keep remediation actions reversible and low/medium risk unless requirements
  explicitly define a reviewed new action.
- Add focused tests for behavior changes and mock all external systems:
  LLM, Loki, Prometheus, Kubernetes, PostgreSQL network behavior where appropriate,
  and remediation execution.
- Never update a test to hide a real infrastructure or application defect.
- Update directly related documentation when implementation behavior changes.
- Do not alter existing tests merely to make a suite pass; first diagnose whether
  the test or implementation is outdated or unsafe.
