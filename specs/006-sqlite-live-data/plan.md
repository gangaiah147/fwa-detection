# Plan: live reference data and thresholds in SQLite, with a SQL console

Feature 006. Spec: [spec.md](spec.md).

## Files

| File | Change |
|---|---|
| `src/fwa_agent/db.py` | New. `Database`: one shared connection, lock, pragmas, `transaction()`, `fetch_all`, `fetch_one`, `execute`, `execute_many`, `apply_schema` (FR-601). |
| `src/fwa_agent/sql/schema.sql` | New. All tables, CHECKs and append-only triggers (FR-602, FR-604, FR-609). Shipped as package data. |
| `src/fwa_agent/store.py` | Uses `Database`; DDL moved to `schema.sql`; public methods unchanged (FR-603). |
| `src/fwa_agent/reference_repo.py` | New. `seed_from_csv`, `load` (FR-605). |
| `src/fwa_agent/config_repo.py` | New. `TUNABLE_SECTIONS`, `flatten`, `seed_from_file`, `load` (FR-606 to FR-608). |
| `src/fwa_agent/pipeline.py` | `from_paths` seeds and loads from the DB; `AgentContext.reload()` called by `run()` and `score_claim()` (FR-611 to FR-613). |
| `deploy/db-console/Dockerfile` | New console image (FR-621). |
| `deploy/k8s.yaml` | `db-console` sidecar, service port 30801 (FR-622, FR-623). |
| `specs/001-.../contracts/agent-result.schema.json` | `config_version` pattern allows `+db.N`. |
| Constitution, `CLAUDE.md`, `architecture.md`, `samples/api/README.md`, `thresholds.json` `_note` | Docs. |

The rules do not change. `api.py` gains one endpoint, `POST /reference/reload` (FR-615), at the user's request.

## Module interfaces

```python
# db.py
class Database:
    def __init__(self, path: Path | str) -> None
    path: str
    def transaction(self) -> ContextManager[sqlite3.Connection]   # commit or roll back, holds the lock
    def fetch_all(self, sql: str, params: Sequence = ()) -> list[tuple]
    def fetch_one(self, sql: str, params: Sequence = ()) -> tuple | None
    def execute(self, sql: str, params: Sequence = ()) -> int      # rowcount, own transaction
    def execute_many(self, sql: str, rows: Iterable[Sequence]) -> None
    def apply_schema(self) -> None

# reference_repo.py
def seed_from_csv(db: Database, config: dict, root: Path = ROOT) -> dict[str, int]  # rows per table, {} if seeded
def load(db: Database) -> Reference

# config_repo.py
TUNABLE_SECTIONS: tuple[str, ...]
def flatten(config: dict) -> dict[str, Any]          # "bands.high" -> 70, lists kept whole
def seed_from_file(db: Database, file_config: dict) -> int   # rows inserted, 0 if seeded
def load(db: Database, file_config: dict) -> dict    # validated; "version" set per FR-608

# pipeline.py
@dataclass
class AgentContext:
    config: dict; reference: Reference; store: Store; audit: AuditLog
    file_config: dict | None = None     # set by from_paths; None means static (no reload)
    def reload(self) -> None            # raises FileRejected("CONFIG_INVALID", ...)
```

## Why a sidecar for SQL
The console is a demo and support tool, not part of the agent's contract. A sidecar keeps SQL execution out of the product API, needs no auth code in the product, and can be removed by deleting one container. The only new endpoint is the reload, which runs no user SQL.

## Concurrency
Two processes open the file: the API and the console. WAL lets readers run during a write, and `busy_timeout` makes a writer wait instead of failing. The API still has one writer thread at a time (its run lock).

## Risks
See spec section 7.
