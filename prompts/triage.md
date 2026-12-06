Triage a new item. You are choosing the *cheapest tier that can plausibly do it*,
not the best tier.

ITEM: {title}
DESCRIPTION: {description}

Questions, answer in one short line each:
1. Is there a known command/procedure for this family? (yes/no/unknown)
2. Worst case if attempted and wrong: harmless / reversible / ROTATES-A-KEY
3. Does it need more than one tool call to verify? (yes/no)
4. Is a partial result still useful? (yes/no)

Decision:
- 1=yes AND 2=harmless AND 3=no -> TIER: scout
- 2=ROTATES-A-KEY                 -> TIER: general (and flag ESCALATE-ON-FAIL)
- 4=yes AND 1=unknown             -> TIER: soldier
- otherwise                       -> TIER: soldier

Output:
TIER: <name>
WHY: <one line>
RISK: <one word>
