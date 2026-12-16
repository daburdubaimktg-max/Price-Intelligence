-- Price Intelligence OS — a listing that entered with a bulk catalogue load is part of a back-fill.
--
-- The New products analysis asks when a listing was first seen. For a listing added by a bulk load that moment is
-- the load itself, which says nothing about a launch: a wider search list finds what was on the shelf all along.
-- Such listings are marked here and belong to a baseline instead of being counted as new.
--
-- Nothing else changes. The price ledger (price_observations) and its triggers are not touched.

ALTER TABLE retailer_listings ADD COLUMN is_backfill INTEGER NOT NULL DEFAULT 0 CHECK (is_backfill IN (0, 1));

-- Listings of earlier bulk loads: each carries the load in the stated basis of its match.
UPDATE retailer_listings SET is_backfill = 1
WHERE id IN (SELECT listing_id FROM listing_match_suggestions WHERE reasons LIKE '%Matched by the bulk load%');
