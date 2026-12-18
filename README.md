# Utility work order recovery

What happens if a work order closes, the receiving process stops, and the source sends the order again with a correction? This offline Python and SQLite example distinguishes a correction from a repeat delivery and checks whether recovery closed the same order twice.

The example processes **100 synthetic orders** linked to 25 fictitious assets. CSV and nested JSON Lines represent the same workload. Each format runs in a separate local database. Read the counts per format.

## Quick start

Use Python 3.9 or later with its standard SQLite module. The examples need no external packages, servers or accounts. In the directory containing `demo.py`, run the following commands.

### Windows

```bat
py -3 demo.py --open
py -3 demo.py --case revisions --interrupt-revision before --open
py -3 -m unittest discover -s tests -v
```

### Linux and macOS

```sh
python3 demo.py --open
python3 demo.py --case revisions --interrupt-revision before --open
python3 -m unittest discover -s tests -v
```

Omit `--open` to run in a terminal. The coordinator prints the path to an offline HTML report. Each run creates a new folder under `runs/`. For `--out`, choose a directory that does not yet exist.

## Follow OS-056

The coordinator queues OS-001 through OS-060 and starts a worker. By default the worker exits immediately after committing delivery 60. The coordinator queues OS-056 through OS-100 while the worker is down. A fresh worker uses the same database. The first five records in batch 2 repeat previous closures.

The `revisions` case adds a third batch. Search for **OS-056** in either report tab. Each version describes an already closed order on asset AT-06.

| Delivery | Version | Completion code | Outcome | What changes |
|---:|---:|---|---|---|
| 56 | 3 | UNSPECIFIED | applied | Records the initial closure |
| 61 | 3 | UNSPECIFIED | replay | Keeps the same state |
| 106 | 4 | REPAIRED | revised | Corrects the completion code and records a new state |
| 107 | 4 | REPAIRED | replay | Keeps the correction |
| 108 | 3 | UNSPECIFIED | stale | Retains v4 and records the late delivery |

The first two rows also appear in the default run. One order can have two accepted states while its closure journal contains one entry.

| Per input format | Default run | Revisions |
|---|---:|---:|
| Deliveries | 105 | 108 |
| Orders | 100 | 100 |
| Replays | 5 | 6 |
| Accepted corrections | 0 | 1 |
| Stale deliveries | 0 | 1 |
| Accepted history entries | 100 | 101 |
| Committed closures | 100 | 100 |
| Items requiring review | 0 | 0 |

## Interrupt a correction

With `--case revisions`, add `--interrupt-revision before` or `--interrupt-revision after` for a second deliberate worker exit at delivery 106. The first exit still occurs in batch 1. Inspect the OS-056 sequence and the second checkpoint in the HTML report.

| Second interruption | State at exit | Pending | Final state after restart |
|---|---|---:|---|
| Before commit 106 | v3, 100 accepted states, 100 closures | 3 | v4, 101 accepted states, 100 closures |
| After commit 106 | v4, 101 accepted states, 100 closures | 2 | v4, 101 accepted states, 100 closures |

## Other experiments

Append each option to `python3 demo.py` or `py -3 demo.py`.

| Options | What to check | Exit |
|---|---|---:|
| `--stop 35 --boundary before` | 34 committed, 26 pending from batch 1 and 71 pending after batch 2. All 100 orders reconcile. | 0 |
| `--case missing` | OS-100 is absent. | 1 |
| `--case wrong-asset` | OS-075 points to AT-99. Each database still contains 100 orders. | 1 |
| `--case conflict` | A repeat of OS-056 changes its asset. The original asset remains AT-06. | 1 |
| `--case revision-conflict` | Another v4 claims INSPECTED. OS-056 stays at v4 with REPAIRED. | 1 |
| `--case version-gap` | Version 5 arrives while OS-056 is at v3. The worker holds v5 for review and leaves v3 intact. | 1 |

Negative controls deliberately print `CHECK FAILED` and return 1. The test suite checks that they fail for the expected reasons. The coordinator returns 2 for usage or execution errors. Exit 73 belongs to an intentionally interrupted child process.

## Inspect a run

| File | Purpose |
|---|---|
| `report.html` | Searchable per-format delivery journal, sequence and checkpoints |
| `report.json` | Versions, scenario, UTC timestamps, exit codes, findings, checkpoints and SHA-256 digests |
| `current.csv` | Latest accepted version and completion code per order |
| `history.csv` | Each accepted state and the delivery that produced it |
| `deliveries.csv` | All deliveries, outcomes and reasons, including review items |
| `destino_A.csv` or `destino_B.csv` | Original four-column destination format |
| `efeitos_A.csv` or `efeitos_B.csv` | One row per committed closure |
| `queue.sqlite3` | Local inbox, orders, history and effects |

The two reports sit at the run root. The other files sit in the `A/` and `B/` subdirectories. Keep generated files out of source control. Run this version in a new directory. It does not migrate databases from older runs.

## Design and review

- The worker reads the oldest pending delivery under an immediate SQLite transaction. A destination insert records one closure and an initial history row. An accepted correction updates the order and adds only a history row. The transaction includes the delivery outcome.
- The verifier compares per-record values, history and delivery outcomes with a fixed scenario specification. It also checks for duplicate effects and compares all five CSV outputs across adapters. Both formats could agree on a wrong result, as the wrong-asset case illustrates.
- The [test protocol](docs/TEST_PROTOCOL.md) defines the policy, SQL checks and reproduction record. The [migration checklist](docs/MIGRATION_CHECKLIST.md) covers trial acceptance and uncertain remote results.

## Scope and limitations

This exercise uses one host, a local SQLite transaction and an available coordinator. It tests synthetic closures and completion-code corrections. It excludes reopens, live equipment, remote side effects, commercial GIS integration, production cutover, throughput and electric service reliability. The revision rules are example assumptions that a receiving team would need to validate.

The implementation, synthetic inputs, tests and documentation were developed with AI assistance. The repository supports technical inspection and reproduction. It makes no claim of independent field validation, deployment or third-party adoption.
