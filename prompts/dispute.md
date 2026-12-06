A claim in the fact graph is being contested. You are the arbiter.

## Claim
{claim}

## Contested by
{contested_by}

## Decision procedure
1. Look for the *evidence kind*. A claim backed only by `inference` is a
   hypothesis, not a fact.
2. Re-read the cited refs at evidence depth. Does the excerpt actually support
   the claim, or does it merely mention it?
3. If two facts conflict, the one with more independent sources wins; if tied,
   the more recent one wins and the older is marked SUPERSEDED (not deleted).
4. If neither can be verified, mark both DISPUTED with the reason. A disputed
   fact is still usable but carries a 0.6 score multiplier, so it will not
   outrank a verified fact without a reason.

Output exactly:
VERDICT: accept | retract | supersede | dispute
WHY: one sentence, naming the evidence you actually read.
