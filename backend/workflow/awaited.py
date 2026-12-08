"""
The parts a store is waiting for, for the manager's dashboard.

  * coming     ordered or sent, with when it arrives (or "delivery time to confirm")
  * deciding   a fix is found and waits for a person (manager, customer, another store)
  * no_source  nobody has it: the follow-up task, its deadline, and how many days it has waited
  * here       the part came, the car is at home: waiting for her to pick a time, booked, or put on the shelf
               (with the supplier's return window: source/rebook.py)
  * asked      parts another store still can't find, so this store can check its own shelf and suppliers

Each row says where the car is meanwhile: in a bay, or the waiting area (replan/spots.py).
"""
import json
from datetime import datetime
from typing import Any, Dict, List

from sqlalchemy.orm import Session

import clock
from models import AppState, ApprovalRequest, Plan, RepairOrder, Stall, Store


def awaited(store_id: int, db: Session) -> Dict[str, Any]:
    from replan import spots
    from replan.service import latest_schedule
    from source import no_source
    from workflow.people import manager_of, store_label
    from workflow.views import part_name, vehicle_label

    now = clock.now()
    latest = latest_schedule(store_id, db)
    where = spots.live(store_id, latest.schedule, db) if latest else {}

    def car(ro: RepairOrder) -> Dict[str, Any]:
        s = where.get(str(ro.id))
        return {"ro_id": ro.id, "customer": ro.customer_name, "vehicle": vehicle_label(ro, db),
                "where": s["where"] if s else None, "bay": s["bay"] if s else "", "car_state": s["state"] if s else None}

    rows: List[Dict[str, Any]] = []
    ros = {r.id: r for r in db.query(RepairOrder).filter(RepairOrder.store_id == store_id).all()}
    seen = set()
    for plan in db.query(Plan).filter(Plan.status == "approved", Plan.ro_id.in_(list(ros) or [0])).all():
        for o in (plan.chosen_option or {}).get("options") or []:
            if o.get("arrived_at"):
                continue
            ro = ros[plan.ro_id]
            held = bool((plan.chosen_option or {}).get("held"))
            rows.append({**car(ro), "part": (o.get("part_name") or part_name(o.get("part_no"), db)).split(" (")[0],
                         "part_no": o.get("part_no"), "source": o.get("source"),
                         "arrives_at": o.get("arrives_at"),
                         "state": "deciding" if held else "coming",
                         "note": "Held until the customer says yes" if held
                         else "" if o.get("arrives_at") else "Delivery time to confirm"})
            seen.add((ro.id, o.get("part_no")))
    for stall in db.query(Stall).filter(Stall.status == "open", Stall.ro_id.in_(list(ros) or [0])).all():
        ro = ros[stall.ro_id]
        if no_source.state(ro.id, db):
            continue  # listed below with its follow-up
        pending = db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == ro.id, ApprovalRequest.status == "pending").first()
        for p in stall.missing or []:
            if (ro.id, p) in seen:
                continue
            rows.append({**car(ro), "part": part_name(p, db).split(" (")[0], "part_no": p, "source": None, "arrives_at": None,
                         "state": "deciding",
                         "note": "Waiting for a decision on the fix" if pending else "Finding a source"})
    for row in db.query(AppState).filter(AppState.key.like("no_source:%")).all():
        st = json.loads(row.value)
        ro = ros.get(int(row.key.split(":", 1)[1]))
        if ro is None:
            continue
        days = (now.date() - datetime.fromisoformat(st["at"]).date()).days
        for cat in st.get("parts") or ["part"]:
            rows.append({**car(ro), "part": cat, "part_no": None, "source": None, "arrives_at": None,
                         "state": "no_source", "note": st.get("task", ""), "due_at": st.get("due_at"),
                         "choice": st.get("choice"), "choice_label": no_source.LABELS.get(st.get("choice"), ""),
                         "days": days})
    from source import rebook

    for h in rebook.for_store(store_id, db):
        ro = ros.get(h["ro_id"])
        if ro is None:
            continue
        booked = h.get("booked") or {}
        if h["status"] == "booked":
            note = f"Booked back in: {booked.get('label', '')} ({booked.get('bay', '')})"
        elif h["status"] == "shelved":
            note = "On the shelf: set aside again if she books and it's still there"
        else:
            since = "since today" if h["days"] == 0 else f"{h['days']} day{'s' if h['days'] != 1 else ''}"
            note = (f"Here {since}, waiting for {ro.customer_name} to pick a time"
                    + ("; call task open" if h["call_task"] else ""))
        for cat in h["parts"] or ["part"]:
            rows.append({**car(ro), "where": "home" if h["status"] != "booked" else "booked", "part": cat, "part_no": None,
                         "source": None, "arrives_at": None, "state": "here", "note": note, "here": h})
    order = {"no_source": 0, "here": 1, "deciding": 2, "coming": 3}
    rows.sort(key=lambda r: (order[r["state"]], r.get("arrives_at") or "", r["ro_id"]))

    asked = []
    for row in db.query(AppState).filter(AppState.key.like("no_source:%")).all():
        st = json.loads(row.value)
        ro = db.query(RepairOrder).filter(RepairOrder.id == int(row.key.split(":", 1)[1])).first()
        if ro is None or ro.store_id == store_id:
            continue
        mgr = manager_of(ro.store_id, db)
        asked.append({"store": store_label(db.query(Store).filter(Store.id == ro.store_id).first()),
                      "manager": mgr.name if mgr else "", "ro_id": ro.id, "vehicle": vehicle_label(ro, db),
                      "parts": st.get("parts") or [], "part_names": [part_name(p, db) for p in st.get("part_nos") or []],
                      "since": st.get("at")})
    return {"parts": rows, "asked": asked, "moves": spots.for_store(store_id, db)}

