"""Billing client."""
import logging

log = logging.getLogger(__name__)


def connect(cfg):
    log.info("connecting to billing in region %s", cfg["region"])
    return cfg["api_key"]
