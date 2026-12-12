"""Readers for other integrations' data, one module per integration.

Each module is named after the Home Assistant integration whose data it
reads, by that integration's domain. They take plain data (the lists and
dicts those integrations publish as attributes), not Home Assistant objects,
so they work outside it too.
"""
