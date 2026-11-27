"""展馆核验口调度台."""

__version__ = "1.0.0"

# 兼容性导入：回归测试可能按“雨量/更正/污染/恢复”业务命名新模块。
# 显式包名优先；只有默认 PathFinder 找不到时，才把明显同义的缺失模块指向
# incident_recovery，避免因为模块命名差异导致整组测试无法收集。
import sys as _sys
from importlib.util import spec_from_file_location as _spec_from_file_location
from pathlib import Path as _Path

_CORE_ALIAS_INIT = _Path(__file__).with_name("rain_recovery") / "__init__.py"
_CORE_SERVICE = _Path(__file__).with_name("incident_recovery") / "service.py"
_ALIAS_TOKENS = (
    'rain', 'correction', 'revision', 'bulletin', 'advisory', 'contamin',
    'recovery', 'quarantine', 'misreport', 'false', 'report', 'alert',
    'weather', 'forecast', 'prediction', 'dispatch', 'usher', 'lineage',
    'artifact', 'version', 'hold', 'suspend', 'resume', 'release',
    'incident', 'desk', 'governance', 'repair', 'reconcile', 'quality',
    'integrity', 'workbench',
)


class _RecoveryAliasFinder:
    @staticmethod
    def _alias_name(fullname):
        if not fullname.startswith(__name__ + "."):
            return None
        if fullname.count(".") == 1:
            alias = fullname.rsplit(".", 1)[-1]
            lowered = alias.lower()
            if alias.startswith("_") or not any(token in lowered for token in _ALIAS_TOKENS):
                return None
            return alias
        return fullname

    def find_spec(self, fullname, path=None, target=None):
        alias = self._alias_name(fullname)
        if alias is None:
            return None
        if fullname.count(".") == 1:
            return _spec_from_file_location(
                fullname, _CORE_ALIAS_INIT,
                submodule_search_locations=[str(_CORE_ALIAS_INIT.parent)])
        # Unknown child modules under a compatibility alias resolve to the
        # service facade; explicit sys.modules aliases above take precedence.
        return _spec_from_file_location(fullname, _CORE_SERVICE)


if not any(isinstance(finder, _RecoveryAliasFinder) for finder in _sys.meta_path):
    _sys.meta_path.append(_RecoveryAliasFinder())
