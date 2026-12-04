-- Study tour groups: reported wishes, frozen route issues and the cabinet
-- arrival ledger. A route issue is the slip the group actually held; late
-- cabinet records are matched back to that issue rather than the live plan.

CREATE TABLE study_tours (
    tour_id TEXT PRIMARY KEY,
    start_kind TEXT NOT NULL CHECK (start_kind IN ('hall','cabinet')),
    start_ref TEXT NOT NULL,
    start_hall TEXT NOT NULL,
    max_cabinets INTEGER NOT NULL CHECK (max_cabinets BETWEEN 1 AND 60),
    plan_fingerprint TEXT NOT NULL CHECK (length(plan_fingerprint)=64),
    initial_result TEXT NOT NULL,
    created_by TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','finished','cancelled')),
    current_route_ref TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE tour_wants (
    id INTEGER PRIMARY KEY,
    tour_id TEXT NOT NULL REFERENCES study_tours(tour_id) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position>0),
    want_ref TEXT,
    phrase TEXT NOT NULL,
    phrase_key TEXT NOT NULL,
    region TEXT NOT NULL,
    hall_scope TEXT NOT NULL,
    resolution_state TEXT NOT NULL CHECK (resolution_state IN ('resolved','ambiguous','unlisted')),
    owners TEXT NOT NULL,
    missing_context TEXT NOT NULL,
    candidates TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','confirmed')),
    confirmed_mineral TEXT REFERENCES mineral_species(code),
    confirm_note TEXT,
    UNIQUE(tour_id, position),
    UNIQUE(tour_id, want_ref)
);

CREATE TABLE tour_routes (
    route_ref TEXT PRIMARY KEY,
    tour_id TEXT NOT NULL REFERENCES study_tours(tour_id) ON DELETE CASCADE,
    version INTEGER NOT NULL CHECK (version>0),
    basis TEXT NOT NULL CHECK (basis IN ('initial','confirmation','replan','checkin')),
    edition TEXT NOT NULL REFERENCES glossary_editions(id),
    catalog_sequence INTEGER NOT NULL CHECK (catalog_sequence>=0),
    anchor_hall TEXT,
    budget INTEGER NOT NULL CHECK (budget>=0),
    stop_count INTEGER NOT NULL CHECK (stop_count>=0),
    species_count INTEGER NOT NULL CHECK (species_count>=0),
    hall_switches INTEGER NOT NULL CHECK (hall_switches>=0),
    note TEXT,
    plan_json TEXT NOT NULL,
    issued_by TEXT NOT NULL,
    issued_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE(tour_id, version)
);
CREATE INDEX tour_routes_tour_version ON tour_routes(tour_id, version);

CREATE TABLE tour_route_stops (
    route_ref TEXT NOT NULL REFERENCES tour_routes(route_ref) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position>0),
    cabinet TEXT NOT NULL REFERENCES display_cabinets(code),
    hall TEXT NOT NULL REFERENCES gallery_halls(code),
    accession TEXT NOT NULL REFERENCES specimen_cards(accession),
    mineral TEXT NOT NULL REFERENCES mineral_species(code),
    covered_species TEXT NOT NULL,
    want_positions TEXT NOT NULL,
    PRIMARY KEY (route_ref, position)
);

CREATE TABLE tour_arrivals (
    arrival_ref TEXT PRIMARY KEY,
    tour_id TEXT NOT NULL REFERENCES study_tours(tour_id) ON DELETE CASCADE,
    route_ref TEXT NOT NULL REFERENCES tour_routes(route_ref),
    cabinet TEXT NOT NULL REFERENCES display_cabinets(code),
    hall TEXT NOT NULL REFERENCES gallery_halls(code),
    accession TEXT REFERENCES specimen_cards(accession),
    request_digest TEXT NOT NULL CHECK (length(request_digest)=64),
    result_json TEXT,
    reported_by TEXT NOT NULL,
    arrived_at TEXT,
    note TEXT,
    received_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE(tour_id, cabinet)
);
CREATE INDEX tour_arrivals_tour ON tour_arrivals(tour_id);
