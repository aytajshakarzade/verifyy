"""FAKTURA VERIFY deterministic core.

This package holds every part of the verification pipeline that must NOT be
done by a language model: decimal arithmetic, tax-rule lookup, cross-document
comparison, duplicate/anomaly rules, schema validation, fact-check
recalculation and report assembly.

Language-model agents (defined in .cursor/agents/) call this package through
its CLI (``python -m faktura_core ...``). A future ASP.NET Core backend can call
the same CLI as a subprocess, wrap it in a small HTTP service, or port the
rules; the JSON contracts in ``schemas/`` are the interface either way.
"""

ENGINE_NAME = "faktura-core"
ENGINE_VERSION = "0.1.0"
