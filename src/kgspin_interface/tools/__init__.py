"""kgspin-interface CLI tools.

The single tool today is :mod:`audit_bundle`, a small
helper that loads an on-disk bundle.json and reports any out-of-range
tunings against the typed Bundle schema. Run via:

    python -m kgspin_interface.tools.audit_bundle path/to/bundle.json
"""
