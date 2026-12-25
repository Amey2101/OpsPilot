# `app/application` — use cases

**Empty by design.** This layer orchestrates the investigation workflow and is
where the future LangGraph graph will live:

```
FastAPI route
    -> application service (e.g. InvestigateIncident)
        -> LangGraph orchestration (collect -> hypothesise -> remediate -> verify)
            -> tools / RAG / LLM
                -> infrastructure adapters (Postgres, log store, metrics, deploys)
```

Rules for this layer:

* One service class per use case. Routes call a service; they never call
  agents, tools, or repositories directly.
* Services depend on the domain for decisions and on infrastructure ports for
  I/O. They contain no HTTP concerns (no `Request`, no status codes).
* Agent state, checkpoints, and human-in-the-loop approval gates belong here,
  not in the API layer.

No LangGraph code exists yet, and no use case does either. The persistent domain
model now exists (`app/infrastructure/database/models.py`), but a repository or
service abstraction is **not** added here just because tables exist: nothing
calls them yet. They get written when there is a real use case — starting an
investigation, proposing an action, recording an approval — to serve.
