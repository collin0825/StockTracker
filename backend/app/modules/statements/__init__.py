"""Credit-card statements as PDF or photo: read, compared with their own sum, shown, and imported only after a confirmation.

A PDF or a picture is held in memory while it is read, and nowhere else: not on disk, not in the database, not in a log.
Whatever is confirmed goes through the import of statements that CSV files use (ledger/reconcile.py).
"""
