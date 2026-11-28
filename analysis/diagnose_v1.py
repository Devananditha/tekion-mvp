"""Diagnose why the v1 generator + greedy scheduler cannot reach 90%.
Pure measurement on the *existing* code (no changes)."""
import json, sys, collections, statistics
sys.path.insert(0, ".")
from app.services.dataset import generate_rooftop, load_config
from app.services.benchmark import _schedule, _metrics

def build(n, techs, bays, per_day, seed=20261128):
    cfg = json.loads(json.dumps(load_config()))
    cfg["seed"]=seed
    cfg["rooftop"].update(repair_order_count=n, technician_count=techs, bay_count=bays, orders_per_day=per_day)
    return generate_rooftop(cfg)

def ceilings(ds):
    orders = ds["repair_orders"]; N=len(orders)
    techs = ds["technicians"]; bays=ds["bays"]
    blocked = [o for o in orders if o["status"] in ("WAITING_PART","AWAITING_APPROVAL") or o["physical_state"] in ("BLOCKED","MOVEMENT_REQUIRED")]
    bset = {o["id"] for o in blocked}
    imposs = [o for o in orders if o["promise_min"] < o["earliest_start_min"]+o["duration_min"]]
    zero = [o for o in orders if o["promise_min"] == o["earliest_start_min"]+o["duration_min"]]
    ok = [o for o in orders if o["id"] not in bset and o["promise_min"] >= o["earliest_start_min"]+o["duration_min"]]
    return dict(N=N, blocked_pct=round(100*len(blocked)/N,2), impossible_at_arrival_pct=round(100*len(imposs)/N,2),
        zero_slack_pct=round(100*len(zero)/N,2),
        hard_ceiling_all_orders_pct=round(100*len(ok)/N,2))

def eligibility(ds):
    from app.services.benchmark import _bay_capable
    techs=ds["technicians"]; bays=ds["bays"]; orders=ds["repair_orders"]
    mapped={"brakes","tyres","electrical","diagnostics","heavy"}
    demand_tech=collections.Counter(); demand_bay=collections.Counter()
    for o in orders:
        sk=frozenset(o["required_skills"]); ce=frozenset(o["required_certifications"])
        nt=sum(1 for t in techs if sk<=set(t["skills"]) and ce<=set(t["certifications"]))
        req=set(o["required_equipment"])|(set(o["required_skills"])&mapped)
        nb=sum(1 for b in bays if o["required_lift_capacity_kg"]<=b["lift_capacity_kg"] and _bay_capable(b,req))
        demand_tech[nt]+=o["duration_min"]; demand_bay[nb]+=o["duration_min"]
    tot=sum(demand_bay.values())
    return {"minutes_by_n_eligible_techs":{k:round(v/tot*100,1) for k,v in sorted(demand_tech.items())},
            "minutes_by_n_eligible_bays":{k:round(v/tot*100,1) for k,v in sorted(demand_bay.items())}}

def load(ds):
    orders=ds["repair_orders"]; days=max(o["day_index"] for o in orders)+1
    dem=sum(o["duration_min"] for o in orders)/days
    sup_b=len(ds["bays"])*660; sup_t=sum(min(t["available_to"],1140)-t["available_from"] for t in ds["technicians"])
    return dict(days=days, orders_per_day=round(len(orders)/days,1), demand_min_per_day=round(dem), bay_supply=sup_b, tech_supply=sup_t,
        bay_load_pct=round(100*dem/sup_b,1), tech_load_pct=round(100*dem/sup_t,1))

if __name__=="__main__":
    for (n,t,b,pd) in [(5000,112,59,140),(5000,20,12,140),(5000,20,12,72),(5000,20,12,50),(5000,20,12,33)]:
        ds=build(n,t,b,pd)
        st={"repair_orders":ds["repair_orders"],"technicians":ds["technicians"],"bays":ds["bays"]}
        fifo=_metrics(st,_schedule(st,"FIFO")); edd=_metrics(st,_schedule(st,"EDD"))
        print(f"\n=== N={n} techs={t} bays={b} per_day={pd}")
        print(" load", load(ds)); print(" ceil", ceilings(ds))
        print(" FIFO on_time", fifo["on_time_pct"], "assigned", fifo["feasibility_pct"], "util", fifo["bay_utilization_pct"], "| EDD", edd["on_time_pct"], edd["feasibility_pct"])
        if (t,b,pd)==(20,12,140): print(" elig", eligibility(ds))
