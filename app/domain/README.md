# `app/domain` — business model

The incident domain's vocabulary and rules. **Pure Python**: nothing here
imports FastAPI, SQLAlchemy, or LangChain, and nothing performs I/O.

## What lives here now

`enums.py` holds the controlled vocabularies of incident response:

| Enum                  | Meaning                                              |
| --------------------- | ---------------------------------------------------- |
| `Severity`            | SEV1–SEV4                                             |
| `IncidentStatus`      | where the incident is in its lifecycle                 |
| `EvidenceType`        | what kind of observation an evidence record holds     |
| `ActionStatus`        | lifecycle of a proposed remediation                   |
| `ApprovalDecision`    | APPROVED / REJECTED                                   |
| `VerificationStatus`  | whether a mitigation actually worked                  |

They are `StrEnum` members, so they serialise to their own string value.

**Why the enums live here and not next to the ORM models.** The future agent
layer, the API schemas and the application services all need to talk about
`SEV1` and `MITIGATION_PENDING`. If those enums were declared inside
`app/infrastructure/database/models.py`, every one of those layers would have to
import SQLAlchemy to refer to them, and the domain would be welded to its own
persistence technology. The SQLAlchemy models import *from* this module, never
the other way around — the dependency points inwards, towards the domain.

## What does not live here yet

Domain *behaviour*: the rules that decide whether a hypothesis is well
supported, whether an incident may move from `VERIFYING` to `CLOSED`, or what
counts as enough evidence to propose an action. Those become methods or
functions in this layer once the application layer has real use cases to
exercise them.

## Rules for this layer

* Pure Python. No FastAPI, no SQLAlchemy, no I/O, no framework imports.
* It describes *what is true* about incident response, not how it is stored.
  The database mapping lives in `app/infrastructure/database/models.py`, and
  every entity there is a thin persistence shell over a concept from here.
* The LangGraph runtime state is **not** a domain entity. See the note in the
  root README: an in-flight investigation's scratch state and its durable
  record are different things with different lifetimes.

See the "Domain model" section of the root README for why the incident is split
across seven tables instead of one wide table.
