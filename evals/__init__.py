"""Kural evals (`make eval`): injection suite, drift fuzzer, dialect set, latency and
leak scan. Each suite returns a ``SuiteResult``; ``python -m evals`` runs them, prints a
summary, optionally records them in ``eval_runs`` and rewrites the results block of
``docs/evals.md``. Offline by default: fake voice/LLM providers, the local practice site
and fixtures only. Live sites are never contacted."""
