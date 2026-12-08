"""Audit trail. Events carry ids only (see the security policy in CLAUDE.md)."""
import json
import logging

log = logging.getLogger("market.audit")


def record(event: str, **fields) -> None:
    log.info("%s %s", event, json.dumps(fields, sort_keys=True))
