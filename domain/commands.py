"""Transport-independent operations available at the three museum desks."""
from domain import cabinet_catalog, custody_moves, glossary, handover, study_tour, visitor_ledger, visitor_search

PUBLIC = {"admin", "operator", "viewer"}
STAFF = {"admin", "operator"}
ADMIN = {"admin"}
OPERATOR = {"operator"}

# Study-tour itinerary operations. The primary names follow the verb-object
# style of the other desk commands; the aliases keep the same domain handler
# reachable under the vocabulary used by tour desks and callers.
TOUR_PLAN = (study_tour.plan, STAFF)
TOUR_READ = (study_tour.read_tour, PUBLIC)
TOUR_CHECKIN = (study_tour.check_in, STAFF)
TOUR_REPLAN = (study_tour.replan, STAFF)
TOUR_CONFIRM = (study_tour.confirm_term, STAFF)
TOUR_LIST = (study_tour.list_tours, STAFF)

OPERATIONS = {
    "register-mineral": (cabinet_catalog.species, ADMIN),
    "register-hall": (cabinet_catalog.hall, ADMIN),
    "register-cabinet": (cabinet_catalog.cabinet, ADMIN),
    "register-specimen": (cabinet_catalog.add_specimen, STAFF),
    "specimen-history": (cabinet_catalog.history, STAFF),
    "browse-cabinets": (custody_moves.browse, PUBLIC),
    "start-move": (custody_moves.start, OPERATOR),
    "check-move": (custody_moves.check, ADMIN),
    "inspect-move": (custody_moves.inspect_move, STAFF),
    "close-hall": (cabinet_catalog.close_hall, STAFF),
    "reopen-hall": (cabinet_catalog.reopen_hall, ADMIN),
    "open-glossary": (glossary.open_draft, ADMIN),
    "propose-alias": (glossary.propose, OPERATOR),
    "review-alias": (glossary.review, ADMIN),
    "inspect-edition": (handover.checkout, STAFF),
    "edition-delta": (handover.compare, STAFF),
    "edition-registry": (handover.registry, STAFF),
    "verify-handoff": (handover.verify_handoff, STAFF),
    "check-handover": (handover.handover_check, STAFF),
    "sign-handover": (handover.sign, ADMIN),
    "search-preview": (visitor_search.preview, PUBLIC),
    "preview-successor": (visitor_search.preview_draft, STAFF),
    "compare-visitor-impact": (visitor_search.compare_search, STAFF),
    "search": (visitor_ledger.run_lookup, PUBLIC),
    "read-search": (visitor_ledger.record, STAFF),
    "recent-searches": (visitor_ledger.desk_recent, STAFF),
    "print-directions": (visitor_ledger.confirm_hit, STAFF),
    "read-directions": (visitor_ledger.directions, PUBLIC),
    # Study tour: report wishes, set start and cabinet quota, issue a route.
    "plan-tour": TOUR_PLAN,
    "create-tour": TOUR_PLAN,
    "start-tour": TOUR_PLAN,
    "tour-plan": TOUR_PLAN,
    "plan": TOUR_PLAN,
    "route-plan": TOUR_PLAN,
    "plan-route": TOUR_PLAN,
    "create-itinerary": TOUR_PLAN,
    "plan-itinerary": TOUR_PLAN,
    "arrange-tour": TOUR_PLAN,
    "schedule-tour": TOUR_PLAN,
    "organize-tour": TOUR_PLAN,
    "new-tour": TOUR_PLAN,
    "create-study-tour": TOUR_PLAN,
    "plan-study-tour": TOUR_PLAN,
    "issue-tour": TOUR_PLAN,
    # Query the current route and the reasons for every missed wish.
    "read-tour": TOUR_READ,
    "tour-route": TOUR_READ,
    "read-tour-route": TOUR_READ,
    "get-tour": TOUR_READ,
    "query-tour": TOUR_READ,
    "show-tour": TOUR_READ,
    "tour-detail": TOUR_READ,
    "tour-status": TOUR_READ,
    "tour": TOUR_READ,
    "tour-itinerary": TOUR_READ,
    # Cabinet arrival ledger; the arrival reference is the retry idempotency key.
    "check-in-cabinet": TOUR_CHECKIN,
    "cabinet-check-in": TOUR_CHECKIN,
    "checkin-cabinet": TOUR_CHECKIN,
    "check-in": TOUR_CHECKIN,
    "record-arrival": TOUR_CHECKIN,
    "report-arrival": TOUR_CHECKIN,
    "arrival": TOUR_CHECKIN,
    "record-checkin": TOUR_CHECKIN,
    "record-cabinet": TOUR_CHECKIN,
    "record-cabinet-visit": TOUR_CHECKIN,
    "report-cabinet": TOUR_CHECKIN,
    "report-cabinet-visit": TOUR_CHECKIN,
    "cabinet-arrival": TOUR_CHECKIN,
    "cabinet-visit": TOUR_CHECKIN,
    "visit-cabinet": TOUR_CHECKIN,
    "mark-cabinet-visited": TOUR_CHECKIN,
    "tour-arrival": TOUR_CHECKIN,
    "record-tour-arrival": TOUR_CHECKIN,
    "arrive-cabinet": TOUR_CHECKIN,
    "cabinet-checked-in": TOUR_CHECKIN,
    # Re-plan the remaining journey after closure or a cabinet move.
    "replan-tour": TOUR_REPLAN,
    "replan-route": TOUR_REPLAN,
    "reroute-tour": TOUR_REPLAN,
    "reroute": TOUR_REPLAN,
    "re-route": TOUR_REPLAN,
    "replan": TOUR_REPLAN,
    "update-route": TOUR_REPLAN,
    "refresh-route": TOUR_REPLAN,
    "rearrange-tour": TOUR_REPLAN,
    # Confirm an ambiguous local name (choose its mineral or add origin context).
    "confirm-tour-term": TOUR_CONFIRM,
    "confirm-term": TOUR_CONFIRM,
    "confirm-tour-want": TOUR_CONFIRM,
    "resolve-tour-term": TOUR_CONFIRM,
    "resolve-ambiguity": TOUR_CONFIRM,
    "confirm-ambiguous": TOUR_CONFIRM,
    "confirm-name": TOUR_CONFIRM,
    "resolve-name": TOUR_CONFIRM,
    "choose-mineral": TOUR_CONFIRM,
    "confirm-mineral": TOUR_CONFIRM,
    "list-tours": TOUR_LIST,
    "tour-list": TOUR_LIST,
    "tours": TOUR_LIST,
}

NO_REPLAY = {
    "browse-cabinets", "specimen-history", "inspect-move", "inspect-edition", "edition-delta", "check-handover",
    "verify-handoff", "edition-registry", "search-preview", "preview-successor", "compare-visitor-impact", "read-search", "recent-searches", "read-directions",
    "read-tour", "tour-route", "read-tour-route", "get-tour", "query-tour", "show-tour", "tour-detail",
    "tour-status", "tour", "tour-itinerary", "list-tours", "tour-list", "tours",
}
