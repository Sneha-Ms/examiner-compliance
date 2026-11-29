"""Metadata-driven control engine (ADR-004).

- rules.py   read config/control_rules.yml, render SQL templates (whitelisted parameters)
- logic.py   pure Python: aggregation, test status, exception IDs, issue links, evidence
- engine.py  Spark: run the SQL, call logic.py, write the Gold tables
"""
