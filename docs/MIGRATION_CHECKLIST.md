# Work order migration checklist

Use this worksheet for a synthetic rehearsal. A service owner should define the actual acceptance rules before any live migration. The example below covers closed orders and corrections to a completion code.

## Before the trial

| Question | Decision in this example | What a receiving team should record |
|---|---|---|
| What identifies a closure? | One closure per order ID | Source namespace, identifier scope and whether a reopened order starts a new lifecycle |
| What may change? | Only the completion code on the next revision | Allowed fields, version authority, required evidence and approver |
| What is the source of truth? | Fixed input records and a separate expected-state specification | Source snapshot, cutoff, record totals, field mapping and authoritative owner |
| What must match? | Each order, its asset, accepted states and one closure effect | Per-record checks, totals, tolerated deviations and escalation owner |
| What is the recovery boundary? | One local SQLite transaction | Systems involved, acknowledgement semantics, retry limits and observable side effects |
| When should a trial stop? | Unexpected state, conflicting data or a missing revision | Explicit stop criteria, previous transfer method and who can authorize a restart |

## Rehearsal

1. Save the source revision and input digests. Check that a clean run produces 100 orders and 100 closure effects per format.
2. Stop a worker before commit 35. Confirm 34 committed orders at the checkpoint. Reconcile the remaining work after restart.
3. Interrupt the correction to OS-056 on both sides of commit 106. Compare the two checkpoints. Both final histories should include versions 3 and 4 and one committed closure for this order.
4. Change the asset with the wrong-asset control. Verify the checker names OS-075 even though the total stays at 100.
5. Try a conflicting v4 and a missing v4 in separate runs. Verify the preserved state, the affected order ID and the review reason. Record how an operator would resolve the exception.
6. Repeat with the second input format. Record differences, explain each one and keep failures alongside successful tests.

## If a remote receiver cannot recognize duplicates

A timeout can occur after the receiver has committed a change. The sender may have no acknowledgement. An empty local queue alone cannot tell the operator what happened remotely.

| Evidence available after a timeout | Next step in a review procedure |
|---|---|
| Receiver confirms the same request ID and same resulting state | Link that confirmation to the delivery. Verify downstream effects before marking it reconciled. |
| Receiver supports durable duplicate detection and the original request is still within its retention period | Follow the agreed retry policy with the original request ID and identical payload. Check the recorded effect. |
| Receiver can confirm no effect and no request still in progress | Obtain authorization for a controlled retry. Compare the resulting record and effect with the expected state. |
| Result is uncertain, request identifiers are unavailable or data disagree | Pause automatic retries for the affected operation. Assign an owner, retain the source and destination evidence, and reconcile before acting. |

A new correction needs its own identity. A repeat of that correction must keep the same identity. Agree on how long the receiver retains each identity and whether it also covers downstream effects. The local demo does not call a remote system or implement this procedure.

## Acceptance and fallback

- Record the reviewer, date, tested revision, environment, unresolved IDs, evidence and disposition.
- Keep the previous transfer path available until the responsible team has reconciled in-flight deliveries and approved the switch. Before reverting, account for writes already accepted by the new destination.
- Record which actions are automated and which require human review. In this example, gaps and conflicts stay visible in the delivery journal. Resolution is outside the demo.
- Keep sensitive or operational records outside public repositories. Only synthetic examples belong here.
