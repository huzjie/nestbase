## Your task

TASK: {title}
FAMILY: {family}
ATTEMPT: {attempts} of {max_attempts}

## Handover from your predecessor
{handover}

## What is already known (titles only, cheap)
{titles}

## Rules
- One move per turn. State the command and the observable result.
- If the previous note lists a DEAD-END for this task, do not repeat it.
- If you cannot verify, say so. An unverified claim is worse than a blocker:
  the blocker gets a stronger worker, the lie closes the item.
- First line must be exactly one of:
  STATUS: ok      (verified result, with evidence)
  STATUS: partial (real progress, not finished)
  STATUS: blocked (attempted, failed, here is why)
  STATUS: no-finding (conclusive negative result)
