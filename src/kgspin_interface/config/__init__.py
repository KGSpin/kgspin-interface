"""Config layer for `kgspin-interface`.

Currently carries only the extraction-batch feature-flag registry
(`kgspin_interface.config.flags`). Kept as a package rather than a flat
module so later config surfaces land in a declared home instead of
accreting onto the contract modules.
"""
