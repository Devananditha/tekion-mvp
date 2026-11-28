"""PRAVEX Planner v3: calendar-aware, gap-filling, promise-aware scheduling core.

Layers (see docs/REENGINEERING_GUIDE.md):
  model      - typed resources/jobs + eligibility (+ adapter for the legacy v1 dataset)
  timeline   - interval calendars with shift windows, absences and gap-filling insertion
  dispatch   - serial schedule generation (list scheduling) with pluggable policies
  verify     - independent schedule verifier (C1/C4/C5/C6/C7 style checks)
  metrics    - cohort-aware promise metrics + hard ceilings
  workload   - causal v3 workload generator (explicit load / promise-slack profiles)
  cpsat      - rolling-horizon CP-SAT improvement with heuristic warm start
  quoter     - available-to-promise quoting + stochastic execution robustness
"""
