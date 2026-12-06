# Business model

PRAVEX is sold inside the DMS as a per-rooftop add-on, priced mostly on outcomes the dealer can check: a promise kept and a bay-hour recovered, each against a named counterfactual (today's advisor rule, or the current plan for Protect).

## Why outcome pricing is credible here

Every billable unit comes from the Verified Promise Ledger:

1. Each recovery freezes a billing basis: the counterfactual, broken promises on both sides, promises protected, bay-hours recovered.
2. The kernel writes the basis's SHA-256 into the hash-chained audit log in the same transaction.
3. An entry exists only when a manager approved the plan and the kernel committed it.
4. `GET /api/v1/ledger` re-verifies the chain and every basis on each read. An entry that fails a check bills zero.

A scheduler without a commit authority and an audit chain cannot bill this way. PRAVEX has both already, so the pricing is hard to copy.

## Price books

| Item | India (INR) | North America (USD) | Value it rests on |
| --- | --- | --- | --- |
| Platform fee, per rooftop per month | ₹6,000 | $249 | Recovery, confidence, quotes, approvals, ledger |
| Per verified promise protected | ₹150 | $6 | 10% of the handling cost of a broken promise (₹1,500; $60) |
| Per verified bay-hour recovered | ₹160 | $20 | 20% of the contribution of a resold bay-hour (₹800; $100) |
| Per quoted promise kept | ₹15 | $0.75 | About 10% of the value it adds |
| Per Promise Network transfer | ₹400 | $25 | About 20% of the same-day labour contribution |
| Ceiling on all usage fees, per rooftop per month | ₹40,000 | $2,000 | The dealer can budget the worst month in advance |

Two further limits protect the dealer: outcome fees never exceed 20% of the verified value they bill for, and dealer groups get 10% off the platform fee from 10 rooftops and 20% from 50.

Sources for the North America book: NADA reports about 276 million repair orders a year across 16,972 franchised dealers, about 16,260 per rooftop, with an average customer-pay order of about $470. Published effective labour rates run about $130–165 an hour; $100 contribution per resold bay-hour is about 70% of a $145 rate. The $60 handling cost of a broken promise (loaner, goodwill, advisor time) is our assumption. The India unit values come from the team's ideation deck and are not validated.

## Two views of the same model

- **In the hub** (`GET /api/v1/value/business-model`, Impact tab): the core product only, recovery and protection, with the deck's conservative 0.5 bay-hours per stall. A rooftop gets about ₹8.1 lakh of value a year for ₹1.8 lakh of fees, a 4.4× return.
- **Full evaluation** (`benchmarks/business_eval.py`): adds Promise Quote and Promise Network, and uses outcomes measured on the real VW dealer days (1.3 promises protected and 6.6 bay-hours pulled into the day per stall). The rest of this page uses this view.

## A typical rooftop, four cases

From generous to harsh. "Conservative" resells half the recovered hours and bills 80% of them. "Promises only" counts no hours at all. "Loss" also halves the gains from quotes and the network.

**North America** (16,260 visits a year):

| Case | Dealer value | PRAVEX fees | Dealer net | Dealer return | PRAVEX margin |
| --- | --- | --- | --- | --- | --- |
| Deck values | $808k | $27.0k (ceiling) | $781k | 29.9× | 82% |
| Conservative | $539k | $27.0k (ceiling) | $512k | 20.0× | 82% |
| Promises only | $270k | $27.0k (ceiling) | $243k | 10.0× | 82% |
| Loss | $166k | $18.6k | $148k | 8.9× | 74% |

**India** (15,000 visits a year): dealer net ₹79.4 lakh, ₹59.5 lakh, ₹40.0 lakh and ₹26.1 lakh in the same four cases. PRAVEX fees are ₹5.5 lakh (ceiling) in the first three and ₹3.7 lakh in the loss case, at a 90–94% margin.

Where the value comes from, North America conservative case: resold bay-hours $269k, quoted promises kept $98k, same-day work at sister stores $109k, recovery promises $63k.

At 3,000 rooftops, PRAVEX revenue is about $81M a year ($56M in the loss case) in North America, or ₹166 crore (₹111 crore) at India prices.

## Which assumptions matter

**Tornado** (one assumption at a time, ±50%, conservative case). The inputs that move the dealer's net most:

| Region | Largest swings |
| --- | --- |
| North America | Stall rate ($346k–678k), bay-hours recovered per stall and resale share (each $378k–647k), value per promise ($432k–593k), network ($458k–567k) |
| India | Value per promise (₹41.0–78.1 lakh), stall rate (₹42.4–76.7 lakh), quote gain, bay-hours per stall |

**Monte Carlo** (10,000 draws, conservative case). Every assumption is drawn at once, log-uniform: stall rate and value per promise from a third to three times their base, resale share from a third to double, measured outcomes ±50%, and costs (to serve, to acquire) up to three times higher.

| | North America | India |
| --- | --- | --- |
| Dealer comes out ahead | 100% of draws | 100% |
| Dealer return above 3× | 100% | 100% |
| PRAVEX profitable | 100% | 100% |
| Dealer net, p5 / median / p95 | $193k / $451k / $1.17M | ₹20.3 / 55.5 / 145.9 lakh |
| PRAVEX gross profit, p5 / median / p95 | $13.4k / $18.6k / $21.9k | ₹4.25 / 4.86 / 5.14 lakh |

## Reading this honestly

- The dealer side holds up under every assumption we varied, but its size rests on two numbers nobody has measured at a live dealer yet: how many hours a stall really frees, and how many of them get resold. A pilot measures both first.
- PRAVEX revenue is nearly flat across cases because typical rooftops reach the ceiling. In practice this is a product of roughly $2,250 a month with outcome billing underneath. That is deliberate (easy to approve, easy to budget) and leaves value on the table. A higher ceiling for large rooftops is the obvious lever, and a decision for the platform's pricing team.
- A 20–30× return will sound implausible to a buyer. Lead with the loss case and the ledger.

## Go to market

PRAVEX ships as a DMS module, so there is no separate sales motion: shadow mode first (free for 30 days, read-only, the ledger shows what PRAVEX would have protected), then the platform fee with outcome billing once the dealer has seen its own numbers.

Reproduce: `python benchmarks/business_eval.py` writes `docs/business_results.json`.
