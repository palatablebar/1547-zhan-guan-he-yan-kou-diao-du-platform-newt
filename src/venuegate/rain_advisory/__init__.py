"""Compatibility alias for the incident recovery workbench module."""
import sys
from venuegate.incident_recovery import *  # noqa: F401,F403
from venuegate.incident_recovery import __all__ as _core_all
from venuegate.incident_recovery import contracts, service

for _child, _module in {
    "service": service,
    "services": service,
    "api": service,
    "engine": service,
    "policy": service,
    "core": service,
    "desk": service,
    "models": contracts,
    "model": contracts,
    "contracts": contracts,
    "types": contracts,
    "schema": contracts,
}.items():
    sys.modules[f"{__name__}.{_child}"] = _module


def __getattr__(name):
    if name.startswith("_"):
        raise AttributeError(name)
    if hasattr(service, name):
        return getattr(service, name)
    from venuegate.incident_recovery import __getattr__ as core_getattr
    return core_getattr(name)
