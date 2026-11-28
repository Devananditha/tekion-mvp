# PRAVEX Planner v3 - benchmark report (auto-generated)

Evidence: **SYNTHETIC - assumptions, not dealer observations**. Wall time 556.1 s on 1 CPU, Python 3.12.3. Re-run: `make planner-bench`.

`on-time (all orders)` uses every generated order as denominator, exactly like the earlier PRAVEX reports. `ceiling` is the oracle bound: orders whose requested promise is achievable even in an empty shop (eligible, in-shift, not impossible at arrival). No scheduler can exceed it.

## 1. Capability envelope: on-time % of ALL orders (mean over seeds)

| promise profile | load rho | seeds | ceiling | FIFO-v1 | EDD-v1 | FIFO-GF | EDD-GF | ATC-GF | EDD-PF | WEDD-PF | ATC-PF | MCF-PF |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| typical | 0.6 | 30 | 95.16 | 84.93 | 88.66 | 84.1 | 90.8 | 87.76 | 93.07 | 90.17 | 90.97 | 90.68 |
| typical | 0.8 | 30 | 95.08 | 71.71 | 73.95 | 64.7 | 64.12 | 70.35 | 88.64 | 83.73 | 83.05 | 84.35 |
| typical | 0.95 | 30 | 95.08 | 56.82 | 59.85 | 24.52 | 13.69 | 61.36 | 83.51 | 77.92 | 76.38 | 77.28 |
| tight | 0.6 | 10 | 93.62 | 76.69 | 79.66 | 75.07 | 79.48 | 78.03 | 87.67 | 84.41 | 84.45 | 84.67 |
| tight | 0.8 | 10 | 93.75 | 58.71 | 58.95 | 49.64 | 44.75 | 62.54 | 82.79 | 77.68 | 77.44 | 77.63 |
| tight | 0.95 | 10 | 93.64 | 41.16 | 37.26 | 12.09 | 6.91 | 54.54 | 78.16 | 72.12 | 71.16 | 71.75 |
| lenient | 0.6 | 10 | 96.4 | 90.03 | 89.59 | 90.14 | 93.95 | 91.63 | 95.12 | 93.62 | 93.3 | 93.97 |
| lenient | 0.8 | 10 | 96.59 | 80.51 | 74.54 | 75.18 | 71.82 | 76.09 | 90.33 | 86.76 | 84.75 | 86.78 |
| lenient | 0.95 | 10 | 96.57 | 66.62 | 63.82 | 25.76 | 14.22 | 66.32 | 83.54 | 79.31 | 76.9 | 77.93 |
| legacy | 0.6 | 10 | 56.28 | 46.12 | 37.33 | 45.33 | 38.22 | 41.85 | 54.99 | 54.57 | 54.14 | 54.61 |
| legacy | 0.8 | 10 | 55.65 | 33.85 | 17.9 | 28.32 | 13.27 | 32.06 | 53.47 | 52.43 | 51.57 | 52.3 |
| legacy | 0.95 | 10 | 55.63 | 23.15 | 8.81 | 4.71 | 1.25 | 27.96 | 52.05 | 50.73 | 49.65 | 50.3 |

## 2. Share of the ceiling attained (%), best policy vs legacy

| promise profile | rho | FIFO-v1 | EDD-v1 | EDD-PF | WEDD-PF | EDD-PF paired gain vs FIFO-v1 (pts) | EDD-PF win rate vs FIFO-v1 |
|---|---|---|---|---|---|---|---|
| typical | 0.6 | 89.25 | 93.17 | 97.81 | 94.76 | 8.14 | 100.0% |
| typical | 0.8 | 75.42 | 77.78 | 93.23 | 88.07 | 16.93 | 100.0% |
| typical | 0.95 | 59.76 | 62.95 | 87.83 | 81.96 | 26.69 | 100.0% |
| tight | 0.6 | 81.92 | 85.09 | 93.64 | 90.16 | 10.97 | 100.0% |
| tight | 0.8 | 62.64 | 62.89 | 88.31 | 82.86 | 24.08 | 100.0% |
| tight | 0.95 | 43.96 | 39.78 | 83.46 | 77.03 | 36.99 | 100.0% |
| lenient | 0.6 | 93.39 | 92.93 | 98.67 | 97.12 | 5.09 | 100.0% |
| lenient | 0.8 | 83.35 | 77.17 | 93.52 | 89.82 | 9.83 | 100.0% |
| lenient | 0.95 | 69.0 | 66.09 | 86.51 | 82.14 | 16.92 | 100.0% |
| legacy | 0.6 | 81.93 | 66.3 | 97.72 | 96.98 | 8.88 | 100.0% |
| legacy | 0.8 | 60.84 | 32.15 | 96.08 | 94.22 | 19.62 | 100.0% |
| legacy | 0.95 | 41.63 | 15.84 | 93.59 | 91.2 | 28.9 | 100.0% |

## 3. Headline cell (typical promises, rho=0.8) - distribution over seeds

| policy | mean | median | p10 | p90 | n | verifier-valid runs |
|---|---|---|---|---|---|---|
| FIFO-v1 | 71.71 | 71.77 | 66.93 | 75.07 | 30 | 30/30 |
| EDD-v1 | 73.95 | 73.63 | 70.13 | 76.87 | 30 | 30/30 |
| FIFO-GF | 64.7 | 65.23 | 59.0 | 69.4 | 30 | 30/30 |
| EDD-GF | 64.12 | 65.4 | 56.4 | 69.4 | 30 | 30/30 |
| ATC-GF | 70.35 | 70.4 | 67.47 | 72.4 | 30 | 30/30 |
| EDD-PF | 88.64 | 88.7 | 87.2 | 90.0 | 30 | 30/30 |
| WEDD-PF | 83.73 | 83.67 | 82.2 | 84.93 | 30 | 30/30 |
| ATC-PF | 83.05 | 83.16 | 80.73 | 84.4 | 30 | 30/30 |
| MCF-PF | 84.35 | 84.5 | 82.6 | 86.13 | 30 | 30/30 |

## 4. Scale (fixed 20 technicians / 12 bays, typical promises, rho=0.8)

| orders | ceiling | policy | runtime s | on-time all % | assigned % | % of ceiling | verified |
|---|---|---|---|---|---|---|---|
| 5000 | 95.28 | FIFO-v1 | 0.94 | 70.64 | 95.66 | 74.14 | True |
| 5000 | 95.28 | EDD-v1 | 0.93 | 73.82 | 89.82 | 77.48 | True |
| 5000 | 95.28 | FIFO-GF | 0.31 | 62.26 | 100.0 | 65.34 | True |
| 5000 | 95.28 | EDD-PF | 1.66 | 88.66 | 98.82 | 93.05 | True |
| 10000 | 95.08 | FIFO-v1 | 2.13 | 71.43 | 96.06 | 75.13 | True |
| 10000 | 95.08 | EDD-v1 | 1.95 | 73.08 | 89.48 | 76.86 | True |
| 10000 | 95.08 | FIFO-GF | 0.56 | 64.07 | 100.0 | 67.39 | True |
| 10000 | 95.08 | EDD-PF | 7.53 | 88.2 | 98.66 | 92.76 | True |

## 5. Quote-and-execute frontier (online reservation, stochastic durations, no shocks)

`quote adherence` = share of jobs finished by the promise PRAVEX quoted. `quote<=request` = share where the quote was no later than the customer's requested promise.

**rho=0.6** - naive 'quote what the customer asks' adherence: 73.0%

| margin (min + x*duration) | quote adherence % | quote<=request % | mean slip vs request (min) | p90 slip (min) |
|---|---|---|---|---|
| 0 + 0 | 37.3 | 87.3 | 13.6 | 14.3 |
| 30 + 0.25 | 78.9 | 55.9 | 29.6 | 68.3 |
| 60 + 0.25 | 89.5 | 44.6 | 44.8 | 98.3 |
| 90 + 0.25 | 94.1 | 37.9 | 62.5 | 128.3 |
| 120 + 0.5 | 97.9 | 26.3 | 98.8 | 184.7 |
| 180 + 0.5 | 99.3 | 20.2 | 145.3 | 244.7 |

**rho=0.8** - naive 'quote what the customer asks' adherence: 52.8%

| margin (min + x*duration) | quote adherence % | quote<=request % | mean slip vs request (min) | p90 slip (min) |
|---|---|---|---|---|
| 0 + 0 | 28.7 | 68.4 | 39.7 | 84.7 |
| 30 + 0.25 | 66.2 | 44.6 | 63.9 | 139.3 |
| 60 + 0.25 | 78.5 | 35.9 | 82.0 | 169.3 |
| 90 + 0.25 | 86.0 | 29.8 | 102.3 | 199.3 |
| 120 + 0.5 | 93.6 | 21.3 | 142.0 | 253.7 |
| 180 + 0.5 | 97.7 | 17.0 | 191.0 | 313.7 |

## 6. Rolling-horizon CP-SAT study (1 CPU, per-window limit shown)

| rho | seed | heuristic on-time % | +CP-SAT on-time % | heuristic weighted on-time % | +CP-SAT weighted % | window status | median window gap % | verified |
|---|---|---|---|---|---|---|---|---|
| rho=0.8 | 1 | 89.29 | 88.57 | 91.27 | 91.56 | {'FEASIBLE': 5, 'OPTIMAL': 3} | 2.43 | True |
| rho=0.8 | 2 | 85.48 | 85.71 | 88.09 | 88.19 | {'FEASIBLE': 6, 'OPTIMAL': 3} | 6.74 | True |
| rho=0.95 | 1 | 83.1 | 82.62 | 82.89 | 82.89 | {'FEASIBLE': 5, 'OPTIMAL': 3} | 4.36 | True |
| rho=0.95 | 2 | 76.67 | 76.67 | 82.24 | 82.24 | {'UNKNOWN': 1, 'FEASIBLE': 4, 'OPTIMAL': 4} | 2.18 | True |
