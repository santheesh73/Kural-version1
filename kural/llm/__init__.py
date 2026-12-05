"""LLM provider adapters (network I/O). Kept OUT of ``kural.planner`` so the planner
stays a pure function; an adapter is injected into ``LLMPlanner`` at startup."""
