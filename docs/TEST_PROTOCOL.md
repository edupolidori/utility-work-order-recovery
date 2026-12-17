# Reproducing a recovery test

## Question

After an interrupted transfer, can the destination reconcile all expected closures, detect a conflicting message and distinguish repeated deliveries from repeated business effects?

## Input contract

The files keep the original exercise names. The word "lote" means batch. Each format represents the same workload.

| Canonical field | A, flat CSV | B, one JSON object per line |
|---|---|---|
| Order ID | order_id | order.id formatted as OS- and three digits |
| Asset ID | asset_id | equipment.key formatted as AT- and two digits |
| State | status equals CLOSED | state_code C maps to CLOSED |
| Revision | version | order.revision |

For each order number n from 1 to 100, the asset number is 1 + ((n - 1) mod 25) and the expected revision is 1 + floor((n - 1) / 25). Each order has one valid final closure. Higher revisions of the same ID are held for review in this exercise. A real system with corrections, reopens or multiple legitimate revisions would need an explicit transition policy.

The runner checks each input against the bundled SHA-256 manifest. Negative controls modify only the normalized second batch in memory. The report records the chosen case and the hashes of the unmodified input files. The exports and journal let a reviewer inspect the records actually processed. Hashes identify bytes and do not establish authorship or independent execution.

## Recovery boundary

The first worker is a child process. Its deliberate exit leaves the coordinator running. The coordinator opens the file again, observes the durable state, adds the second batch and starts a fresh worker. No external process or service is targeted.

- With `--boundary after`, the selected delivery has committed when the worker stops.
- With `--boundary before`, the worker exits after issuing its SQL writes but before commit. SQLite rolls back the unfinished transaction. The selected delivery remains pending.
- `--stop` accepts the first batch positions 1 through 60. Try positions 1, 35 and 60.
- The local write trigger tracks every applied closure. An unchanged replay creates no new closure. A changed payload remains visible as a conflict in the journal and fails the check.

For an example where the destination cannot recognize duplicates, consider a remote endpoint that accepts a closure but drops its acknowledgement. Before retrying, check whether the endpoint can look up the original request ID. Without that capability, record the uncertain status for reconciliation and operator review. This demo cannot simulate a remote endpoint's side effects.

## Independent check

A reviewer can inspect the CSV exports directly or open the SQLite file read-only after the worker exits. These queries apply to either database.

```sql
SELECT batch, outcome, COUNT(*) AS deliveries
FROM inbox
GROUP BY batch, outcome
ORDER BY batch, outcome;

SELECT seq, batch, order_id, asset_id, status, version, outcome
FROM inbox
WHERE order_id = 'OS-056'
ORDER BY seq;

SELECT order_id, COUNT(*) AS closures
FROM effects
GROUP BY order_id
HAVING COUNT(*) <> 1;

SELECT o.order_id
FROM orders AS o
LEFT JOIN effects AS e ON e.order_id = o.order_id
WHERE e.order_id IS NULL;
```

The first two queries describe delivery outcomes. The last two should return no rows in a normal run. Those queries alone cannot detect an order absent from both tables. Use the independent expected set in `workorders/reconcile.py` to check completeness.

## Acceptance checks

- Verify that the two formats were processed into separate databases and agree on the final state and effects.
- Confirm OS-056 to OS-060 appear twice in each delivery journal but only once in each effect journal.
- Confirm the interrupted transaction test leaves the same counts for orders and effects at the checkpoint.
- Confirm each negative control returns 1 and identifies the affected order. Two consistently wrong exports must still fail.
- Preserve unexpected failures and describe how any changes affect repeat processing. Use synthetic data only.

## Review record

Keep observations from different runs separate. Record actual results, including failures. A successful reproduction establishes only the behavior observed in the tested environment.

| Field | Observed value |
|---|---|
| Date and environment | |
| Source revision or archive digest | |
| Python and SQLite versions | |
| Command and chosen interruption point | |
| Counts immediately after interruption | |
| Counts at destination and in the journal | |
| Negative control and captured finding | |
| Changes needed to reproduce | |
| Unresolved issues and limitations | |
| Reviewer role and relationship, if shared with permission | |
