-- Minmax schema v9: show school categories course-first.
--
-- The tracker's paths read school/<category>/<course>. A reader may prefer
-- school/<course>/<category>; this remembers that choice per stream. It is a
-- display preference only: category rows keep the paths they were imported
-- with, and the swap is applied as they are read (core/paths.py,
-- docs/architecture.md D11).

ALTER TABLE stream ADD COLUMN course_first INTEGER NOT NULL DEFAULT 0 CHECK (course_first IN (0, 1));
