from __future__ import annotations
from copy import deepcopy
from hashlib import sha256
import json

from app.services.eta_stats import evaluate_offer_eta

SCENARIO_ID = "S-MATH-01"


def build_scenario() -> dict:
    technicians = [
        {"id":"T-01","name":"A. Sharma","skills":["general","service"],"certifications":["basic"],"available_from":480,"available_to":1080,"version":1},
        {"id":"T-02","name":"R. Das","skills":["brakes","general"],"certifications":["brake-certified"],"available_from":480,"available_to":1080,"version":1},
        {"id":"T-03","name":"M. Roy","skills":["tyres","general"],"certifications":["basic"],"available_from":480,"available_to":1080,"version":1},
        {"id":"T-04","name":"S. Iyer","skills":["electrical","diagnostics"],"certifications":["high-voltage-safe"],"available_from":480,"available_to":1080,"version":1},
        {"id":"T-05","name":"P. Nair","skills":["general","service","electrical"],"certifications":["basic"],"available_from":480,"available_to":1080,"version":1},
        {"id":"T-06","name":"K. Bora","skills":["diagnostics","brakes"],"certifications":["brake-certified"],"available_from":480,"available_to":1080,"version":1},
    ]
    bays = [
        {"id":"B-01","name":"Bay 1","capabilities":["standard","service","diagnostics"],"lift_capacity_kg":2500,"equipment":["diagnostic"],"online":True,"version":1},
        {"id":"B-02","name":"Bay 2","capabilities":["standard","brakes"],"lift_capacity_kg":3000,"equipment":["brake-bleeder"],"online":True,"version":1},
        {"id":"B-03","name":"Bay 3","capabilities":["standard","tyres"],"lift_capacity_kg":2500,"equipment":["tyre-machine"],"online":True,"version":1},
        {"id":"B-04","name":"Heavy Bay","capabilities":["standard","heavy","electrical"],"lift_capacity_kg":5000,"equipment":["diagnostic","high-voltage-isolation"],"online":True,"version":1},
    ]
    orders = [
        {
            "id":"RO-101","vehicle_token":"veh-a81","concern":"Periodic service","priority":"NORMAL",
            "promise_min":780,"status":"IN_PROGRESS","operation_id":"OP-101",
            "required_skills":["service"],"required_certifications":[],"required_equipment":["diagnostic"],
            "required_lift_capacity_kg":2000,"required_parts":[],"duration_min":60,
            "earliest_start_min":480,"start_min":480,"end_min":540,"technician_id":"T-01","bay_id":"B-01",
            "physical_state":"STABLE","gross_usd":120.0,"lateness_usd_per_min":1.50,"telemetry_fresh":True,"version":1,
        },
        {
            "id":"RO-102","vehicle_token":"veh-b22","concern":"Brake inspection","priority":"HIGH",
            "promise_min":840,"status":"IN_PROGRESS","operation_id":"OP-102",
            "required_skills":["brakes"],"required_certifications":["brake-certified"],"required_equipment":["brake-bleeder"],
            "required_lift_capacity_kg":2500,"required_parts":[],"duration_min":90,
            "earliest_start_min":540,"start_min":540,"end_min":630,"technician_id":"T-02","bay_id":"B-02",
            "physical_state":"STABLE","gross_usd":180.0,"lateness_usd_per_min":1.50,"telemetry_fresh":True,"version":1,
        },
        {
            "id":"RO-103","vehicle_token":"veh-c13","concern":"Tyre replacement","priority":"NORMAL",
            "promise_min":900,"status":"IN_PROGRESS","operation_id":"OP-103",
            "required_skills":["tyres"],"required_certifications":[],"required_equipment":["tyre-machine"],
            "required_lift_capacity_kg":2000,"required_parts":[],"duration_min":75,
            "earliest_start_min":540,"start_min":540,"end_min":615,"technician_id":"T-03","bay_id":"B-03",
            "physical_state":"STABLE","gross_usd":150.0,"lateness_usd_per_min":1.50,"telemetry_fresh":True,"version":1,
        },
        {
            "id":"RO-104","vehicle_token":"veh-d94","concern":"Solenoid replacement","priority":"CRITICAL",
            "promise_min":960,"status":"WAITING_PARTS","operation_id":"OP-104",
            "required_skills":["electrical"],"required_certifications":["high-voltage-safe"],"required_equipment":["high-voltage-isolation"],
            "required_lift_capacity_kg":4500,"required_parts":["PART-SOLENOID"],"duration_min":120,
            "earliest_start_min":795,"bay_occupied_since_min":795,"start_min":990,"end_min":1110,
            "technician_id":"T-04","bay_id":"B-04","physical_state":"IMMOBILISED",
            "gross_usd":240.0,"lateness_usd_per_min":1.50,"telemetry_fresh":True,"version":1,
        },
        {
            "id":"RO-105","vehicle_token":"veh-e55","concern":"Electrical diagnosis","priority":"NORMAL",
            "promise_min":1020,"status":"SCHEDULED","operation_id":"OP-105",
            "required_skills":["diagnostics"],"required_certifications":[],"required_equipment":["diagnostic"],
            "required_lift_capacity_kg":2000,"required_parts":[],"duration_min":60,
            "earliest_start_min":660,"start_min":660,"end_min":720,"technician_id":"T-06","bay_id":"B-01",
            "physical_state":"STABLE","gross_usd":150.0,"lateness_usd_per_min":1.50,"telemetry_fresh":True,"version":1,
        },
        {
            "id":"RO-106","vehicle_token":"veh-f66","concern":"HV diagnostics & calibration","priority":"NORMAL",
            "promise_min":780,"status":"SCHEDULED","operation_id":"OP-106",
            "required_skills":["diagnostics"],"required_certifications":["high-voltage-safe"],"required_equipment":["diagnostic"],
            "required_lift_capacity_kg":2000,"required_parts":[],"duration_min":90,
            "earliest_start_min":860,"start_min":860,"end_min":950,"technician_id":"T-04","bay_id":"B-01",
            "physical_state":"STABLE","gross_usd":180.0,"lateness_usd_per_min":1.50,"telemetry_fresh":True,"version":1,
        },
    ]
    raw_offers = [
        {
            "supplier_id":"SISTER-STORE","supplier_name":"Sister Store Transfer","part_id":"PART-SOLENOID",
            "fitment":"OEM-SOL-44","quantity":1,"stock_status":"IN_STOCK",
            "eta_samples":[990,990,990,995,985,990,1010,990,1020,990,990,1000,1020,990,990,1020,1020,990,1020,990,1020,1020,990],
            "freight":0.0,"quote_valid":True,"fresh":True,"geographically_feasible":True,"receiving_feasible":True,"version":1,
        },
        {
            "supplier_id":"REGIONAL-HOTSHOT","supplier_name":"Regional Hotshot","part_id":"PART-SOLENOID",
            "fitment":"OEM-SOL-44","quantity":1,"stock_status":"IN_STOCK",
            "eta_samples":[825,825,825,830,820,825,845,825,855,825,825,835,855,825,825,855,855,825,855,825,855,855,825],
            "freight":37.0,"quote_valid":True,"fresh":True,"geographically_feasible":True,"receiving_feasible":True,"version":1,
        },
        {
            "supplier_id":"LOW-COST-UNKNOWN","supplier_name":"Unverified Marketplace","part_id":"PART-SOLENOID",
            "fitment":"UNKNOWN","quantity":1,"stock_status":"IN_STOCK",
            "eta_samples":[780,800,900],
            "eta_p10":780,"eta_p50":800,"eta_p90":900,
            "freight":5.0,"quote_valid":True,"fresh":False,"geographically_feasible":True,"receiving_feasible":True,"version":1,
        },
    ]
    offers = [evaluate_offer_eta(offer, tick_minutes=5) for offer in raw_offers]
    state = {
        "scenario_id":SCENARIO_ID,"tenant_id":"tenant-demo","rooftop_id":"roof-demo","timezone":"Asia/Kolkata","state_version":42,
        "snapshot_hash":"",
        "operating_calendar":{"open_min":480,"close_min":1080,"tick_minutes":5,"working_days":[0,1,2,3,4,5],"overtime_approved":False,"overtime_close_min":1200,"overtime_usd_per_min":2.0,"version":1},
        "technicians":technicians,"bays":bays,"repair_orders":orders,"supplier_offers":offers,
        "parts":{"PART-SOLENOID":{"fitment":"OEM-SOL-44","fitment_verified":True,"quantity":1,"ready_at":990,"status":"DELAYED","telemetry_fresh":True,"version":1}},
        "disruptions":[{"event_id":"EVT-SOLENOID-DELAY","type":"PARTS_DELAY","target":"RO-104","original_eta_min":810,"revised_eta_min":990,"delay_min":180,"observed_at":"2026-11-24T08:00:00+05:30"}],
        "evidence_label":"SYNTHETIC DATA — DEMONSTRATION ONLY",
    }
    state["snapshot_hash"] = snapshot_hash(state)
    return state


def snapshot_hash(state: dict) -> str:
    payload = {k:v for k,v in state.items() if k != "snapshot_hash"}
    return sha256(json.dumps(payload,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def clone_scenario() -> dict:
    return deepcopy(build_scenario())
