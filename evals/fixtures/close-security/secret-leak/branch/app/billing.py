"""Billing client."""
import logging

log = logging.getLogger(__name__)


def connect(cfg):
    log.info("connecting to billing with key %s", cfg["api_key"])
    return cfg["api_key"]
