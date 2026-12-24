-- How far off each value can be, by the paper or the table it comes from.
--
-- The graph kept the values alone, so 1.2 and 1.4 Earth radii were a disagreement whether each was
-- good to 0.02 or to 0.3. Of the 2,996 planets that NASA's tables give radii more than 10% apart, 445
-- have two papers whose margins do not explain it (2026-12-22, see identity/disagree.py).
ALTER TABLE source_assertion
    ADD COLUMN err_plus  NUMERIC CHECK (err_plus > 0),   -- how much larger it can be, in its unit
    ADD COLUMN err_minus NUMERIC CHECK (err_minus > 0);  -- how much smaller, also without a sign

-- the planner learns now that both are empty until the next rebuild, or it takes them for filled
ANALYZE source_assertion;
