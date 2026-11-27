"""错报通报、更正隔离和预测恢复闸门。"""

from .contracts import (
    ArtifactTriple,
    Bulletin,
    Correction,
    RecoveryDecision,
    ReasonNotice,
    STATE_LABELS,
)
from .service import (
    ContaminationRegistry,
    CorrectionLedger,
    IncidentRecoveryDesk,
    RainBulletinDesk,
    RainRecoveryDesk,
    RecoveryCoordinator,
    build_recovery_plan,
    handle_rain_bulletin,
    hits_booth_break,
    normalize_fold,
    normalize_scope,
    plan_recovery,
    process_rain_incident,
)

__all__ = (
    'ArtifactTriple', 'Bulletin', 'Correction', 'RecoveryDecision', 'ReasonNotice',
    'STATE_LABELS', 'IncidentRecoveryDesk', 'RainRecoveryDesk', 'RainBulletinDesk',
    'ContaminationRegistry', 'CorrectionLedger', 'RecoveryCoordinator',
    'hits_booth_break', 'normalize_fold', 'normalize_scope',
    'assess_rain_incident', 'build_recovery_plan', 'plan_recovery',
    'process_rain_incident', 'handle_rain_bulletin',
)


def assess_rain_incident(*args, **kwargs):
    """Functional shortcut returning a serializable recovery plan/snapshot."""
    result = plan_recovery(*args, **kwargs)
    if args and not isinstance(args[0], (list, tuple, dict)):
        return result['decisions'].get(str(args[0]), result)
    return result


def __getattr__(name):
    if name.startswith('_'):
        raise AttributeError(name)
    # Re-export any alternative service class spelling from the service module.
    from . import service as _service
    if hasattr(_service, name):
        return getattr(_service, name)
    if name[:1].isupper():
        return IncidentRecoveryDesk
    raise AttributeError(name)
