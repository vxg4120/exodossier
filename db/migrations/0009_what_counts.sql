-- NASA's planet tables, read more closely: two words of theirs get their own meaning, and the graph
-- can ask which other stars sit on the same spot of sky.

-- 1. NASA marks 59 planets as controversial (pl_controv_flag, on every row of the planet in both
--    tables): it lists them as planets, and papers have questioned them. That is neither the TESS
--    working group's "ambiguous planet candidate" nor a plain confirmation, so it is a verdict of
--    its own.
-- 2. ps labels the rows it copies from a KOI table 'Kepler Project Candidate (q1_q12_koi)' and so
--    on. 0004 mapped the words without the table's name, which never occur, so 15,922 claims had no
--    canonical value and the page counted them under the planet's other label.
INSERT INTO disposition_mapping (source, source_value, canonical_disposition, notes) VALUES
    ('ps',         'CONTROVERSIAL', 'CONTROVERSIAL', 'pl_controv_flag = 1: a listed planet that papers have questioned'),
    ('pscomppars', 'CONTROVERSIAL', 'CONTROVERSIAL', 'pl_controv_flag = 1: a listed planet that papers have questioned'),
    ('ps', 'Kepler Project Candidate (q1_q8_koi)',          'CANDIDATE', 'Copied from the Q1-Q8 KOI table (replaced)'),
    ('ps', 'Kepler Project Candidate (q1_q12_koi)',         'CANDIDATE', 'Copied from the Q1-Q12 KOI table (replaced)'),
    ('ps', 'Kepler Project Candidate (q1_q16_koi)',         'CANDIDATE', 'Copied from the Q1-Q16 KOI table (replaced)'),
    ('ps', 'Kepler Project Candidate (q1_q17_dr24_koi)',    'CANDIDATE', 'Copied from the DR24 KOI table (replaced)'),
    ('ps', 'Kepler Project Candidate (q1_q17_dr25_koi)',    'CANDIDATE', 'Copied from the DR25 KOI table'),
    ('ps', 'Kepler Project Candidate (q1_q17_dr25_sup_koi)','CANDIDATE', 'Copied from the DR25 supplemental KOI table')
ON CONFLICT (source, source_value)
DO UPDATE SET canonical_disposition = EXCLUDED.canonical_disposition, notes = EXCLUDED.notes;

-- 3. A page asks which stars lie within two arcseconds of its own (the same signal listed under two
--    TIC numbers); this finds them without reading the whole table.
CREATE INDEX IF NOT EXISTS star_dec_deg_idx ON star (dec_deg);
