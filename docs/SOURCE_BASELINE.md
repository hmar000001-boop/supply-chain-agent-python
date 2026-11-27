# Source baseline and provenance

**Baseline review date:** 2026-11-27  
**Status:** archive-verified; Git commit identity not independently verified.

## Uploaded archives

| Input | SHA-256 | Role |
|---|---|---|
| `supply-chain-agent-main (12).zip` | `8d2fd8eb0aef0ea65704349469619d789351ec7b085dd55a23d5041153f62d4c` | Java application reference |
| `coala-fan-lan-langgraph-main (4).zip` | `d0332eecb431f3e498032bbb401f88fdb773fcf02a4266756142b494697018dd` | Java LaTeX book reference |

Both archives passed ZIP extraction. Neither contains a `.git` directory. Consequently, the book's recorded Java source commit `fa8cd5ec0742d7010dbba2c3646852e95062a419` is a manuscript-provided source reference, not a commit identity independently proven by the uploaded application archive. The new Python project must identify its own source commit through Git after it is created and pushed.

## Java application inventory

The supplied application archive has 11 Maven modules and 674 Java files across production and test source roots:

| Maven module | Production `.java` | Test `.java` |
|---|---:|---:|
| `supply-chain-agent-domain` | 53 | 4 |
| `supply-chain-agent-memory` | 52 | 7 |
| `supply-chain-agent-actions` | 59 | 6 |
| `supply-chain-agent-mechanisms` | 166 | 12 |
| `supply-chain-agent-core` | 4 | 0 |
| `supply-chain-agent-simulator` | 5 | 2 |
| `supply-chain-agent-planning` | 54 | 10 |
| `supply-chain-agent-runtime` | 38 | 11 |
| `supply-chain-agent-infrastructure-postgres` | 43 | 15 |
| `supply-chain-agent-app` | 4 | 1 |
| `supply-chain-agent-evaluation` | 107 | 21 |
| **Total** | **585** | **89** |

These are file counts, not a measure of equivalent Python package size. The port will preserve behaviors, contracts, authority boundaries, state lifecycles and evidence—not Java file count.

The Maven parent pins Java 21, LangGraph4j 1.8.20, LangChain4j 1.23.0 and PostgreSQL JDBC 42.7.8. The supplied CI uses PostgreSQL 16.4 and runs application tests plus experiment/evidence, security, backup/restore and checkpoint/restart checks.

## Book build authority

The authoritative entry point is `Tex/main.tex`. The root `main.tex` is only a wrapper which inputs it. `Tex/main.tex` includes `Tex/part3/content.tex`, which includes the six drafted chapters 19–24.

The root-level `part3/` and some other root-level TeX paths are stale duplicate material. They are not included by the authoritative book entry point. They must not be used as the source for the Python book. The authoritative conversion source is `Tex/part3/`.

The six active chapters contain 46 Java `lstlisting` environments and 35 `\BookSourceReferenceQR` source-reference macros. These counts are an initial conversion inventory; the Python edition should retain only excerpts that explain meaningful responsibilities and should generate new QR references from its accepted Python source commit.

## Historical audit and README caveats

The archive contains audit metadata and final audit documents tied to older Java snapshots. For example, `AUDIT_BASELINE_METADATA.json` records `supply-chain-agent-main (6).zip` with SHA-256 `ea765285e4a20520bd51cf49abaa02dedc8382015fce325862b4ab86dc1894a6`, and the root README describes a B1 correction package based on a different prior archive. These records are historical material, not proof that their source counts or conclusions apply to archive `(12)`.

The Python port must re-check relevant source/test behavior directly against archive `(12)`. In particular, the older audit's open findings should be treated as review leads to confirm, not silently copied as current defects or assumed resolved.
