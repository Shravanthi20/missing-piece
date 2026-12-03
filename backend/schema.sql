-- Missing Piece PostgreSQL Schema (Shared Contracts)

CREATE TABLE IF NOT EXISTS stores (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    distance_km DOUBLE PRECISION NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS bays (
    id SERIAL PRIMARY KEY,
    store_id INTEGER NOT NULL REFERENCES stores(id),
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS technicians (
    id SERIAL PRIMARY KEY,
    store_id INTEGER NOT NULL REFERENCES stores(id),
    name TEXT NOT NULL,
    skills JSONB NOT NULL DEFAULT '[]'::jsonb,
    shift_start TEXT NOT NULL,
    shift_end TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vehicles (
    vin TEXT PRIMARY KEY,
    make TEXT NOT NULL,
    model TEXT NOT NULL,
    year INTEGER NOT NULL,
    engine TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS repair_orders (
    id INTEGER PRIMARY KEY,
    vin TEXT NOT NULL REFERENCES vehicles(vin),
    store_id INTEGER NOT NULL REFERENCES stores(id),
    bay_id INTEGER REFERENCES bays(id),
    tech_id INTEGER REFERENCES technicians(id),
    job_type TEXT NOT NULL DEFAULT 'brake job',
    customer_name TEXT NOT NULL DEFAULT 'Customer',
    status TEXT NOT NULL DEFAULT 'scheduled',
    scheduled_date DATE NOT NULL DEFAULT CURRENT_DATE,
    promised_at TIMESTAMP NOT NULL,
    duration_minutes INTEGER NOT NULL DEFAULT 90
);

CREATE TABLE IF NOT EXISTS job_parts (
    id SERIAL PRIMARY KEY,
    job_type TEXT NOT NULL,
    part_category TEXT NOT NULL,
    qty INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS parts (
    part_no TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    make TEXT NOT NULL,
    model TEXT NOT NULL,
    year_from INTEGER NOT NULL,
    year_to INTEGER NOT NULL,
    engine TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stock (
    store_id INTEGER NOT NULL REFERENCES stores(id),
    part_no TEXT NOT NULL REFERENCES parts(part_no),
    qty INTEGER NOT NULL DEFAULT 0,
    reserved INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (store_id, part_no)
);

CREATE TABLE IF NOT EXISTS suppliers (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    part_no TEXT NOT NULL REFERENCES parts(part_no),
    price DOUBLE PRECISION NOT NULL,
    delivery_cost DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    eta_hours DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS reservations (
    id SERIAL PRIMARY KEY,
    ro_id INTEGER NOT NULL REFERENCES repair_orders(id),
    part_no TEXT NOT NULL REFERENCES parts(part_no),
    source TEXT NOT NULL,
    order_key TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'reserved',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS plans (
    id SERIAL PRIMARY KEY,
    ro_id INTEGER NOT NULL REFERENCES repair_orders(id),
    options JSONB NOT NULL DEFAULT '[]'::jsonb,
    chosen_option JSONB,
    status TEXT NOT NULL DEFAULT 'proposed',
    schedule JSONB,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS audit_log (
    id SERIAL PRIMARY KEY,
    time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    input JSONB,
    reason TEXT
);

CREATE TABLE IF NOT EXISTS stalls (
    id SERIAL PRIMARY KEY,
    ro_id INTEGER NOT NULL REFERENCES repair_orders(id),
    note TEXT NOT NULL DEFAULT '',
    missing JSONB NOT NULL DEFAULT '[]'::jsonb,
    held JSONB NOT NULL DEFAULT '[]'::jsonb,
    read_by TEXT NOT NULL DEFAULT 'AI',
    confidence DOUBLE PRECISION,
    note_category TEXT,
    notes JSONB,
    status TEXT NOT NULL DEFAULT 'open',
    flagged_at TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS app_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schedules (
    id SERIAL PRIMARY KEY,
    store_id INTEGER NOT NULL REFERENCES stores(id),
    reason TEXT NOT NULL,
    schedule JSONB NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS alternatives (
    id SERIAL PRIMARY KEY,
    part_no TEXT NOT NULL REFERENCES parts(part_no),
    alt_part_no TEXT NOT NULL REFERENCES parts(part_no),
    approved BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS messages (
    id SERIAL PRIMARY KEY,
    ro_id INTEGER NOT NULL REFERENCES repair_orders(id),
    text TEXT NOT NULL,
    sent_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS night_warnings (
    id SERIAL PRIMARY KEY,
    check_date DATE NOT NULL,
    ro_id INTEGER NOT NULL REFERENCES repair_orders(id),
    vin TEXT NOT NULL,
    job_type TEXT NOT NULL,
    missing_parts JSONB NOT NULL DEFAULT '[]'::jsonb,
    held_parts JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
