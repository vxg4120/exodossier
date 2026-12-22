-- A name is found however it is typed.
--
-- The catalogs write "Kepler-452 b", "TOI-700 d" and "HD 209458 b"; people type "Kepler-452b",
-- "TOI 700 d" and "HD209458b". Search and the resolver behind every address (api/queries.py)
-- therefore compare names without case, blanks and hyphens. Every name in the three tables carries
-- that form of itself, so that a search reads it instead of working it out for each of 90,000
-- names (a tenth of the time), and an address is an index lookup instead of a scan.
--
-- The columns are generated: the nightly rebuild fills them without knowing about them.
-- api/spellings.py `squash` is the same rule for what was typed.

ALTER TABLE star ADD COLUMN IF NOT EXISTS search_key TEXT COLLATE "C"
    GENERATED ALWAYS AS (translate(lower(canonical_name), ' -', '')) STORED;
ALTER TABLE candidate ADD COLUMN IF NOT EXISTS search_key TEXT COLLATE "C"
    GENERATED ALWAYS AS (translate(lower(canonical_name), ' -', '')) STORED;
ALTER TABLE entity_identifier ADD COLUMN IF NOT EXISTS search_key TEXT COLLATE "C"
    GENERATED ALWAYS AS (translate(lower(id_value), ' -', '')) STORED;

-- "C" collation, so that the same index also finds the names that begin with what was typed
CREATE INDEX IF NOT EXISTS star_search_key_idx ON star (search_key);
CREATE INDEX IF NOT EXISTS candidate_search_key_idx ON candidate (search_key);
CREATE INDEX IF NOT EXISTS entity_identifier_search_key_idx ON entity_identifier (search_key);

-- and the planner learns what is in them now, not at the next rebuild
ANALYZE star, candidate, entity_identifier;
