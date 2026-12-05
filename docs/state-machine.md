# State machine

```mermaid
stateDiagram-v2
  [*] --> blocked
  [*] --> ready: planner
  blocked --> ready: all prerequisites succeeded
  blocked --> cancelled: upstream failure/cancellation
  ready --> running: atomic claim
  ready --> succeeded: human approval only
  running --> succeeded: fenced commit
  running --> retry_wait: transient failure / lease expiry
  retry_wait --> ready: backoff elapsed
  running --> failed: terminal failure / exhausted budget
  running --> needs_attention: unresolved external effect
  retry_wait --> needs_attention: unresolved effect and budget exhausted
  ready --> failed: budget exhausted
  running --> cancelled: cancellation (no unresolved effect)
  needs_attention --> succeeded: operator reconciles verified effect
```

Any nonterminal task may be stopped by the workflow deadline or operator cancellation. Unresolved prepared effects are preserved as `uncertain` rather than falsely labelled cancelled. A deadline produces workflow failure unless unresolved effects require attention. Terminal attempts retain their outcome even if an operator later reconciles the logical task.

A workflow remains active while tasks are running, ready or waiting for backoff; a ready human approval counts as outstanding work. When no such work remains, unresolved effects take precedence over failed/cancelled descendants. Durable success means every task succeeded. Cancellation and deadline stop new claims and reject ordinary durable completions. A late remote mutation may still happen, because local cancellation cannot retract a request already sent.

Generations increment on claim, not on heartbeat. The durable owner is the tuple `(task ID, generation, worker ID)` while status is running and the lease is valid. A retry does not change logical task identity. A worker cannot extend an already expired lease.
