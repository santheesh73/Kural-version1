"""v2 document reader (docs/document-reader.md).

Documents are untrusted input. Their text only ever leaves this package as typed,
grounded fields (amounts, dates, ids, a pass/fail result) with the page and position
they came from; the explanation is built from templates over those fields. Nothing in a
document can start a run, create a reminder or contact anyone.
"""
