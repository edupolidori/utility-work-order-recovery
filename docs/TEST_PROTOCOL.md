# Reproducing a recovery test

## Question

Can a receiving worker recover after an abrupt exit, accept a legitimate correction, and still record only one closure for each order? Can the verifier identify incorrect records even when the totals match?

## Inputs and assumptions

The word “lote” in a fixture name means batch. Each input format represents the same synthetic workload. The runner checks the bytes against `fixtures/SHA256SUMS`. Checksums identify content and do not establish who ran the test.

| Field | A, flat CSV | B, JSON Lines |
|---|---|---|
| Order ID | order_id | order.id formatted as OS- and three digits |
| Asset ID | asset_id | equipment.key formatted as AT- and two digits |
| State | status equals CLOSED | state_code C maps to CLOSED |
| Revision | version | order.revision |
| Completion | completion_code | completion_code |

The initial asset number for order n is 1 + ((n − 1) mod 25). The initial version is 1 + floor((n − 1) / 25). IDs range from OS-001 to OS-100. The first observed version is the starting snapshot, which can be greater than 1. The first two batches omit the completion field and use the default UNSPECIFIED. The third batch supplies it explicitly. Other allowed codes are INSPECTED, REPAIRED and REPLACED.

## Example decision rules

The worker evaluates the following rules in order. This is a deliberately narrow policy for correcting a closed order. The service owner would define the permitted changes for each real interface.

| Condition | Outcome | Destination action |
|---|---|---|
| No prior closure | applied | Insert one order, one history entry and one closure effect |
| Asset differs from the accepted asset | conflict | Preserve current state and request review |
| Older version, same asset | stale | Keep the newer state |
| Same version, same completion code | replay | Retain one copy of the accepted state |
| Same version, different completion code | conflict | Preserve current state and request review |
| A version is missing | gap | Hold the incoming delivery for review |
| Next version repeats or clears the code | conflict | Preserve current state and request review |
| Next version explicitly changes the code | revised | Update the current state and append history without a new closure |

An earlier gap remains in the journal if the missing version arrives later. For example, v3 → v5 → v4 leaves v4 current, with the original v5 held. A held row is never retried automatically. Any review item fails reconciliation even if no deliveries remain pending. This example has no operator-resolution workflow.

## Interruption and recovery

1. The coordinator commits 60 inbox rows, launches a worker and observes its intentional exit (73). The worker exits before or after a selected transaction in batch 1. Try `--stop 1`, `--stop 35` or `--stop 60` with `--boundary before` and `--boundary after`.
2. The coordinator reopens the database and counts the committed orders, effects and pending deliveries. Before commit 35, 34 orders are committed. After commit 35, 35 are committed.
3. The coordinator queues the remaining inputs. Batch 2 contains 45 deliveries including five repeats. In `revisions`, batch 3 adds three deliveries. With `--interrupt-revision`, the next worker also exits during delivery 106. Compare the recorded version, completion code, pending count, history count and effect count. A final worker drains the queue.
4. The verifier checks the first checkpoint, the optional second checkpoint, database integrity, pending count and five CSV exports. It compares the actual states and delivery sequence to a separate scenario specification. Matching A and B is necessary but insufficient.

The worker stops on either side of the transaction boundary. A before-commit exit occurs after the SQL writes and before commit, so the unfinished transaction rolls back. An after-commit exit preserves the change. The coordinator remains running. This does not simulate power loss or a remote acknowledgement failure.

## Acceptance cases

Run the commands in the [README](../README.md). The normal and revisions scenarios must exit 0. Check both adapters independently. The first two batches remain unchanged across positive cases.

| Case | Deliveries | Accepted states | Closure effects | Expected observation |
|---|---:|---:|---:|---|
| normal | 105 | 100 | 100 | Five replays, no reviews |
| revisions | 108 | 101 | 100 | OS-056 ends at v4 with REPAIRED, six replays overall and one stale event |
| missing | 104 | 99 | 99 | OS-100 missing |
| wrong-asset | 105 | 100 | 100 | OS-075 mapped to AT-99 |
| conflict | 105 | 100 | 100 | OS-056 retains AT-06 |
| revision-conflict | 109 | 101 | 100 | OS-056 retains v4 with REPAIRED |
| version-gap | 106 | 100 | 100 | OS-056 retains v3 with UNSPECIFIED |

The last five cases must exit 1 and identify the expected order. They change normalized deliveries in memory. The gap case replaces batch 3 with a single v5. The revision conflict appends a conflicting v4. Original file digests still describe the unmodified inputs. Inspect `deliveries.csv` for the actual sequence.

## Independent inspection

After a run, open either database in read-only mode. In the revisions case, the first query should return five deliveries, the second two accepted states, and the third no exceptions. The last query should return no rows in a successful run.

```sql
SELECT seq, batch, version, completion_code, outcome, reason
FROM inbox WHERE order_id = 'OS-056' ORDER BY seq;

SELECT delivery, version, completion_code
FROM history WHERE order_id = 'OS-056' ORDER BY delivery;

SELECT o.order_id, COUNT(e.event_no) AS closures
FROM orders AS o LEFT JOIN effects AS e ON e.order_id = o.order_id
GROUP BY o.order_id HAVING COUNT(e.event_no) <> 1;

SELECT seq, order_id, outcome, reason
FROM inbox WHERE outcome IN ('gap', 'conflict', 'pending') ORDER BY seq;
```

An order absent from both tables would evade the third query. Compare each ID against the source specification as well. The suite includes tampering checks for unchanged totals, an interrupted update and a duplicate effect in an export.

## Reproduction record

Keep separate records for separate runs. Distinguish personal reproduction from review by another engineer. Record failures and any changes needed to obtain a result.

| Field | Observation |
|---|---|
| Date and platform | |
| Source commit or archive digest | |
| Python and SQLite versions | |
| Command and interruption points | |
| Counts immediately after each interruption | |
| OS-056 accepted states and closure count | |
| Negative control and affected ID | |
| Unresolved results or changes needed | |
| Reviewer role and relationship, if shared with permission | |

For uncertain remote outcomes and fallback decisions, see the [migration checklist](MIGRATION_CHECKLIST.md).
