# M6 PostgreSQL integration correction

## CI failures addressed

The 29 November 2026 PostgreSQL integration run selected 12 tests: 10 passed and 2 failed.

### 1. Episodic-memory fingerprint width and lifecycle stability

`coala_episode.payload_fingerprint` is `CHAR(64)` with a lowercase SHA-256 check. The Python `_episode_fingerprint()` function previously returned a `repr(...)` string of unbounded length, causing PostgreSQL `StringDataRightTruncation` during insert.

The function now emits a deterministic SHA-256 hexadecimal digest over a canonical JSON representation of the recorded episode content. The fingerprint is an insert-time idempotency identity. PostgreSQL lifecycle compare-and-set updates no longer recompute or overwrite it when verification metadata is added to the episode payload. A retry with the original idempotency key therefore resolves to the already reviewed episode rather than being mistaken for different content.

### 2. B2 recovery artifact evidence wire format

`RecoveryProcedureArtifact.canonical_bytes()` serializes evidence as arrays of two strings:

```json
"evidence": [["evidence-type", "evidence-id"]]
```

The PostgreSQL reader incorrectly expected objects with `evidenceType` and `evidenceId` keys. The reader now decodes the canonical two-element arrays, validates their shape, reconstructs `EvidenceReference` values, and retains the existing canonical-byte and SHA-256 integrity checks.

## Regression coverage

- Unit test: episode content fingerprint is a deterministic 64-character SHA-256 digest and changes when recorded content changes.
- Unit test: B2 artifact evidence-pair round-trip matches the canonical bytes; malformed object-shaped evidence is rejected.
- PostgreSQL integration regression: retrying the same episode idempotency key after independent verification returns the verified stored episode.
- Existing PostgreSQL integration test continues to verify B2 artifact publish/retrieve across adapter reconstruction.

## Validation performed in the authoring environment

- 185 framework-independent unit tests passed.
- 39 targeted persistence, memory and B2 tests passed (subset of the 185).
- Python compilation and AST parsing passed for all 123 source/test Python files.
- Real PostgreSQL execution was not available in the authoring environment. The two reported database failures must be rechecked in GitHub Actions.
- LangGraph/LangChain-dependent tests also require the locked CI environment and were not claimed as locally validated here.

## Files changed

- `src/supply_chain_agent/memory/episodic.py`
- `src/supply_chain_agent/persistence/postgres_memory.py`
- `src/supply_chain_agent/persistence/postgres_mechanisms.py`
- `tests/unit/memory/test_memory_lifecycles.py`
- `tests/unit/persistence/test_postgres_artifact_codec.py` (new)
- `tests/integration/test_postgres_persistence.py`

No migration, dependency, lockfile, or workflow change is included. Ruff remains disabled as previously agreed and is scheduled for the final cleanup pass after M6.
