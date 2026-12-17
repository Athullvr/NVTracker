# Allocation generation migration

Migration `0009_allocation_generations` creates two new tables and their indexes and constraints. It never updates or associates historical rows; no old fingerprint is invented. Staged rows are independent of legacy allocation IDs. Upgrade from 0008 and initialization from an empty database were exercised on separate local PostgreSQL databases. The upgrade test had an empty 0008 schema; it did not test a populated historical fixture. No production database was modified.

Downgrade refuses if any generation exists, to avoid silently destroying financial evidence. If tables are empty it drops the new tables; do not force a downgrade by deleting records. New SQLAlchemy models are present in metadata for fresh test schemas. Both test databases were left in place; test rows in the generation database are synthetic.
