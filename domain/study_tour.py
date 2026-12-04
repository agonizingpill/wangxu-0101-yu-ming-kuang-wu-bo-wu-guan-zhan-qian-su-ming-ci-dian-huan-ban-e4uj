"""Study-tour itinerary planning for school groups.

A teacher reports the mineral common names the group wants, the starting
point and the maximum number of cabinets the tour may use. Names are read
through the signed glossary with their origin context (region / hall);
ambiguous spellings are never guessed and stay pending confirmation.

Only specimens whose latest catalogue state is ``display`` in an open hall
become route stops. The cabinet is the quota unit: every reported cabinet
consumes one slot, and retries with the same arrival reference replay the
same ledger result without deducting twice.

Every plan is frozen as a numbered route issue (the slip the group held).
Late cabinet records are accepted against the route issue they name, then
the remaining journey is planned with the quota still available.
"""
from collections import defaultdict
import json
import unicodedata
from hashlib import sha256
from types import SimpleNamespace

from runtime.dispatch import canonical
from runtime.errors import BusinessError

from domain import cabinet_catalog as catalog, glossary, label_resolution, museum_types as types, visitor_search

QUOTA_MIN = 1
QUOTA_MAX = 60
WANTS_MAX = 40

TOUR_ID_KEYS = ("tour_id", "tour_ref", "group_id", "itinerary_id", "tour_code", "id")
ARRIVAL_REF_KEYS = ("arrival_ref", "arrival_id", "arrival_code", "checkin_ref", "check_in_ref",
                    "checkin_id", "record_ref", "record_id", "visit_ref", "visit_id")
CABINET_KEYS = ("cabinet", "cabinet_code", "cabinet_ref", "cabinet_id", "case_code")
ROUTE_REF_KEYS = ("route_ref", "route_id", "route_code", "slip_ref", "slip", "route_slip",
                  "route_issue", "issued_route", "issued_slip", "route")
MINERAL_CHOICE_KEYS = ("mineral", "mineral_code", "owner", "chosen_mineral", "confirmed_mineral")
REGION_KEYS = ("region", "region_scope", "origin_region", "area", "provenance_region")
HALL_KEYS = ("hall", "hall_scope", "hall_code", "room", "hall_id")
WANTS_KEYS = ("wants", "minerals", "wanted", "wanted_minerals", "names", "mineral_names",
              "requests", "wish_list", "wishes", "items", "want_list")
QUOTA_KEYS = ("max_cabinets", "cabinet_limit", "cabinet_quota", "max_stops", "max_cabinet",
              "max_visits", "quota", "limit_cabinets", "cabinet_budget")
START_KEYS = ("start", "start_point", "start_ref", "start_hall", "start_cabinet",
              "meeting_point", "meeting_hall", "起点")


def digest(body) -> str:
    return sha256(canonical(body).encode("utf-8")).hexdigest()


def json_list(value, default=None):
    if value is None:
        return list(default or [])
    if isinstance(value, (list, dict)):
        return value
    return json.loads(value)


def pick(body: dict, keys, default=None):
    for key in keys:
        if key in body and body[key] is not None:
            return body[key]
    return default


def tour_id_of(body: dict) -> str:
    raw = pick(body, TOUR_ID_KEYS)
    if raw is None:
        raise BusinessError("A study tour needs its tour number", 422, code="fields")
    return types.identifier(raw, "tour_id")


def optional_text(value, field: str, hi: int = 120):
    if value is None:
        return None
    if not isinstance(value, str):
        raise BusinessError(f"{field} must be text", 422)
    result = value.strip()
    if not result or any(unicodedata.category(char) == "Cc" for char in result) or len(result) > hi:
        raise BusinessError(f"{field} needs 1–{hi} printable characters", 422)
    return result


def read_start(body: dict) -> dict:
    raw = pick(body, START_KEYS)
    if raw is None:
        raise BusinessError("The teacher must set the tour starting point", 422, code="fields")
    if isinstance(raw, str):
        return {"raw": raw}
    if isinstance(raw, dict):
        ref = raw.get("ref") or raw.get("code") or raw.get("start") or raw.get("hall") or raw.get("cabinet")
        if not isinstance(ref, str):
            raise BusinessError("start must name a registered hall or cabinet", 422)
        return {"raw": ref, "kind_hint": raw.get("kind")}
    raise BusinessError("start must be a hall or cabinet code", 422)


def conn_hall(conn, code):
    return conn.execute("SELECT * FROM gallery_halls WHERE code=?", (code,)).fetchone()


def conn_cabinet(conn, code):
    return conn.execute(
        "SELECT c.*,h.title AS hall_title,h.is_open FROM display_cabinets c "
        "JOIN gallery_halls h ON c.hall=h.code WHERE c.code=?",
        (code,),
    ).fetchone()


def resolve_start(conn, parsed: dict) -> dict:
    code = types.identifier(parsed["raw"], "start")
    hall_row = conn_hall(conn, code)
    if hall_row is not None:
        return {
            "kind": "hall", "ref": code, "hall": code, "title": hall_row["title"],
            "is_open": bool(hall_row["is_open"]),
        }
    cabinet = conn_cabinet(conn, code)
    if cabinet is not None:
        return {
            "kind": "cabinet", "ref": code, "hall": cabinet["hall"], "title": cabinet["hall_title"],
            "cabinet_title": cabinet["caption"], "is_open": bool(cabinet["is_open"]),
        }
    raise BusinessError("Starting point is not a registered hall or cabinet", 404)


def read_quota(body: dict) -> int:
    raw = pick(body, QUOTA_KEYS)
    if raw is None:
        raise BusinessError("The teacher must set the maximum number of cabinets", 422, code="fields")
    return types.integer(raw, "max_cabinets", QUOTA_MIN, QUOTA_MAX)


def read_want(raw, position: int) -> dict:
    if isinstance(raw, str):
        phrase = raw
        data = {}
    elif isinstance(raw, dict):
        data = raw
        phrase = pick(data, ("name", "query", "phrase", "alias", "term", "text", "mineral_name"))
    else:
        raise BusinessError(f"wants[{position}] must be a name or an object", 422)
    if phrase is None and isinstance(data, dict) and pick(data, MINERAL_CHOICE_KEYS) is not None:
        explicit = types.identifier(pick(data, MINERAL_CHOICE_KEYS), f"wants[{position}].mineral")
        phrase = explicit
        explicit_mode = True
    else:
        explicit = None
        explicit_mode = False
    phrase = types.name(phrase if phrase is not None else "", f"wants[{position}].name", hi=160)
    if not types.normalized(phrase):
        raise BusinessError(f"wants[{position}] must contain a mineral name", 422)
    region = types.enum_value(pick(data, REGION_KEYS, "GLOBAL"), f"wants[{position}].region", types.ALLOWED_REGION)
    hall = pick(data, HALL_KEYS, "ALL")
    hall = types.identifier(hall, f"wants[{position}].hall") if hall != "ALL" else "ALL"
    want_ref = pick(data, ("want_id", "want_ref", "ref", "id"))
    if want_ref is not None:
        want_ref = types.identifier(want_ref, f"wants[{position}].want_id")
    source = optional_text(pick(data, ("source", "origin", "provenance")), f"wants[{position}].source", hi=120)
    return {
        "position": position,
        "want_ref": want_ref,
        "phrase": phrase,
        "phrase_key": types.normalized(phrase),
        "region": region,
        "hall": hall,
        "source": source,
        "explicit_mineral": explicit if explicit_mode else None,
    }


def read_wants(body: dict) -> list[dict]:
    raw_wants = pick(body, WANTS_KEYS)
    if not isinstance(raw_wants, list) or not raw_wants:
        raise BusinessError("Report at least one mineral name the group wants to see", 422, code="fields")
    if len(raw_wants) > WANTS_MAX:
        raise BusinessError(f"A tour may report at most {WANTS_MAX} names", 422)
    return [read_want(raw, index) for index, raw in enumerate(raw_wants, 1)]


def plan_fingerprint(tour_id: str, start: dict, quota: int, wants: list[dict]) -> str:
    payload = {
        "tour_id": tour_id,
        "start": {"kind": start["kind"], "ref": start["ref"]},
        "max_cabinets": quota,
        "wants": [
            {"phrase": w["phrase"], "region": w["region"], "hall": w["hall"], "want_ref": w["want_ref"]}
            for w in wants
        ],
    }
    return digest(payload)


def read_plan_request(body: dict) -> dict:
    if not isinstance(body, dict):
        raise BusinessError("Command body must be an object", 400)
    tour_id = tour_id_of(body)
    parsed_start = read_start(body)
    quota = read_quota(body)
    wants = read_wants(body)
    return {"tour_id": tour_id, "parsed_start": parsed_start, "max_cabinets": quota, "wants": wants}


# ---------------------------------------------------------------------------
# Name resolution against the signed glossary
# ---------------------------------------------------------------------------


def with_candidates(resolution: dict) -> dict:
    """Attach the distinct mineral-bearing spellings a resolution can choose."""
    candidates = []
    seen = set()
    for span in resolution.get("spans", []):
        for entry in span.get("entries", []):
            if not entry.get("mineral"):
                continue
            key = (entry["mineral"], entry.get("label"), entry.get("region"), entry.get("hall"), entry.get("route"))
            if key in seen:
                continue
            seen.add(key)
            candidates.append(entry)
    resolution["candidates"] = candidates
    return resolution


def resolve_want(conn, edition_row, want: dict) -> dict:
    if want["explicit_mineral"]:
        code = want["explicit_mineral"]
        species = conn.execute("SELECT * FROM mineral_species WHERE code=?", (code,)).fetchone()
        if species is None:
            raise BusinessError(f"Explicit wanted mineral {code} is not registered", 404)
        return {
            "state": "resolved", "owners": [code], "missing_context": [],
            "candidates": [{"label": species["label"], "mineral": code, "region": "GLOBAL",
                            "hall": "ALL", "route": "standard"}],
            "retired_names": [], "spans": [],
        }
    if want["hall"] != "ALL" and conn_hall(conn, want["hall"]) is None:
        raise BusinessError(f"Want origin hall {want['hall']} is not registered", 404)
    request = SimpleNamespace(
        phrase=want["phrase"], context=types.AliasScope(want["region"], want["hall"])
    )
    return with_candidates(label_resolution.rewrite(conn, edition_row, request))


def effective_owners(want_row) -> list[str]:
    if want_row["status"] == "confirmed" and want_row["confirmed_mineral"]:
        return [want_row["confirmed_mineral"]]
    if want_row["resolution_state"] == "resolved":
        return json_list(want_row["owners"])
    return []


# ---------------------------------------------------------------------------
# Live cabinet projection and optimization
# ---------------------------------------------------------------------------


def specimen_view(row) -> dict:
    return {
        "accession": row["accession"],
        "mineral": row["mineral"],
        "source_label": row["source_label"],
        "loan_condition": row["loan_condition"],
        "acquisition_year": row["acquisition_year"],
        "snapshot_sequence": row["sequence"],
    }


def placement_index(conn, owners: list[str]):
    """Current latest placement rows plus the cabinets that are visitable now."""
    species_rows: dict[str, list[dict]] = defaultdict(list)
    cabinets: dict[str, dict] = {}
    if owners:
        scope = types.AliasScope()
        for row in catalog.placements(conn, sorted(set(owners)), scope):
            item = dict(row)
            species_rows[item["mineral"]].append(item)
            if item["status"] == "display" and item["is_open"]:
                cabinet = item["cabinet"]
                slot = cabinets.setdefault(cabinet, {
                    "cabinet": cabinet, "hall": item["hall"], "hall_title": item["hall_title"],
                    "caption": None, "rows": [],
                })
                slot["rows"].append(item)
        for cabinet, slot in cabinets.items():
            info = catalog.require_cabinet(conn, cabinet)
            slot["caption"] = info["caption"]
            slot["hall_open"] = bool(info["is_open"])
            best: dict[str, dict] = {}
            for row in sorted(slot["rows"], key=visitor_search.position_key):
                best.setdefault(row["mineral"], row)
            slot["specimens"] = [specimen_view(best[mineral]) for mineral in sorted(best)]
            slot["covered_species"] = sorted(best)
    return list(cabinets.values()), dict(species_rows)


def order_subset(cabinet_by_code: dict, codes, anchor_hall: str):
    """Group selected cabinets by hall so the group changes halls as rarely as possible."""
    groups: dict[str, list[str]] = defaultdict(list)
    for code in codes:
        groups[cabinet_by_code[code]["hall"]].append(code)
    hall_order = sorted(groups, key=lambda hall: (0 if hall == anchor_hall else 1, hall))
    ordered: list[str] = []
    switches = 0
    previous = anchor_hall
    for hall in hall_order:
        for code in sorted(groups[hall]):
            if hall != previous:
                switches += 1
            ordered.append(code)
            previous = hall
    return ordered, switches


def greedy_route(candidates: list[dict], target_species: set[str], budget: int,
                 anchor_hall: str, seen_species: set[str]):
    """Deterministic coverage greedy used only when the exact subset search is too large."""
    by_code = {candidate["cabinet"]: candidate for candidate in candidates}
    remaining_targets = set(target_species) - set(seen_species)
    chosen = []
    used = 0
    while used < budget and remaining_targets:
        best = None
        for candidate in candidates:
            if candidate["cabinet"] in chosen:
                continue
            gain = len(set(candidate["covered_species"]) & remaining_targets)
            if gain == 0:
                continue
            order, switches = order_subset(by_code, chosen + [candidate["cabinet"]], anchor_hall)
            key = (-gain, switches, order)
            if best is None or key < best[0]:
                best = (key, candidate["cabinet"])
        if best is None:
            break
        chosen.append(best[1])
        used += 1
        remaining_targets -= set(by_code[best[1]]["covered_species"])
    ordered, switches = order_subset(by_code, chosen, anchor_hall)
    return ordered, switches, 0


def optimize_route(candidates: list[dict], target_species: set[str], budget: int,
                   anchor_hall: str, seen_species: set[str]):
    """Exact small-search optimizer.

    Lexicographic objective: maximise the number of *new* mineral species
    covered, then minimise hall switches, then a stable cabinet-code order.
    The cabinet count never exceeds ``budget``.
    """
    if len(candidates) > 20:
        return greedy_route(candidates, target_species, budget, anchor_hall, seen_species)
    by_code = {candidate["cabinet"]: candidate for candidate in candidates}
    species_list = sorted(target_species)
    bit = {mineral: 1 << index for index, mineral in enumerate(species_list)}
    seen_bits = sum(bit[m] for m in seen_species if m in bit)
    items = []
    for candidate in candidates:
        mask = 0
        for mineral in candidate["covered_species"]:
            if mineral in bit:
                mask |= bit[mineral]
        items.append((candidate["cabinet"], mask))

    best_key = None
    best_order: tuple[str, ...] = ()
    best_mask = 0
    total = len(items)

    def evaluate(chosen, mask):
        nonlocal best_key, best_order, best_mask
        ordered, switches = order_subset(by_code, chosen, anchor_hall)
        new_coverage = (mask & ~seen_bits).bit_count()
        key = (-new_coverage, switches, ordered)
        if best_key is None or key < best_key:
            best_key = key
            best_order = tuple(ordered)
            best_mask = mask

    def search(index, chosen, used, mask):
        evaluate(chosen, mask)
        if index == total or used >= budget:
            return
        code, cabinet_mask = items[index]
        search(index + 1, chosen + [code], used + 1, mask | cabinet_mask)
        search(index + 1, chosen, used, mask)

    search(0, [], 0, 0)
    return list(best_order), best_key[1], best_mask


def arrival_species(conn, arrivals: list):
    """Species already seen at reported cabinets, read from the slip they held."""
    seen = set()
    recognized = {}
    for arrival in arrivals:
        route = conn.execute(
            "SELECT plan_json FROM tour_routes WHERE route_ref=?", (arrival["route_ref"],)
        ).fetchone()
        if route is None:
            continue
        plan = json.loads(route["plan_json"])
        for stop in plan.get("stops", []):
            if stop["cabinet"] == arrival["cabinet"]:
                recognized[arrival["arrival_ref"]] = stop
                seen.update(stop.get("covered_species", []))
                break
    return seen, recognized


def latest_anchor_hall(conn, arrivals) -> str | None:
    for arrival in reversed(arrivals):
        row = conn.execute(
            "SELECT h.code AS hall FROM display_cabinets c JOIN gallery_halls h ON c.hall=h.code "
            "WHERE c.code=?", (arrival["cabinet"],),
        ).fetchone()
        if row:
            return row["hall"]
    return None


def fetch_wants(conn, tour_id: str) -> list:
    return conn.execute(
        "SELECT * FROM tour_wants WHERE tour_id=? ORDER BY position", (tour_id,)
    ).fetchall()


def fetch_arrivals(conn, tour_id: str) -> list:
    return conn.execute(
        "SELECT * FROM tour_arrivals WHERE tour_id=? ORDER BY rowid", (tour_id,)
    ).fetchall()


def require_tour(conn, tour_id: str):
    row = conn.execute("SELECT * FROM study_tours WHERE tour_id=?", (tour_id,)).fetchone()
    if row is None:
        raise BusinessError("Study tour not registered", 404)
    return row


def find_route_containing(conn, tour_id: str, cabinet: str):
    """Latest issued route of a tour whose frozen stops include the cabinet."""
    rows = conn.execute(
        "SELECT * FROM tour_routes WHERE tour_id=? ORDER BY version DESC", (tour_id,)
    ).fetchall()
    for row in rows:
        plan = json.loads(row["plan_json"])
        if any(stop["cabinet"] == cabinet for stop in plan.get("stops", [])):
            return row
    return None


# ---------------------------------------------------------------------------
# Route issue construction and persistence
# ---------------------------------------------------------------------------


def build_route(conn, tour, wants, arrivals, *, basis: str, note: str | None, actor: str) -> dict:
    edition_row = glossary.edition(conn)
    sequence = catalog.snapshot(conn)
    reported_cabinets = {a["cabinet"] for a in arrivals}
    seen_species, _ = arrival_species(conn, arrivals)

    owner_order = []
    for want in wants:
        for owner in effective_owners(want):
            if owner not in owner_order:
                owner_order.append(owner)

    candidates, species_rows = placement_index(conn, owner_order)
    candidates = [candidate for candidate in candidates if candidate["cabinet"] not in reported_cabinets]

    anchor_hall = latest_anchor_hall(conn, arrivals) or tour["start_hall"]
    used_quota = len(reported_cabinets)
    budget = max(0, tour["max_cabinets"] - used_quota)
    ordered_codes, switches, selected_mask = optimize_route(
        candidates, set(owner_order), budget, anchor_hall, seen_species
    )
    by_code = {candidate["cabinet"]: candidate for candidate in candidates}

    stops = []
    route_species = set()
    previous_hall = anchor_hall
    for position, code in enumerate(ordered_codes, 1):
        candidate = by_code[code]
        covered = candidate["covered_species"]
        route_species.update(covered)
        want_positions = sorted({
            want["position"] for want in wants
            if any(owner in covered for owner in effective_owners(want))
        })
        primary = candidate["specimens"][0] if candidate["specimens"] else None
        stop_switches = int(candidate["hall"] != previous_hall)
        stops.append({
            "position": position,
            "cabinet": code,
            "caption": candidate["caption"],
            "hall": candidate["hall"],
            "hall_title": candidate["hall_title"],
            "hall_open": True,
            "switches_from_previous": stop_switches,
            "specimens": candidate["specimens"],
            "accession": primary["accession"] if primary else None,
            "mineral": primary["mineral"] if primary else None,
            "covered_species": covered,
            "want_positions": want_positions,
        })
        previous_hall = candidate["hall"]

    version_row = conn.execute(
        "SELECT coalesce(max(version),0)+1 AS next FROM tour_routes WHERE tour_id=?",
        (tour["tour_id"],),
    ).fetchone()
    version = version_row["next"]
    route_ref = f"ROUTE-{tour['tour_id']}-V{version}"
    hall_sequence = [stop["hall"] for stop in stops]
    route = {
        "route_ref": route_ref,
        "version": version,
        "basis": basis,
        "note": note,
        "edition": edition_row["id"],
        "catalog_sequence": sequence,
        "anchor": {"kind": "hall", "ref": anchor_hall,
                   "source": "last_visit" if arrivals else "tour_start"},
        "budget": budget,
        "quota_used_before_issue": used_quota,
        "stops": stops,
        "stop_count": len(stops),
        "species_covered": sorted(route_species),
        "species_count": len(route_species),
        "hall_switches": switches,
        "hall_sequence": hall_sequence,
        "issued_by": actor,
    }
    conn.execute(
        "INSERT INTO tour_routes(route_ref,tour_id,version,basis,edition,catalog_sequence,anchor_hall,"
        "budget,stop_count,species_count,hall_switches,note,plan_json,issued_by) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (route_ref, tour["tour_id"], version, basis, edition_row["id"], sequence, anchor_hall,
         budget, len(stops), len(route_species), switches, note, canonical(route), actor),
    )
    for stop in stops:
        conn.execute(
            "INSERT INTO tour_route_stops(route_ref,position,cabinet,hall,accession,mineral,"
            "covered_species,want_positions) VALUES (?,?,?,?,?,?,?,?)",
            (route_ref, stop["position"], stop["cabinet"], stop["hall"], stop["accession"],
             stop["mineral"], canonical(stop["covered_species"]), canonical(stop["want_positions"])),
        )
    conn.execute("UPDATE study_tours SET current_route_ref=? WHERE tour_id=?",
                 (route_ref, tour["tour_id"]))
    route["issued_at"] = conn.execute(
        "SELECT issued_at FROM tour_routes WHERE route_ref=?", (route_ref,)
    ).fetchone()["issued_at"]
    return route


# ---------------------------------------------------------------------------
# Read model: current route plus reasons for every missed wish
# ---------------------------------------------------------------------------


def want_view(row) -> dict:
    return {
        "position": row["position"],
        "want_ref": row["want_ref"],
        "phrase": row["phrase"],
        "region": row["region"],
        "hall": row["hall_scope"],
        "state": row["resolution_state"],
        "owners": json_list(row["owners"]),
        "missing_context": json_list(row["missing_context"]),
        "candidates": json_list(row["candidates"]),
        "status": row["status"],
        "confirmed_mineral": row["confirmed_mineral"],
        "confirm_note": row["confirm_note"],
    }


def live_stop_annotation(conn, stop: dict) -> dict:
    accession = stop.get("accession")
    if not accession:
        return {"still_valid": False}
    try:
        current = catalog.current(conn, accession)
    except BusinessError:
        return {"still_valid": False, "status": "missing"}
    still = (
        current["status"] == "display"
        and bool(current["is_open"])
        and current["cabinet"] == stop["cabinet"]
        and current["sequence"] == stop["specimens"][0]["snapshot_sequence"]
        if stop.get("specimens") else current["status"] == "display"
    )
    return {
        "still_valid": bool(still),
        "current_status": current["status"],
        "current_cabinet": current["cabinet"],
        "hall_open": bool(current["is_open"]),
        "current_sequence": current["sequence"],
    }


def missed_reasons(conn, wants, route: dict, arrivals, species_rows: dict, seen_species: set) -> list[dict]:
    missed = []
    for want in wants:
        owners = effective_owners(want)
        if owners and any(owner in seen_species for owner in owners):
            continue
        entry = {
            "want_position": want["position"],
            "want_ref": want["want_ref"],
            "phrase": want["phrase"],
            "region": want["region"],
            "hall": want["hall_scope"],
            "state": want["resolution_state"],
            "owners": owners,
        }
        if want["resolution_state"] == "ambiguous" and want["status"] != "confirmed":
            entry.update({
                "reason": "ambiguous",
                "detail": "The local name points to more than one mineral under the given origin; "
                          "confirm the mineral or supply region/hall before routing it.",
                "missing_context": json_list(want["missing_context"]),
                "candidates": json_list(want["candidates"]),
            })
            missed.append(entry)
            continue
        if want["resolution_state"] == "unlisted" and want["status"] != "confirmed":
            entry.update({
                "reason": "unlisted",
                "detail": "The name is not recognised by the current signed glossary, even as a retired term.",
            })
            missed.append(entry)
            continue
        rows = [row for owner in owners for row in species_rows.get(owner, [])]
        visible = sorted(
            (row for row in rows if row["status"] == "display" and row["is_open"]),
            key=lambda row: (row["hall"], row["cabinet"], row["accession"]),
        )
        if visible:
            entry.update({
                "reason": "quota_exhausted",
                "detail": "A display cabinet with this mineral exists in an open hall, but the cabinet "
                          "quota was spent on higher-coverage stops; this wish was sacrificed.",
                "available_cabinets": [
                    {"cabinet": row["cabinet"], "hall": row["hall"], "hall_title": row["hall_title"],
                     "accession": row["accession"]}
                    for row in visible
                ],
                "budget": route["budget"] + route["quota_used_before_issue"],
            })
            missed.append(entry)
            continue
        closed = sorted({row["hall"] for row in rows if row["status"] == "display" and not row["is_open"]})
        if closed:
            closures = [dict(r) for r in conn.execute(
                "SELECT ref,hall,note FROM temporary_closures WHERE hall IN (%s) AND lifted_by IS NULL"
                % ",".join("?" for _ in closed), closed,
            ).fetchall()] if closed else []
            entry.update({
                "reason": "hall_closed",
                "detail": "The specimen is still on display, but its hall is closed to visitors.",
                "closed_halls": closed,
                "closures": closures,
            })
            missed.append(entry)
            continue
        held = [row for row in rows if row["status"] == "held"]
        if held:
            entry.update({
                "reason": "specimen_in_transit",
                "detail": "The specimen is in a cabinet handover box or on a witnessed move, so it is not "
                          "on a visitor-facing cabinet.",
                "cabinets": sorted({row["cabinet"] for row in held if row["cabinet"]}),
            })
            missed.append(entry)
            continue
        stored = [row for row in rows if row["status"] == "stored"]
        if stored:
            entry.update({
                "reason": "specimen_stored",
                "detail": "The specimen is in storage and has no on-display cabinet projection.",
            })
            missed.append(entry)
            continue
        entry.update({"reason": "not_on_display", "detail": "No current on-display projection exists for this mineral."})
        missed.append(entry)
    return missed


def tour_view(conn, tour_id: str, route_ref: str | None = None) -> dict:
    tour = require_tour(conn, tour_id)
    wants = fetch_wants(conn, tour_id)
    arrivals = fetch_arrivals(conn, tour_id)
    seen_species, recognized = arrival_species(conn, arrivals)

    if route_ref is None:
        route_row = conn.execute(
            "SELECT * FROM tour_routes WHERE route_ref=?", (tour["current_route_ref"],)
        ).fetchone()
    else:
        route_row = conn.execute(
            "SELECT * FROM tour_routes WHERE route_ref=? AND tour_id=?", (route_ref, tour_id)
        ).fetchone()
        if route_row is None:
            raise BusinessError("Route issue not found for this tour", 404)
    if route_row is None:
        raise BusinessError("The tour has no issued route yet", 409)
    route = json.loads(route_row["plan_json"])
    route["issued_at"] = route_row["issued_at"]
    route["live_stops"] = [live_stop_annotation(conn, stop) for stop in route["stops"]]

    for stop, live in zip(route["stops"], route["live_stops"]):
        stop["live"] = live

    owner_order = []
    for want in wants:
        for owner in effective_owners(want):
            if owner not in owner_order:
                owner_order.append(owner)
    _, species_rows = placement_index(conn, owner_order)

    tour_covered = set(seen_species) | set(route["species_covered"])
    missed = missed_reasons(conn, wants, route, arrivals, species_rows, tour_covered)
    sacrificed = [item for item in missed if item["reason"] == "quota_exhausted"]

    visited = []
    for arrival in arrivals:
        stop = recognized.get(arrival["arrival_ref"])
        visited.append({
            "arrival_ref": arrival["arrival_ref"],
            "route_ref": arrival["route_ref"],
            "cabinet": arrival["cabinet"],
            "hall": arrival["hall"],
            "accession": arrival["accession"],
            "arrived_at": arrival["arrived_at"],
            "note": arrival["note"],
            "received_at": arrival["received_at"],
            "covered_species": stop.get("covered_species", []) if stop else [],
            "matched_route_stop": bool(stop),
        })

    route_versions = [dict(row) for row in conn.execute(
        "SELECT route_ref,version,basis,edition,catalog_sequence,budget,stop_count,species_count,"
        "hall_switches,issued_at FROM tour_routes WHERE tour_id=? ORDER BY version", (tour_id,)
    ).fetchall()]
    current_edition = glossary.edition(conn)
    current_sequence = catalog.snapshot(conn)
    used = len({a["cabinet"] for a in arrivals})
    quota = {
        "max_cabinets": tour["max_cabinets"],
        "reported_cabinets": used,
        "used": used,
        "remaining": max(0, tour["max_cabinets"] - used),
    }
    start_hall_row = conn_hall(conn, tour["start_hall"])
    start = {
        "kind": tour["start_kind"], "ref": tour["start_ref"], "hall": tour["start_hall"],
        "title": start_hall_row["title"] if start_hall_row else None,
        "is_open": bool(start_hall_row["is_open"]) if start_hall_row else None,
    }
    trade_off = {
        "rule": "maximize_distinct_mineral_species_then_minimize_hall_switches",
        "demanded_wants": len(wants),
        "resolved_species": len(set(owner_order)),
        "tour_species_covered": len(tour_covered),
        "route_species_covered": route["species_count"],
        "hall_switches": route["hall_switches"],
        "hall_sequence": route["hall_sequence"],
        "sacrificed_count": len(sacrificed),
        "pending_confirmation": [w["position"] for w in wants
                                 if w["resolution_state"] == "ambiguous" and w["status"] != "confirmed"],
    }
    return {
        "tour_id": tour_id,
        "status": tour["status"],
        "created_by": tour["created_by"],
        "created_at": tour["created_at"],
        "start": start,
        "max_cabinets": tour["max_cabinets"],
        "quota": quota,
        "edition": current_edition["id"],
        "catalog_sequence": current_sequence,
        "route": route,
        "current_route": route,
        "itinerary": route,
        "plan": route,
        "route_ref": route["route_ref"],
        "stops": route["stops"],
        "current_route_ref": tour["current_route_ref"],
        "route_versions": route_versions,
        "wants": [want_view(w) for w in wants],
        "visited": visited,
        "missed": missed,
        "missing": missed,
        "omitted": missed,
        "sacrificed": sacrificed,
        "trade_off": trade_off,
        "fresh": current_edition["id"] == route["edition"] and current_sequence == route["catalog_sequence"],
        "current": {"edition": current_edition["id"], "catalog_sequence": current_sequence},
    }


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def plan(conn, body, role):
    request = read_plan_request(body)
    tour_id = request["tour_id"]
    start = resolve_start(conn, request["parsed_start"])
    wants = request["wants"]
    fingerprint = plan_fingerprint(tour_id, start, request["max_cabinets"], wants)

    existing = require_tour_or_none(conn, tour_id)
    if existing is not None:
        if existing["plan_fingerprint"] != fingerprint:
            raise BusinessError(
                "Tour number was already used with a different wish list, start or cabinet limit",
                409, code="tour_exists",
            )
        return json.loads(existing["initial_result"])

    edition_row = glossary.edition(conn)
    conn.execute(
        "INSERT INTO study_tours(tour_id,start_kind,start_ref,start_hall,max_cabinets,"
        "plan_fingerprint,initial_result,created_by) VALUES (?,?,?,?,?,?,?,?)",
        (tour_id, start["kind"], start["ref"], start["hall"], request["max_cabinets"],
         fingerprint, "{}", role),
    )
    for want in wants:
        resolution = resolve_want(conn, edition_row, want)
        conn.execute(
            "INSERT INTO tour_wants(tour_id,position,want_ref,phrase,phrase_key,region,hall_scope,"
            "resolution_state,owners,missing_context,candidates) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (tour_id, want["position"], want["want_ref"], want["phrase"], want["phrase_key"],
             want["region"], want["hall"], resolution["state"], canonical(resolution["owners"]),
             canonical(resolution["missing_context"]), canonical(resolution["candidates"])),
        )
    tour = require_tour(conn, tour_id)
    issue_route(conn, tour, fetch_wants(conn, tour_id), [], basis="initial",
                note=None, actor=role)
    view = tour_view(conn, tour_id)
    conn.execute("UPDATE study_tours SET initial_result=? WHERE tour_id=?",
                 (canonical(view), tour_id))
    return view


def require_tour_or_none(conn, tour_id):
    return conn.execute("SELECT * FROM study_tours WHERE tour_id=?", (tour_id,)).fetchone()


def issue_route(conn, tour, wants, arrivals, *, basis, note, actor):
    return build_route(conn, tour, wants, arrivals, basis=basis, note=note, actor=actor)


def check_in(conn, body, role):
    if not isinstance(body, dict):
        raise BusinessError("Command body must be an object", 400)
    tour_id = tour_id_of(body)
    arrival_ref = types.identifier(pick(body, ARRIVAL_REF_KEYS), "arrival_ref")
    cabinet = types.identifier(pick(body, CABINET_KEYS), "cabinet")
    route_ref_raw = pick(body, ROUTE_REF_KEYS)
    accession_raw = pick(body, ("accession", "specimen", "accession_code"))
    arrived_at = optional_text(pick(body, ("arrived_at", "at", "occurred_at", "timestamp")), "arrived_at", hi=40)
    note = optional_text(pick(body, ("note", "comment")), "note", hi=200)
    request_digest = digest(body)

    tour = require_tour(conn, tour_id)

    prior = conn.execute("SELECT * FROM tour_arrivals WHERE arrival_ref=?", (arrival_ref,)).fetchone()
    if prior is not None:
        if prior["request_digest"] != request_digest:
            raise BusinessError("Arrival reference was retried with a different cabinet record",
                                409, code="arrival_ref_reused")
        if prior["result_json"]:
            return json.loads(prior["result_json"])
        raise BusinessError("Arrival record is still being settled", 409)

    duplicate_cabinet = conn.execute(
        "SELECT * FROM tour_arrivals WHERE tour_id=? AND cabinet=?", (tour_id, cabinet)
    ).fetchone()
    if duplicate_cabinet is not None and duplicate_cabinet["result_json"]:
        # The same cabinet was already deducted; a new reference must not charge it again.
        return json.loads(duplicate_cabinet["result_json"])

    route_ref = route_ref_raw or tour["current_route_ref"]
    if not route_ref:
        raise BusinessError("The tour has no issued route to recognise the arrival against", 409)
    route_row = conn.execute(
        "SELECT * FROM tour_routes WHERE route_ref=? AND tour_id=?", (route_ref, tour_id)
    ).fetchone()
    if route_row is None:
        if route_ref_raw is None:
            route_row = find_route_containing(conn, tour_id, cabinet)
            if route_row is not None:
                route_ref = route_row["route_ref"]
        if route_row is None:
            raise BusinessError("The route slip named by the arrival does not belong to this tour", 404)
    issued_plan = json.loads(route_row["plan_json"])
    matched_stop = next((stop for stop in issued_plan["stops"] if stop["cabinet"] == cabinet), None)
    if matched_stop is None:
        if route_ref_raw is None:
            history_row = find_route_containing(conn, tour_id, cabinet)
            if history_row is not None:
                route_row = history_row
                route_ref = history_row["route_ref"]
                issued_plan = json.loads(route_row["plan_json"])
                matched_stop = next(
                    (stop for stop in issued_plan["stops"] if stop["cabinet"] == cabinet), None
                )
        if matched_stop is None:
            raise BusinessError(
                "That cabinet is not a stop on the route the group held; late records are recognised "
                "against the route issue actually received",
                409, code="not_on_issued_route",
            )

    accession = None
    if accession_raw is not None:
        accession = types.identifier(accession_raw, "accession")
        if conn.execute("SELECT 1 FROM specimen_cards WHERE accession=?", (accession,)).fetchone() is None:
            raise BusinessError("Reported specimen accession is not registered", 404)

    hall_row = conn.execute(
        "SELECT h.code FROM display_cabinets c JOIN gallery_halls h ON c.hall=h.code WHERE c.code=?",
        (cabinet,),
    ).fetchone()
    hall = hall_row["code"] if hall_row else matched_stop["hall"]

    conn.execute(
        "INSERT INTO tour_arrivals(arrival_ref,tour_id,route_ref,cabinet,hall,accession,"
        "request_digest,reported_by,arrived_at,note) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (arrival_ref, tour_id, route_ref, cabinet, hall, accession, request_digest, role, arrived_at, note),
    )

    arrivals = fetch_arrivals(conn, tour_id)
    wants = fetch_wants(conn, tour_id)
    issue_route(conn, tour, wants, arrivals, basis="checkin",
                note=f"Cabinet {cabinet} reported under {route_ref}", actor=role)
    view = tour_view(conn, tour_id)
    result = {
        "checkin": {
            "arrival_ref": arrival_ref,
            "tour_id": tour_id,
            "cabinet": cabinet,
            "hall": hall,
            "route_ref": route_ref,
            "recognised_against": route_ref,
            "matched_stop_position": matched_stop["position"],
            "accession": accession,
            "arrived_at": arrived_at,
            "deducted_cabinet": True,
            "replayed": False,
        },
        **view,
    }
    conn.execute("UPDATE tour_arrivals SET result_json=? WHERE arrival_ref=?",
                 (canonical(result), arrival_ref))
    return result


def replan(conn, body, role):
    if not isinstance(body, dict):
        raise BusinessError("Command body must be an object", 400)
    tour_id = tour_id_of(body)
    tour = require_tour(conn, tour_id)
    reason = optional_text(pick(body, ("reason", "note", "trigger", "cause")), "reason", hi=200)
    ref = pick(body, ("change_ref", "ref", "closure_ref", "move_ref"))
    note = reason or "Re-arrange the remaining route after a hall closure or cabinet move"
    if ref:
        note = f"{note} ({ref})"
    wants = fetch_wants(conn, tour_id)
    arrivals = fetch_arrivals(conn, tour_id)
    route = issue_route(conn, tour, wants, arrivals, basis="replan", note=note, actor=role)
    view = tour_view(conn, tour_id)
    view["replan"] = {
        "route_ref": route["route_ref"],
        "version": route["version"],
        "basis": route["basis"],
        "stop_count": route["stop_count"],
        "hall_switches": route["hall_switches"],
        "note": note,
    }
    return view


def confirm_term(conn, body, role):
    if not isinstance(body, dict):
        raise BusinessError("Command body must be an object", 400)
    tour_id = tour_id_of(body)
    tour = require_tour(conn, tour_id)
    wants = fetch_wants(conn, tour_id)
    want = locate_want(conn, tour_id, body, wants)
    note = optional_text(pick(body, ("review_note", "note", "confirm_note")), "review_note", hi=200)

    mineral_choice = pick(body, MINERAL_CHOICE_KEYS)
    region = pick(body, REGION_KEYS)
    hall = pick(body, HALL_KEYS)
    if mineral_choice is not None:
        mineral = types.identifier(mineral_choice, "mineral")
        if conn.execute("SELECT 1 FROM mineral_species WHERE code=?", (mineral,)).fetchone() is None:
            raise BusinessError("Confirmed mineral is not registered", 404)
        conn.execute(
            "UPDATE tour_wants SET status='confirmed',confirmed_mineral=?,confirm_note=? WHERE id=?",
            (mineral, note or "Teacher confirmed the local name's mineral", want["id"]),
        )
    elif region is not None or hall is not None:
        new_region = types.enum_value(region or want["region"], "region", types.ALLOWED_REGION)
        new_hall = hall if hall is not None else want["hall_scope"]
        new_hall = types.identifier(new_hall, "hall") if new_hall != "ALL" else "ALL"
        if new_hall != "ALL" and conn_hall(conn, new_hall) is None:
            raise BusinessError("Origin hall is not registered", 404)
        edition_row = glossary.edition(conn)
        resolution = with_candidates(label_resolution.rewrite(
            conn, edition_row,
            SimpleNamespace(phrase=want["phrase"], context=types.AliasScope(new_region, new_hall)),
        ))
        unique_owner = resolution["owners"][0] if resolution["state"] == "resolved" and len(
            resolution["owners"]) == 1 else None
        conn.execute(
            "UPDATE tour_wants SET region=?,hall_scope=?,resolution_state=?,owners=?,"
            "missing_context=?,candidates=?,status=?,confirmed_mineral=?,confirm_note=? WHERE id=?",
            (new_region, new_hall, resolution["state"], canonical(resolution["owners"]),
             canonical(resolution["missing_context"]), canonical(resolution["candidates"]),
             "confirmed" if unique_owner else "pending", unique_owner,
             note or "Teacher supplied the origin context", want["id"]),
        )
    else:
        raise BusinessError("Confirm the mineral code or supply the origin region/hall", 422, code="fields")

    wants = fetch_wants(conn, tour_id)
    arrivals = fetch_arrivals(conn, tour_id)
    issue_route(conn, tour, wants, arrivals, basis="confirmation",
                note="Ambiguous or corrected name confirmed", actor=role)
    return tour_view(conn, tour_id)


def locate_want(conn, tour_id: str, body: dict, wants: list):
    locator = pick(body, ("want_id", "want", "want_position", "position"))
    if locator is not None:
        if isinstance(locator, int) and not isinstance(locator, bool):
            match = next((w for w in wants if w["position"] == locator), None)
            if match:
                return match
        if isinstance(locator, str):
            if locator.isdigit():
                match = next((w for w in wants if w["position"] == int(locator)), None)
                if match:
                    return match
            match = next((w for w in wants if w["want_ref"] == locator), None)
            if match:
                return match
            match = next((w for w in wants if w["phrase"] == locator), None)
            if match:
                return match
    phrase = pick(body, ("phrase", "name", "query"))
    if phrase is not None:
        key = types.normalized(types.name(phrase, "phrase", hi=160))
        match = next((w for w in wants if w["phrase_key"] == key), None)
        if match:
            return match
    raise BusinessError("The tour wish to confirm was not found", 404)


def read_tour(conn, body, _role):
    if not isinstance(body, dict):
        raise BusinessError("Command body must be an object", 400)
    tour_id = tour_id_of(body)
    route_ref = pick(body, ("route_ref", "route_id"))
    return tour_view(conn, tour_id, route_ref=route_ref)


def list_tours(conn, body, _role):
    body = body if isinstance(body, dict) else {}
    limit = types.integer(body.get("limit", 20), "limit", 1, 100)
    status = body.get("status")
    if status is not None:
        types.enum_value(status, "status", {"open", "finished", "cancelled"})
    rows = conn.execute(
        "SELECT t.*, (SELECT count(*) FROM tour_arrivals a WHERE a.tour_id=t.tour_id) AS arrival_count,"
        " (SELECT count(*) FROM tour_routes r WHERE r.tour_id=t.tour_id) AS route_count "
        "FROM study_tours t WHERE (? IS NULL OR t.status=?) ORDER BY t.rowid DESC LIMIT ?",
        (status, status, limit),
    ).fetchall()
    tours = []
    for row in rows:
        current = None
        if row["current_route_ref"]:
            route_row = conn.execute(
                "SELECT route_ref,version,stop_count,species_count,hall_switches FROM tour_routes "
                "WHERE route_ref=?", (row["current_route_ref"],),
            ).fetchone()
            current = dict(route_row) if route_row else None
        tours.append({
            "tour_id": row["tour_id"], "status": row["status"],
            "start": {"kind": row["start_kind"], "ref": row["start_ref"], "hall": row["start_hall"]},
            "max_cabinets": row["max_cabinets"],
            "reported_cabinets": row["arrival_count"],
            "remaining_cabinets": max(0, row["max_cabinets"] - row["arrival_count"]),
            "route_count": row["route_count"],
            "current_route": current,
            "created_at": row["created_at"],
        })
    return {"tours": tours, "count": len(tours)}


# ---------------------------------------------------------------------------
# Deterministic end-to-end replay used by ``python3 -m app tour-demo``
# ---------------------------------------------------------------------------


def demo(conn) -> dict:
    plan_one = plan(conn, {
        "tour_id": "TOUR-DEMO-01",
        "start": "NORTH-HALL",
        "max_cabinets": 3,
        "wants": ["lamp crystal", "winter beam", "钟乳石"],
    }, "operator")
    first_cabinet = plan_one["route"]["stops"][0]["cabinet"]
    first_route = plan_one["route"]["route_ref"]
    on_time = check_in(conn, {
        "tour_id": "TOUR-DEMO-01", "arrival_ref": "ARR-DEMO-ON",
        "cabinet": first_cabinet, "route_ref": first_route,
    }, "operator")

    catalog.close_hall(conn, {
        "hall": "EAST-HALL", "ref": "CLOSE-DEMO-E", "note": "East hall relighting",
        "because_of": "WORK-DEMO",
    }, "operator")
    replanned = replan(conn, {"tour_id": "TOUR-DEMO-01", "reason": "East hall closed"}, "operator")
    after_closure = [stop["cabinet"] for stop in replanned["route"]["stops"]]

    late = check_in(conn, {
        "tour_id": "TOUR-DEMO-01", "arrival_ref": "ARR-DEMO-LATE",
        "cabinet": "CAB-E02", "route_ref": first_route,
        "arrived_at": "2026-12-04T10:20:00Z",
    }, "operator")
    retry = check_in(conn, {
        "tour_id": "TOUR-DEMO-01", "arrival_ref": "ARR-DEMO-LATE",
        "cabinet": "CAB-E02", "route_ref": first_route,
        "arrived_at": "2026-12-04T10:20:00Z",
    }, "operator")
    final_view = read_tour(conn, {"tour_id": "TOUR-DEMO-01"}, "viewer")

    # The east-hall closure was a staged incident for tour one; lift it so the
    # separate ambiguity scenario can route the coastal Quartz spelling.
    catalog.reopen_hall(conn, {"ref": "CLOSE-DEMO-E"}, "admin")

    ambiguous_plan = plan(conn, {
        "tour_id": "TOUR-DEMO-02", "start": "NORTH-HALL",
        "max_cabinets": 2, "wants": ["glow spar"],
    }, "operator")
    confirmed = confirm_term(conn, {
        "tour_id": "TOUR-DEMO-02", "want_id": 1, "mineral": "MIN-QUARTZ",
        "review_note": "Coastal local origin confirmed by teacher",
    }, "operator")

    return {
        "initial_route": [stop["cabinet"] for stop in plan_one["route"]["stops"]],
        "initial_switches": plan_one["route"]["hall_switches"],
        "on_time_deducted": on_time["quota"]["used"],
        "route_after_east_closure": after_closure,
        "late_recognised_against": late["checkin"]["recognised_against"],
        "late_quota_used": late["quota"]["used"],
        "retry_matches_first_record": retry == late,
        "final_route": [stop["cabinet"] for stop in final_view["route"]["stops"]],
        "final_missed": [item["reason"] for item in final_view["missed"]],
        "ambiguous_state": ambiguous_plan["wants"][0]["state"],
        "ambiguous_reasons": [item["reason"] for item in ambiguous_plan["missed"]],
        "confirmed_route": [stop["cabinet"] for stop in confirmed["route"]["stops"]],
    }
