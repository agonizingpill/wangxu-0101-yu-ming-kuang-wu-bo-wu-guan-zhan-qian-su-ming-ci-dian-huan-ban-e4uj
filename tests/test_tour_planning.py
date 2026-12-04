"""Study-tour planning: name resolution, quota optimisation, replanning and
the late cabinet-arrival ledger rules from the tour-desk specification."""
from tests import GalleryTest
from runtime.storage import transaction


class StudyTourTests(GalleryTest):
    def plan(self, body, role="operator"):
        return self.command("plan-tour", body, role)

    def read(self, tour_id="TOUR-01", role="viewer", **extra):
        return self.command("read-tour", {"tour_id": tour_id, **extra}, role)

    def checkin(self, tour_id, arrival_ref, cabinet, route_ref=None, role="operator", **extra):
        body = {"tour_id": tour_id, "arrival_ref": arrival_ref, "cabinet": cabinet}
        if route_ref is not None:
            body["route_ref"] = route_ref
        body.update(extra)
        return self.command("check-in-cabinet", body, role)

    def replan(self, tour_id="TOUR-01", reason="site change", role="operator"):
        return self.command("replan-tour", {"tour_id": tour_id, "reason": reason}, role)

    def arrivals_count(self, tour_id):
        with transaction(self.path, write=False) as conn:
            return conn.execute(
                "SELECT count(*) FROM tour_arrivals WHERE tour_id=?", (tour_id,)
            ).fetchone()[0]

    def arrival_rows(self, tour_id):
        with transaction(self.path, write=False) as conn:
            return [dict(r) for r in conn.execute(
                "SELECT arrival_ref,route_ref,cabinet FROM tour_arrivals WHERE tour_id=? ORDER BY rowid",
                (tour_id,),
            )]

    WISHES = ["lamp crystal", "winter beam", "钟乳石"]

    def test_full_route_visits_each_open_hall_once_in_stable_order(self):
        plan = self.plan({
            "tour_id": "TOUR-01", "start": "NORTH-HALL",
            "max_cabinets": 3, "wants": self.WISHES,
        })
        route = plan["route"]
        self.assertEqual([s["cabinet"] for s in route["stops"]],
                         ["CAB-A12", "CAB-E02", "CAB-S07"])
        self.assertEqual([s["hall"] for s in route["stops"]],
                         ["NORTH-HALL", "EAST-HALL", "STUDY"])
        self.assertEqual(route["hall_switches"], 2)
        self.assertEqual(route["species_covered"],
                         ["MIN-CALCITE", "MIN-FLUORITE", "MIN-QUARTZ"])
        self.assertEqual(route["stop_count"], 3)
        self.assertEqual(plan["quota"],
                         {"max_cabinets": 3, "reported_cabinets": 0, "used": 0, "remaining": 3})
        self.assertTrue(all(w["state"] == "resolved" for w in plan["wants"]))
        self.assertEqual(plan["missed"], [])
        self.assertEqual(plan["sacrificed"], [])
        self.assertTrue(plan["fresh"])
        # Every stop carries the concrete on-display specimen projected now.
        first = route["stops"][0]
        self.assertEqual(first["accession"], "JG-F01")
        self.assertEqual(first["specimens"][0]["source_label"], "Linden quarry")
        self.assertEqual(first["switches_from_previous"], 0)
        self.assertEqual(route["stops"][1]["switches_from_previous"], 1)
        # The query interface returns the same issued route.
        read = self.read()
        self.assertEqual(read["route"]["route_ref"], route["route_ref"])
        self.assertEqual(read["current_route_ref"], route["route_ref"])
        self.assertEqual(len(read["route_versions"]), 1)

    def test_start_may_be_a_specific_cabinet(self):
        plan = self.plan({
            "tour_id": "TOUR-START-CAB", "start": "CAB-S07",
            "max_cabinets": 1, "wants": ["钟乳石"],
        })
        self.assertEqual(plan["start"]["kind"], "cabinet")
        self.assertEqual([s["cabinet"] for s in plan["route"]["stops"]], ["CAB-S07"])
        self.assertEqual(plan["route"]["stops"][0]["switches_from_previous"], 0)

    def test_quota_trades_species_coverage_and_reports_the_sacrificed_wish(self):
        plan = self.plan({
            "tour_id": "TOUR-QUOTA", "start": "NORTH-HALL",
            "max_cabinets": 2, "wants": self.WISHES,
        })
        route = plan["route"]
        self.assertEqual(route["stop_count"], 2)
        self.assertEqual(route["species_count"], 2)
        self.assertEqual([s["cabinet"] for s in route["stops"]], ["CAB-A12", "CAB-E02"])
        self.assertEqual(plan["quota"]["remaining"], 2)
        reasons = {(m["phrase"], m["reason"]): m for m in plan["missed"]}
        self.assertIn(("钟乳石", "quota_exhausted"), reasons)
        sacrificed = plan["sacrificed"]
        self.assertEqual(len(sacrificed), 1)
        self.assertEqual(sacrificed[0]["owners"], ["MIN-CALCITE"])
        self.assertEqual([c["cabinet"] for c in sacrificed[0]["available_cabinets"]], ["CAB-S07"])
        self.assertEqual(plan["trade_off"]["sacrificed_count"], 1)
        self.assertEqual(plan["trade_off"]["rule"],
                         "maximize_distinct_mineral_species_then_minimize_hall_switches")

    def test_ambiguous_name_is_held_for_confirmation_and_never_routed(self):
        plan = self.plan({
            "tour_id": "TOUR-AMB", "start": "NORTH-HALL",
            "max_cabinets": 3, "wants": ["glow spar"],
        })
        self.assertEqual(plan["route"]["stops"], [])
        want = plan["wants"][0]
        self.assertEqual(want["state"], "ambiguous")
        self.assertEqual(want["missing_context"], ["region", "hall"])
        self.assertEqual({c["mineral"] for c in want["candidates"]},
                         {"MIN-FLUORITE", "MIN-QUARTZ"})
        missed = plan["missed"][0]
        self.assertEqual(missed["reason"], "ambiguous")
        self.assertEqual({c["mineral"] for c in missed["candidates"]},
                         {"MIN-FLUORITE", "MIN-QUARTZ"})
        # Confirming the coastal owner issues a new route through East hall.
        confirmed = self.command("confirm-tour-term", {
            "tour_id": "TOUR-AMB", "want_id": 1, "mineral": "MIN-QUARTZ",
            "review_note": "Teacher picks the coastal meaning",
        }, "operator")
        self.assertEqual([s["cabinet"] for s in confirmed["route"]["stops"]], ["CAB-E02"])
        self.assertEqual(confirmed["wants"][0]["status"], "confirmed")
        self.assertEqual(confirmed["wants"][0]["confirmed_mineral"], "MIN-QUARTZ")
        self.assertEqual(confirmed["missed"], [])
        self.assertEqual(confirmed["route"]["version"], 2)

    def test_origin_context_disambiguates_the_name_at_plan_time(self):
        coast = self.plan({
            "tour_id": "TOUR-ORIGIN-1", "start": "NORTH-HALL", "max_cabinets": 2,
            "wants": [{"name": "glow spar", "region": "COAST", "hall": "EAST-HALL"}],
        })
        self.assertEqual(coast["wants"][0]["state"], "resolved")
        self.assertEqual(coast["wants"][0]["owners"], ["MIN-QUARTZ"])
        self.assertEqual([s["cabinet"] for s in coast["route"]["stops"]], ["CAB-E02"])

        ridge = self.plan({
            "tour_id": "TOUR-ORIGIN-2", "start": "EAST-HALL", "max_cabinets": 2,
            "wants": [{"name": "glow spar", "region": "RIDGE"}],
        })
        self.assertEqual(ridge["wants"][0]["owners"], ["MIN-FLUORITE"])
        self.assertEqual([s["cabinet"] for s in ridge["route"]["stops"]], ["CAB-A12"])

    def test_unknown_name_is_reported_as_unlisted(self):
        plan = self.plan({
            "tour_id": "TOUR-UNKNOWN", "start": "NORTH-HALL",
            "max_cabinets": 2, "wants": ["moonstone of the old school"],
        })
        self.assertEqual(plan["wants"][0]["state"], "unlisted")
        self.assertEqual(plan["route"]["stops"], [])
        self.assertEqual(plan["missed"][0]["reason"], "unlisted")
        # The teacher may still map an unlisted local word to a registered species.
        confirmed = self.command("confirm-tour-term", {
            "tour_id": "TOUR-UNKNOWN", "want_id": 1, "mineral": "MIN-CALCITE",
        }, "operator")
        self.assertEqual([s["cabinet"] for s in confirmed["route"]["stops"]], ["CAB-S07"])

    def test_closed_hall_is_not_routed_and_explains_the_miss(self):
        self.command("close-hall", {
            "hall": "NORTH-HALL", "ref": "CLOSE-T1", "note": "North lights off",
            "because_of": "WORK-T1",
        }, "operator")
        plan = self.plan({
            "tour_id": "TOUR-CLOSED", "start": "NORTH-HALL",
            "max_cabinets": 2, "wants": ["lamp crystal", "winter beam"],
        })
        self.assertFalse(plan["start"]["is_open"])
        self.assertEqual([s["cabinet"] for s in plan["route"]["stops"]], ["CAB-E02"])
        reason = next(m for m in plan["missed"] if m["phrase"] == "lamp crystal")
        self.assertEqual(reason["reason"], "hall_closed")
        self.assertEqual(reason["closed_halls"], ["NORTH-HALL"])
        self.assertEqual(reason["closures"][0]["ref"], "CLOSE-T1")

    def test_replan_after_closure_drops_closed_hall_and_keeps_quota(self):
        plan = self.plan({
            "tour_id": "TOUR-REPLAN-CLOSE", "start": "NORTH-HALL",
            "max_cabinets": 3, "wants": self.WISHES,
        })
        first_ref = plan["route"]["route_ref"]
        self.command("close-hall", {
            "hall": "EAST-HALL", "ref": "CLOSE-T6", "note": "East relighting",
            "because_of": "WORK-T6",
        }, "operator")
        replanned = self.replan("TOUR-REPLAN-CLOSE", reason="East hall closure")
        route = replanned["route"]
        self.assertEqual(route["version"], 2)
        self.assertNotEqual(route["route_ref"], first_ref)
        self.assertEqual([s["cabinet"] for s in route["stops"]], ["CAB-A12", "CAB-S07"])
        self.assertEqual(route["budget"], 3)
        reason = next(m for m in replanned["missed"] if m["phrase"] == "winter beam")
        self.assertEqual(reason["reason"], "hall_closed")
        # The frozen first issue remains inspectable as the slip originally issued.
        old = self.read("TOUR-REPLAN-CLOSE", route_ref=first_ref)
        self.assertEqual([s["cabinet"] for s in old["route"]["stops"]],
                         ["CAB-A12", "CAB-E02", "CAB-S07"])
        current = self.read("TOUR-REPLAN-CLOSE")
        self.assertEqual(current["route"]["route_ref"], route["route_ref"])
        self.assertEqual(len(current["route_versions"]), 2)

    def test_replan_after_cabinet_move_follows_the_specimen(self):
        plan = self.plan({
            "tour_id": "TOUR-MOVE", "start": "NORTH-HALL",
            "max_cabinets": 2, "wants": ["lamp crystal"],
        })
        self.assertEqual([s["cabinet"] for s in plan["route"]["stops"]], ["CAB-A12"])
        move = self.move()
        self.place(move)
        replanned = self.replan("TOUR-MOVE", reason="Fluorite cabinet move")
        stop = replanned["route"]["stops"][0]
        self.assertEqual(stop["cabinet"], "CAB-A20")
        self.assertEqual(stop["accession"], "JG-F01")
        self.assertTrue(stop["live"]["still_valid"])

    def test_checkin_deducts_cabinet_and_retry_never_deducts_twice(self):
        plan = self.plan({
            "tour_id": "TOUR-CHECKIN", "start": "NORTH-HALL",
            "max_cabinets": 3, "wants": self.WISHES,
        })
        route_ref = plan["route"]["route_ref"]
        first = self.checkin("TOUR-CHECKIN", "ARR-001", "CAB-A12", route_ref)
        self.assertTrue(first["checkin"]["deducted_cabinet"])
        self.assertEqual(first["quota"]["used"], 1)
        self.assertEqual(first["quota"]["remaining"], 2)
        self.assertEqual(first["route"]["version"], 2)
        self.assertEqual([s["cabinet"] for s in first["route"]["stops"]], ["CAB-E02", "CAB-S07"])
        # The same record retried returns the stored result and adds no ledger row.
        retry = self.checkin("TOUR-CHECKIN", "ARR-001", "CAB-A12", route_ref)
        self.assertEqual(retry, first)
        self.assertEqual(self.arrivals_count("TOUR-CHECKIN"), 1)
        read = self.read("TOUR-CHECKIN")
        self.assertEqual(read["quota"]["used"], 1)
        self.assertEqual([v["arrival_ref"] for v in read["visited"]], ["ARR-001"])
        self.assertTrue(read["visited"][0]["matched_route_stop"])

    def test_late_arrival_is_recognised_by_the_route_actually_held(self):
        plan = self.plan({
            "tour_id": "TOUR-LATE", "start": "NORTH-HALL",
            "max_cabinets": 3, "wants": self.WISHES,
        })
        r1 = plan["route"]["route_ref"]
        # On-time report at the first stop moves the current slip to version two.
        self.checkin("TOUR-LATE", "ARR-ON", "CAB-A12", r1)
        # East hall closes; the remainder is replanned without CAB-E02.
        self.command("close-hall", {
            "hall": "EAST-HALL", "ref": "CLOSE-LATE", "note": "East closed",
            "because_of": "WORK-LATE",
        }, "operator")
        replanned = self.replan("TOUR-LATE")
        self.assertEqual([s["cabinet"] for s in replanned["route"]["stops"]], ["CAB-S07"])
        current_ref = replanned["route"]["route_ref"]
        self.assertNotIn("CAB-E02", [s["cabinet"] for s in replanned["route"]["stops"]])
        # The late CAB-E02 record is honoured against the original slip R1,
        # even though the live route no longer lists that cabinet.
        late = self.checkin("TOUR-LATE", "ARR-LATE", "CAB-E02", r1,
                            arrived_at="2026-12-04T10:20:00Z", note="Batch sync late")
        self.assertEqual(late["checkin"]["recognised_against"], r1)
        self.assertEqual(late["quota"]["used"], 2)
        self.assertEqual(late["quota"]["remaining"], 1)
        self.assertEqual([s["cabinet"] for s in late["route"]["stops"]], ["CAB-S07"])
        # Retry of the late record is a replay, not a second deduction.
        retry = self.checkin("TOUR-LATE", "ARR-LATE", "CAB-E02", r1,
                             arrived_at="2026-12-04T10:20:00Z", note="Batch sync late")
        self.assertEqual(retry, late)
        self.assertEqual(self.arrivals_count("TOUR-LATE"), 2)
        self.assertEqual(self.arrival_rows("TOUR-LATE"), [
            {"arrival_ref": "ARR-ON", "route_ref": r1, "cabinet": "CAB-A12"},
            {"arrival_ref": "ARR-LATE", "route_ref": r1, "cabinet": "CAB-E02"},
        ])
        # Every demanded species is now accounted for: two via recognised visits,
        # Calcite via the current remaining stop.
        read = self.read("TOUR-LATE")
        self.assertEqual([m["reason"] for m in read["missed"]], [])
        # The supplementary deduction issued the newest remaining route (V4),
        # while the replan issue V3 stays in the version chain.
        self.assertEqual(read["current_route_ref"], late["route"]["route_ref"])
        self.assertEqual([v["route_ref"] for v in read["route_versions"]],
                         [r1, "ROUTE-TOUR-LATE-V2", current_ref, late["route"]["route_ref"]])

    def test_arrival_for_cabinet_absent_from_held_route_is_rejected(self):
        plan = self.plan({
            "tour_id": "TOUR-NOREG", "start": "NORTH-HALL",
            "max_cabinets": 3, "wants": ["lamp crystal"],
        })
        r1 = plan["route"]["route_ref"]
        self.rejected("check-in-cabinet", {
            "tour_id": "TOUR-NOREG", "arrival_ref": "ARR-BAD",
            "cabinet": "CAB-A20", "route_ref": r1,
        }, role="operator", code="not_on_issued_route")
        self.assertEqual(self.arrivals_count("TOUR-NOREG"), 0)
        # A route issue from another tour cannot be used as the recognising slip.
        other = self.plan({
            "tour_id": "TOUR-OTHER", "start": "NORTH-HALL",
            "max_cabinets": 1, "wants": ["calcite"],
        })
        self.rejected("check-in-cabinet", {
            "tour_id": "TOUR-NOREG", "arrival_ref": "ARR-CROSS",
            "cabinet": "CAB-S07", "route_ref": other["route"]["route_ref"],
        }, role="operator", status=404)

    def test_same_arrival_reference_with_different_body_conflicts(self):
        plan = self.plan({
            "tour_id": "TOUR-REUSE", "start": "NORTH-HALL",
            "max_cabinets": 3, "wants": self.WISHES,
        })
        r1 = plan["route"]["route_ref"]
        self.checkin("TOUR-REUSE", "ARR-DUP", "CAB-A12", r1)
        self.rejected("check-in-cabinet", {
            "tour_id": "TOUR-REUSE", "arrival_ref": "ARR-DUP",
            "cabinet": "CAB-S07", "route_ref": r1,
        }, role="operator", code="arrival_ref_reused")
        self.assertEqual(self.arrivals_count("TOUR-REUSE"), 1)

    def test_tour_number_replays_identical_plan_and_conflicts_on_change(self):
        body = {
            "tour_id": "TOUR-IDEM", "start": "NORTH-HALL",
            "max_cabinets": 3, "wants": self.WISHES,
        }
        first = self.plan(body)
        again = self.plan(body)
        self.assertEqual(again, first)
        self.rejected("plan-tour", {**body, "max_cabinets": 2}, role="operator", code="tour_exists")

    def test_roles_and_command_aliases(self):
        body = {
            "tour_id": "TOUR-ROLES", "start": "NORTH-HALL",
            "max_cabinets": 3, "wants": self.WISHES,
        }
        self.rejected("plan-tour", body, role="viewer", code="forbidden", status=403)
        self.rejected("check-in-cabinet", {
            "tour_id": "TOUR-ROLES", "arrival_ref": "ARR-V", "cabinet": "CAB-A12",
        }, role="viewer", code="forbidden", status=403)
        planned = self.command("create-tour", body, "operator")
        self.assertEqual(planned["tour_id"], "TOUR-ROLES")
        route = self.command("tour-route", {"tour_id": "TOUR-ROLES"}, "viewer")
        self.assertEqual(route["route"]["route_ref"], planned["route"]["route_ref"])
        checked = self.command("cabinet-check-in", {
            "tour_id": "TOUR-ROLES", "arrival_ref": "ARR-ALIAS",
            "cabinet": "CAB-A12", "route_ref": planned["route"]["route_ref"],
        }, "operator")
        self.assertEqual(checked["quota"]["used"], 1)
        rerouted = self.command("reroute-tour", {"tour_id": "TOUR-ROLES"}, "operator")
        self.assertEqual(rerouted["route"]["version"], 3)  # initial + checkin + replan
        listed = self.command("tour-list", {"limit": 10}, "operator")
        ids = {t["tour_id"] for t in listed["tours"]}
        self.assertIn("TOUR-ROLES", ids)

    def test_cabinet_quota_covers_multiple_species_in_one_stop(self):
        # A second Quartz specimen shares CAB-A12 with the Fluorite (2 slots).
        self.command("register-specimen", {
            "accession": "JG-Q99", "mineral": "MIN-QUARTZ", "source_label": "Ridge teaching tray",
            "loan_condition": "permanent", "acquisition_year": 2001,
        }, "operator")
        move = {
            "move": "MOVE-Q99", "accession": "JG-Q99", "from_cabinet": None,
            "to_cabinet": "CAB-A12", "receipt": "TAG-Q99",
        }
        self.command("start-move", move, "operator")
        self.place(move)
        plan = self.plan({
            "tour_id": "TOUR-MULTI", "start": "NORTH-HALL",
            "max_cabinets": 2, "wants": ["lamp crystal", "winter beam"],
        })
        stop = plan["route"]["stops"][0]
        self.assertEqual([s["cabinet"] for s in plan["route"]["stops"]], ["CAB-A12"])
        self.assertEqual(plan["route"]["species_count"], 2)
        self.assertEqual({sp["accession"] for sp in stop["specimens"]}, {"JG-F01", "JG-Q99"})
        self.assertEqual(plan["quota"]["remaining"], 2)
        # Reporting the one cabinet deducts one slot and leaves no new species to route.
        checked = self.checkin("TOUR-MULTI", "ARR-MULTI", "CAB-A12", plan["route"]["route_ref"])
        self.assertEqual(checked["quota"]["used"], 1)
        self.assertEqual(checked["route"]["stops"], [])
        self.assertEqual([m["reason"] for m in checked["missed"]], [])

    def test_replan_without_changes_still_issues_a_fresh_issue(self):
        plan = self.plan({
            "tour_id": "TOUR-AGAIN", "start": "NORTH-HALL",
            "max_cabinets": 2, "wants": ["lamp crystal"],
        })
        again = self.replan("TOUR-AGAIN")
        self.assertEqual(again["route"]["version"], 2)
        self.assertEqual([s["cabinet"] for s in again["route"]["stops"]], ["CAB-A12"])
        self.assertEqual(plan["route"]["route_ref"] != again["route"]["route_ref"], True)

    def test_late_arrival_without_slip_reference_is_matched_to_history(self):
        plan = self.plan({
            "tour_id": "TOUR-NOREF", "start": "NORTH-HALL",
            "max_cabinets": 3, "wants": self.WISHES,
        })
        r1 = plan["route"]["route_ref"]
        self.checkin("TOUR-NOREF", "ARR-ON", "CAB-A12", r1)
        self.command("close-hall", {
            "hall": "EAST-HALL", "ref": "CLOSE-NOREF", "note": "East closed",
            "because_of": "WORK-NOREF",
        }, "operator")
        self.replan("TOUR-NOREF")
        # No route_ref on the late record: the ledger finds the newest issued
        # route that actually listed CAB-E02 and accepts the deduction.
        late = self.command("check-in-cabinet", {
            "tour_id": "TOUR-NOREF", "arrival_ref": "ARR-LATE-NOREF", "cabinet": "CAB-E02",
        }, "operator")
        self.assertIn(late["checkin"]["recognised_against"], {r1, "ROUTE-TOUR-NOREF-V2"})
        self.assertEqual(late["quota"]["used"], 2)
        self.assertEqual(self.arrivals_count("TOUR-NOREF"), 2)

    def test_alternative_request_field_names_are_accepted(self):
        plan = self.command("plan-tour", {
            "tour_ref": "TOUR-ALT",
            "start": {"hall": "NORTH-HALL"},
            "cabinet_quota": 2,
            "wanted": [{"query": "lamp crystal"}, "winter beam"],
        }, "operator")
        self.assertEqual(plan["tour_id"], "TOUR-ALT")
        self.assertEqual([s["cabinet"] for s in plan["route"]["stops"]], ["CAB-A12", "CAB-E02"])
        view = self.command("get-tour", {"tour_ref": "TOUR-ALT"}, "viewer")
        self.assertEqual(view["itinerary"]["route_ref"], plan["route"]["route_ref"])
