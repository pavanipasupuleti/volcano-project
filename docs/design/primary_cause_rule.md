# Scoring rule for mixed-cause runs (draft)

- The truth file records every injected cause per run.
- Per scheduler, report two numbers:
  (a) the message names one of the injected causes;
  (b) the diagnoser also finds the other cause by checking the job spec against node labels,
      taints and capacity.
- Observed for one pair only (missing selector + 16 CPU): Volcano named the CPU cause, the
  default scheduler named the selector and taint causes. Other pairs are untested.
- Setup noise: pods aimed at KWOK nodes make the default scheduler report 1 selector mismatch
  (the worker) and 1 taint (the control plane). Judge by counts against the 3 eligible KWOK
  nodes; do not delete these lines.
- The diagnoser is frozen and tagged before v2 runs; v2 is run once.
