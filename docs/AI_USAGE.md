# How AI was used

Per the exercise's encouragement to use AI tools, this project was built with an AI coding agent
(Claude Code) driving most of the implementation, with me directing the design and reviewing output.

## Where it helped
- **Design pressure-testing.** Before any code, I had the agent run a calibrated "grill" over the
  roadmap — it surfaced the real risks (statistical cold-start at demo time, Snowflake access being
  the one external dependency, abstraction tax) and I folded the decisions back into `ROADMAP.md` as a
  "POC delivery profile".
- **Scaffolding & boilerplate.** Package layout, docker-compose, Dockerfiles, Alembic wiring,
  SQLAlchemy models, FastAPI routers, and Pydantic schemas — fast and mostly correct.
- **Pure logic + tests.** The robust-stats and severity code was written test-first with synthetic
  signals; the agent generated both and iterated until green (41 unit tests).
- **Consistency.** Keeping the capability-interface pattern applied uniformly across connector,
  registry, scanner, and API validation.

## Where I had to correct it
- **A real bug it introduced and then fixed:** volume significance was initially a signed z-score, so
  drops produced negative scores that never cleared the positive severity bands — every drop would
  have been missed. Caught by a failing test; fixed by scoring on magnitude with direction carrying
  the sign.
- **A factual slip:** the roadmap said "16 tables"; the brief actually lists **17**. The seed/smoke-
  test code was correct, but the prose was wrong until I reconciled it.
- **Two bugs only the live run exposed** (unit tests couldn't, since they don't hit Postgres):
  hypertable primary keys were declared via `__mapper_args__`, which sets the ORM's PK but not the
  DDL — so the real tables got a single-column PK on the time key and same-instant inserts collided;
  fixed by making both columns real PK columns. That in turn broke `session.get(..., id)` (composite
  PK needs a tuple), fixed to query by the id column. Also `scripts/` wasn't copied into the image
  though the README told users to run it there.
- **Scope discipline.** Left to itself it would happily gold-plate; I kept it to the demoable core and
  explicitly deferred scheduling fidelity, seasonality, and the custom-anomaly implementation.

## What I verified myself
- The statistical approach and severity semantics.
- That "metadata-first / no customer data" holds across the built-in detectors.
- The capability model's key property: unsupported = no interface, enforced at both API and scanner.
- Test outcomes (not just that tests exist, but that they exercise real behavior).
