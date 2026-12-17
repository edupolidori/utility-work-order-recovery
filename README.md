# Utility work order recovery

An offline Python and SQLite example of recovering a work-order transfer after its receiving process stops. A local persistent inbox accepts a second batch while the worker is down. On restart, the worker must recognize repeat deliveries without closing an order twice.

The example uses **100 synthetic orders** associated with 25 fictitious assets. It runs the same workload independently from flat CSV and nested JSON Lines inputs.

## Quick start

Use a current Python 3 installation with the standard SQLite module. This code uses Python 3.9 or newer. No packages, accounts, servers or network connections are needed.

Extract the project first. From the folder containing `demo.py`, run the following commands.

### Windows

```powershell
py -3 demo.py --open
py -3 -m unittest discover -s tests -v
```

### Linux and macOS

```sh
python3 demo.py --open
python3 -m unittest discover -s tests -v
```

Omit `--open` for terminal-only operation. The program always writes a standalone HTML report, prints its location, and saves the data used to build it. Open the report locally in a browser with JavaScript enabled for the format switch and journal filters.

## Follow one order

1. The first batch contains OS-001 through OS-060.
2. The coordinator starts a worker in a separate process. By default, this worker exits abruptly immediately after committing delivery 60.
3. While the worker is stopped, the coordinator queues OS-056 through OS-100. This includes five repeats.
4. A new worker opens the same SQLite database and processes pending deliveries.
5. Search for **OS-056** in the report. Its original delivery is marked **applied**. Its second delivery is marked **replay**. Only the first closure creates an effect.

| Per input format | Expected value |
|---|---:|
| Incoming deliveries | 105 |
| Identical repeat deliveries | 5 |
| Distinct orders at the destination | 100 |
| Committed closure effects | 100 |
| Missing, unexpected or mislinked orders | 0 |

The CSV and JSON Lines runs represent the same orders. Adding their counts would double-count the workload.

## Experiments

Replace `python3` with `py -3` on Windows. Each run uses a fresh directory. With `--out`, supply a directory that does not exist.

```sh
python3 demo.py --stop 35 --boundary before
python3 demo.py --case missing
python3 demo.py --case wrong-asset
python3 demo.py --case conflict
```

| Experiment | Expected observation | Exit code |
|---|---|---:|
| Normal run | 60 orders committed before restart. All 100 reconcile. | 0 |
| Stop before commit 35 | 34 committed, 26 still pending from batch 1, then 71 pending after batch 2. All 100 reconcile. | 0 |
| Missing | OS-100 is absent from the second batch. | 1 |
| Wrong asset | OS-075 points to AT-99. The total still equals 100. | 1 |
| Conflict | The second delivery of OS-056 changes the asset. The original is preserved and the conflict is reported. | 1 |

The negative controls deliberately fail reconciliation. CLI usage and execution errors return 2. Exit code 73 belongs only to the first, deliberately interrupted child worker. The coordinator verifies that exit before continuing.

## Output

The default output is a new folder under `runs/`. Keep generated files outside source control.

| File | Purpose |
|---|---|
| `report.html` | Offline, searchable comparison of the two runs |
| `report.json` | Run parameters, UTC timestamps, worker exits, counts, findings, versions and SHA-256 digests |
| `A/destino_A.csv` and `B/destino_B.csv` | Final order states |
| `A/efeitos_A.csv` and `B/efeitos_B.csv` | One row per committed closure, sourced from the effect journal |
| `A/deliveries.csv` and `B/deliveries.csv` | All normalized deliveries and their outcomes, including replays |
| `A/queue.sqlite3` and `B/queue.sqlite3` | Separate inbox, destination and journal for each adapter |

## Why this design

- **Adapters** convert two structures into the same closure event. Only synthetic final closures are supported.
- **Inbox** retains every delivery. The worker takes an immediate SQLite write transaction and selects the earliest pending record.
- **Destination** uses the order ID as the identity for a single final closure. A replay must match its asset, state and version. A changed payload requires review.
- **Effect journal** records each destination insert through a database trigger. The order, its effect and the delivery outcome commit together. The reconciliation step checks the journal independently of the number of destination rows.
- **Reconciliation** uses a separate fixture specification. It checks expected records, missing or extra IDs, version and asset assignments, unexpected replays and duplicate effects. The two exports must also agree across formats.

See [Test protocol and review checklist](docs/TEST_PROTOCOL.md) for the data contract, recovery boundaries and a reproducibility template.

## Scope and limitations

This is a single-host experiment with a single SQLite transaction boundary. It simulates worker loss while the coordinator remains available. It cannot establish exactly-once effects across a remote service, physical delivery, a message broker or an external database. It does not exercise live field equipment, commercial GIS software, production alarms, rollback of a production cutover, throughput, or electric service reliability. No operational data are included.

The initial implementation, tests, synthetic fixtures and documentation were generated with AI assistance. The examples are intended for technical inspection, modification and reproduction. No independent deployment or field validation is claimed.
