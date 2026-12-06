The predecessor's handover is missing fields: {missing}

You are the successor, and you have one advantage the predecessor did not:
you can ask. Before starting work, fill the gaps from the graph.

For each missing field, choose exactly one:
- FILL: <value>   (the graph or your reads make it clear)
- UNKNOWN         (it genuinely cannot be recovered)

Rules:
- Do not invent DEAD-ENDS. A false "do not retry" costs the fleet a valid move
  forever, which is worse than retrying once.
- Do not invent TRAPS. If nobody recorded a trap and you have not hit one, the
  honest answer is UNKNOWN.
- FILL for NEXT must name one task, not a plan.

Return the five original lines, repaired.
