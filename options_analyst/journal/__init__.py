"""Trading Journal: a record of the owner's own option trades, split into pods
(groups of trades run with their own rules and balance), with one Excel
workbook per pod and a master workbook across all pods.

The database is the source of truth. The Excel files are rebuilt from it
every time a trade is added, closed, edited or removed, so editing a
workbook by hand does not change the journal.
"""
from .book import Journal, JournalError  # noqa: F401
