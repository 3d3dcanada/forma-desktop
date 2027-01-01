"""GaryCAD's tools for agents, over MCP."""

from forma_cad.cadgen_privacy import enforce_privacy as _enforce_privacy  # its package reads the old settings first

from .place import settle as _settle

_settle()       # before anything reads the data folder
_enforce_privacy()
del _enforce_privacy, _settle
