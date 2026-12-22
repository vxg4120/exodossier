-- How a planet was found, what kind of number each claim is, and what the Nancy Grace Roman Space
-- Telescope has imaged.
--
-- The graph was built around transits: a period, a depth, a radius, a host with a TIC number. A
-- planet found by microlensing has none of those. It has a mass, a separation and a distance, and
-- its host has no TIC. Roman's bulge survey (from 2027) will find planets both ways, so the graph
-- needs the columns those planets arrive on before they arrive.

-- 1. Discovery facts, mass, orbit size, stellar mass and distance from the Archive's two planet
--    tables. The limit flags and the per-value references stay in `extra` (the raw row, verbatim),
--    where identity/assertions.py reads them.
ALTER TABLE raw_ps
    ADD COLUMN discovery_method   TEXT,
    ADD COLUMN disc_year          INT,
    ADD COLUMN planet_mass_me     NUMERIC,     -- best mass available; mass_provenance says which
    ADD COLUMN mass_provenance    TEXT,        -- Mass | Msini | Msin(i)/sin(i) | M-R relationship
    ADD COLUMN semi_major_axis_au NUMERIC,
    ADD COLUMN mstar_msun         NUMERIC,
    ADD COLUMN distance_pc        NUMERIC;
ALTER TABLE raw_pscomppars
    ADD COLUMN discovery_method   TEXT,
    ADD COLUMN disc_year          INT,
    ADD COLUMN planet_mass_me     NUMERIC,
    ADD COLUMN mass_provenance    TEXT,
    ADD COLUMN semi_major_axis_au NUMERIC,
    ADD COLUMN mstar_msun         NUMERIC,
    ADD COLUMN distance_pc        NUMERIC;

-- 2. What kind of number a claim is. NULL is a plain value. The others are not measurements of the
--    attribute and never count towards a disagreement:
--      calculated   the Archive filled it in from another quantity (a radius from the mass, or a
--                   mass from the radius, through a mass-radius relation)
--      upper_limit  the publication says "less than this"
--      lower_limit  the publication says "more than this"
--      msini        a minimum mass: the true mass is this or more, depending on the orbit's tilt
ALTER TABLE source_assertion
    ADD COLUMN qualifier TEXT
        CHECK (qualifier IN ('calculated', 'upper_limit', 'lower_limit', 'msini'));

-- 3. The resolved row carries the same, so a list that shows a radius can say it was estimated.
--    `qualifiers` holds only the attributes whose winning claim has one:
--    {"planet_radius_re": "calculated"}.
ALTER TABLE candidate
    ADD COLUMN planet_mass_me     NUMERIC,
    ADD COLUMN semi_major_axis_au NUMERIC,
    ADD COLUMN discovery_method   TEXT,
    ADD COLUMN disc_year          INT,
    ADD COLUMN disc_facility      TEXT,
    ADD COLUMN qualifiers         JSONB NOT NULL DEFAULT '{}';
ALTER TABLE star
    ADD COLUMN mstar_msun         NUMERIC,
    ADD COLUMN distance_pc        NUMERIC,
    ADD COLUMN qualifiers         JSONB NOT NULL DEFAULT '{}';

-- The planner knows nothing about a new column until its table is analyzed, and guessed that one
-- claim in two hundred has no qualifier, when all of them have none: until the next rebuild (which
-- analyzes what it writes) the list of temperatures in dispute took 14 seconds, not half a second.
ANALYZE star, candidate, source_assertion;

-- 4. Roman's public imaging, as MAST (the Mikulski Archive for Space Telescopes) lists it.
--    These tables are filled a little at a time and are never rebuilt, so they are not raw_*
--    snapshots (scripts/prune_snapshots.py) and nothing in them points at the graph, which is
--    renumbered every night.

-- One telescope pointing on one day. Exposures repeated at the same pointing share it, so their
-- detector outlines are stored once.
CREATE TABLE roman_pointing (
    pointing_id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pointing_key     TEXT NOT NULL UNIQUE,   -- position to 2 arcsec, angle to 0.1 deg, UTC date
    ra_deg           DOUBLE PRECISION NOT NULL,   -- centre of detector WFI01
    dec_deg          DOUBLE PRECISION NOT NULL,
    exemplar         TEXT,                   -- the exposure whose outlines stand for the pointing
    outlined_from    TIMESTAMPTZ             -- that exposure's file date; NULL until they are read
);

-- One row per Wide Field Instrument imaging exposure.
CREATE TABLE roman_exposure (
    exposure_name    TEXT PRIMARY KEY,       -- r<visit>_<exposure>, the stem of MAST's file names
    visit_id         TEXT NOT NULL,
    program          INT NOT NULL,
    program_title    TEXT,
    program_category TEXT,                   -- COM commissioning | CCS core community survey | ...
    filter           TEXT NOT NULL,          -- F062 ... F213, and the wide F146
    started_at       TIMESTAMPTZ NOT NULL,
    exposure_s       NUMERIC,
    calibrated       BOOLEAN NOT NULL,       -- a calibrated image exists, not only the raw ramps
    access           TEXT NOT NULL,          -- PUBLIC, RESTRICTED or PENDING
    file_date        TIMESTAMPTZ NOT NULL,   -- when MAST's file was made; reprocessing moves it
    pointing_id      BIGINT NOT NULL REFERENCES roman_pointing,
    ingest_run_id    BIGINT NOT NULL REFERENCES ingest_run
);
CREATE INDEX ON roman_exposure (pointing_id);
CREATE INDEX ON roman_exposure (file_date);

-- Where each of the 18 detectors fell on the sky, as MAST publishes it: four corners,
-- {ra1, dec1, ra2, dec2, ra3, dec3, ra4, dec4}. Read only for pointings near a catalogued star.
CREATE TABLE roman_footprint (
    pointing_id      BIGINT NOT NULL REFERENCES roman_pointing ON DELETE CASCADE,
    detector         SMALLINT NOT NULL,      -- 1 to 18 (WFI01 ... WFI18)
    corners          DOUBLE PRECISION[] NOT NULL CHECK (cardinality(corners) = 8),
    PRIMARY KEY (pointing_id, detector)
);

-- Which catalogued stars fall inside public, calibrated Roman exposures. Derived: identity/roman.py
-- refills it at the end of every graph rebuild. The reference to star is deliberate: the rebuild
-- truncates star with CASCADE, and a row left behind would name a different star.
CREATE TABLE star_roman (
    star_id          BIGINT PRIMARY KEY REFERENCES star ON DELETE CASCADE,
    n_exposures      INT NOT NULL,
    first_at         TIMESTAMPTZ NOT NULL,
    last_at          TIMESTAMPTZ NOT NULL,
    exposure_s       NUMERIC,
    filters          TEXT[] NOT NULL,
    programs         JSONB NOT NULL,         -- [{program, title, n, first_at, last_at, filters}]
    pointing_ids     BIGINT[] NOT NULL,      -- with the next column, one entry per pointing:
    detectors        SMALLINT[] NOT NULL,    -- the detector the star falls on in that pointing
    CHECK (cardinality(pointing_ids) = cardinality(detectors))
);
CREATE INDEX ON star_roman (n_exposures DESC);
