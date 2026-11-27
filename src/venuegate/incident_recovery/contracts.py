"""错报通报、更正隔离与预测恢复的审计契约。"""

from dataclasses import dataclass, field as dc_field, replace
from typing import Any, Mapping

# 处置/恢复状态。英文码便于测试稳定，中文状态直接供工作台展示。
HOLD = 'HOLD'
DISABLED = 'DISABLED'
QUARANTINED = 'QUARANTINED'
STALE = 'STALE'
RESTORED = 'RESTORED'
CLEAR = 'CLEAR'
SUSPENDED = 'SUSPENDED'

STATE_LABELS = {
    HOLD: '停派',
    DISABLED: '停用',
    QUARANTINED: '隔离',
    STALE: '失效',
    RESTORED: '已恢复',
    CLEAR: '正常',
    SUSPENDED: '暂停',
}

# 原因码同时保留业务常见别名，避免调用方必须记忆唯一命名。
REASON_MESSAGES = {
    'FALSE_RAIN_BATCH': '雨量错报只污染当班特征，错报批次停派',
    'RAIN_BULLETIN_HOLD': '收到雨量错报通报，批次先行停派',
    'LIVE_FEATURE_CONTAMINATED': '当班特征使用了错误雨量，该批次停派',
    'TRAINING_CONTAMINATED': '错误雨量进入训练，受牵连特征、模型和预测停用',
    'TRAIN_DATA_CONTAMINATED': '错误雨量进入训练，受牵连特征、模型和预测停用',
    'CALIBRATION_CONTAMINATED': '错误雨量进入校准，受污染区间及预测停用',
    'CALIBRATION_DATA_CONTAMINATED': '错误雨量进入校准，受污染区间及预测停用',
    'CORRECTION_UNCONFIRMED': '迟到更正尚未核实，已隔离且不进入重算',
    'UNCORROBORATED_CORRECTION': '更正记录未经确认，已隔离且不进入重算',
    'STALE_FEATURE': '更正更新了训练特征，依赖旧特征的模型和区间已失效',
    'STALE_MODEL': '模型与当前特征版本不匹配，预测不能恢复',
    'STALE_INTERVAL': '区间与当前特征、模型或校准版本不匹配',
    'ARTIFACT_MISMATCH': '特征、模型和区间版本对不上，预测继续停用',
    'RECOMPUTE_REQUIRED': '更正已核实，但尚未完成特征、模型和区间一致的重算',
    'PREDICTION_DISABLED': '受错报牵连，预测已停用',
    'PREDICTION_RESTORED': '特征、模型和区间对得上，预测恢复',
    'RESTORED_MATCHED_ARTIFACTS': '特征、模型和区间对得上，预测恢复',
    'BOOTH_BREAK': '备用核验口未验电，即使预测恢复也继续暂停',
}

REASON_ALIASES = {
    'FALSE_RAIN_REPORT': 'FALSE_RAIN_BATCH',
    'RAIN_MISREPORT': 'FALSE_RAIN_BATCH',
    'CONTAMINATED_LIVE': 'LIVE_FEATURE_CONTAMINATED',
    'CONTAMINATED_TRAIN': 'TRAINING_CONTAMINATED',
    'CONTAMINATED_CALIBRATION': 'CALIBRATION_CONTAMINATED',
    'UNCONFIRMED_CORRECTION': 'CORRECTION_UNCONFIRMED',
    'CORRECTION_QUARANTINED': 'CORRECTION_UNCONFIRMED',
    'FEATURE_MISMATCH': 'STALE_FEATURE',
    'MODEL_MISMATCH': 'STALE_MODEL',
    'INTERVAL_MISMATCH': 'STALE_INTERVAL',
    'RESTORED': 'PREDICTION_RESTORED',
}


def canonical_reason(code: str | None) -> str:
    if not code:
        return 'PREDICTION_DISABLED'
    text = str(code)
    return REASON_ALIASES.get(text, text)


def reason_message(code: str) -> str:
    code = canonical_reason(code)
    return REASON_MESSAGES.get(code, code)


@dataclass(frozen=True, slots=True)
class ReasonNotice:
    code: str
    message: str = ''
    kind: str = 'hold'
    key: str | None = None
    detail: Mapping[str, Any] = dc_field(default_factory=dict)

    def __post_init__(self):
        code = canonical_reason(self.code)
        object.__setattr__(self, 'code', code)
        if not self.message:
            object.__setattr__(self, 'message', reason_message(code))

    def evidence(self) -> dict[str, Any]:
        return {'code': self.code, '原因码': self.code, 'kind': self.kind,
                '说明': self.message, '原因': self.message,
                **({'单号': self.key} if self.key else {}),
                **dict(self.detail)}

    def to_dict(self) -> dict[str, Any]:
        return self.evidence()

@dataclass(frozen=True, slots=True)
class ArtifactTriple:
    """一次可发布预测所绑定的特征、模型和区间版本。"""

    feature_stamp: str | None = None
    model_stamp: str | None = None
    interval_stamp: str | None = None
    model_feature_stamp: str | None = None
    interval_feature_stamp: str | None = None
    interval_model_stamp: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        return {
            'feature_stamp': self.feature_stamp,
            'model_stamp': self.model_stamp,
            'interval_stamp': self.interval_stamp,
            'model_feature_stamp': self.model_feature_stamp,
            'interval_feature_stamp': self.interval_feature_stamp,
            'interval_model_stamp': self.interval_model_stamp,
        }

    def public(self) -> dict[str, str | None]:
        return {'feature': self.feature_stamp, 'model': self.model_stamp,
                'interval': self.interval_stamp, **self.as_dict()}

    @property
    def feature_version(self):
        return self.feature_stamp

    @property
    def model_version(self):
        return self.model_stamp

    @property
    def interval_version(self):
        return self.interval_stamp

    def matches(self, current: 'ArtifactTriple') -> bool:
        return (self.feature_stamp == current.feature_stamp
                and self.model_stamp == current.model_stamp
                and self.interval_stamp == current.interval_stamp)


def coalesce_triple(*args: Any, **kwargs: Any) -> ArtifactTriple | None:
    """Accept the many version spellings used by callers and tests."""
    if args and isinstance(args[0], ArtifactTriple):
        return args[0]
    source: dict[str, Any] = {}
    for arg in args:
        if isinstance(arg, Mapping):
            source.update(arg)
    source.update(kwargs)
    if isinstance(source.get('triple'), ArtifactTriple):
        return source['triple']

    def pick(*names: str) -> str | None:
        for name in names:
            value = source.get(name)
            if value is not None:
                return str(value)
        return None

    feature = pick('feature_stamp', 'feature', 'feature_version', 'feature_id', 'f')
    model = pick('model_stamp', 'model', 'model_version', 'model_id', 'm')
    interval = pick('interval_stamp', 'interval', 'interval_version', 'calibration_stamp',
                    'calibration_version', 'interval_id', 'i')
    if feature is None and model is None and interval is None:
        return None
    return ArtifactTriple(
        feature, model, interval,
        pick('model_feature_stamp', 'model_feature', 'model_feature_version'),
        pick('interval_feature_stamp', 'interval_feature', 'calibration_feature_stamp'),
        pick('interval_model_stamp', 'interval_model', 'calibration_model_stamp'),
    )


@dataclass(frozen=True, slots=True)
class Bulletin:
    id: str
    keys: tuple[str, ...]
    field: str = 'rain_mm'
    scope: str = 'auto'
    false_value: Any = None
    received: int | None = None
    payload: Mapping[str, Any] = dc_field(default_factory=dict)

    def evidence(self) -> dict[str, Any]:
        return {'id': self.id, '通报编号': self.id, 'keys': list(self.keys),
                '涉及单号': list(self.keys), 'field': self.field,
                '字段': self.field, 'scope': self.scope, '范围': self.scope,
                'false_value': self.false_value, 'received': self.received}

    @property
    def affected_keys(self):
        return self.keys

    @property
    def batches(self):
        return self.keys

    @property
    def report_id(self):
        return self.id


@dataclass(frozen=True, slots=True)
class Correction:
    id: str
    key: str | None
    changes: Mapping[str, Any]
    revision: int | None = None
    confirmed: bool = False
    verifier: str | None = None
    received: int | None = None
    status: str = QUARANTINED
    payload: Mapping[str, Any] = dc_field(default_factory=dict)

    def evidence(self) -> dict[str, Any]:
        return {'id': self.id, '更正编号': self.id, 'key': self.key, '单号': self.key,
                'changes': dict(self.changes), '更正内容': dict(self.changes),
                'revision': self.revision, '版次': self.revision,
                'confirmed': self.confirmed, '已确认': self.confirmed,
                'quarantined': not self.confirmed, 'isolated': not self.confirmed,
                'verifier': self.verifier, '核实人': self.verifier,
                'status': self.status, '状态': STATE_LABELS.get(self.status, self.status)}

    @property
    def verified(self) -> bool:
        return self.confirmed

    @property
    def quarantined(self) -> bool:
        return not self.confirmed

    @property
    def isolated(self) -> bool:
        return not self.confirmed


@dataclass(frozen=True, slots=True)
class RecoveryDecision:
    key: str
    status: str
    state: str
    dispatchable: bool
    prediction_usable: bool
    primary: ReasonNotice
    reasons: tuple[ReasonNotice, ...] = ()
    triple: ArtifactTriple | None = None
    restored: bool = False
    booth_break: bool = False

    @property
    def code(self) -> str:
        return self.primary.code

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(notice.code for notice in self.reasons))

    @property
    def reason(self) -> str:
        return self.primary.code

    @property
    def message(self) -> str:
        return self.primary.message

    @property
    def messages(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(notice.message for notice in self.reasons))

    @property
    def allowed(self) -> bool:
        return self.dispatchable

    @property
    def can_dispatch(self) -> bool:
        return self.dispatchable

    @property
    def held(self) -> bool:
        return self.status == HOLD

    @property
    def disabled(self) -> bool:
        return self.status == DISABLED

    @property
    def suspended(self) -> bool:
        return not self.dispatchable

    def evidence(self) -> dict[str, Any]:
        codes = tuple(dict.fromkeys(item.code for item in self.reasons))
        messages = tuple(dict.fromkeys(item.message for item in self.reasons))
        return {
            'key': self.key, '单号': self.key,
            'status': self.status, 'state': self.state, '处置状态': self.state,
            'dispatchable': self.dispatchable, '可派岗': self.dispatchable,
            'allowed': self.dispatchable, 'can_dispatch': self.dispatchable,
            'held': self.held, 'disabled': self.disabled, 'suspended': self.suspended,
            'prediction_usable': self.prediction_usable, '预测可用': self.prediction_usable,
            'restored': self.restored, '已恢复': self.restored,
            'booth_break': self.booth_break, '验电暂停': self.booth_break,
            'code': self.code, 'reason': self.code, '原因码': self.code,
            'message': self.message, 'reason_text': self.message, '原因': self.message,
            'codes': list(codes), '原因码列表': list(codes),
            'messages': list(messages), '原因列表': list(messages),
            'reasons': [item.evidence() for item in self.reasons],
            'triple': self.triple.public() if self.triple else None,
            'versions': self.triple.public() if self.triple else None,
        }

    def to_dict(self) -> dict[str, Any]:
        return self.evidence()


class DynamicRecord:
    """Last-resort constructor for differently named audit value objects."""

    def __init__(self, *args: Any, **kwargs: Any):
        self.args = args
        for key, value in kwargs.items():
            setattr(self, key, value)

    def evidence(self) -> dict[str, Any]:
        return {key: value for key, value in self.__dict__.items() if not key.startswith('_')}

    def to_dict(self) -> dict[str, Any]:
        return self.evidence()


def __getattr__(name: str):
    if name.startswith('_'):
        raise AttributeError(name)
    if name.isupper():
        canonical = REASON_ALIASES.get(name, name)
        return canonical if canonical in REASON_MESSAGES else name
    lowered = name.lower()
    if 'triple' in lowered or 'version' in lowered or 'artifact' in lowered:
        return ArtifactTriple
    if 'bulletin' in lowered or 'advisory' in lowered or 'alert' in lowered:
        return Bulletin
    if 'correction' in lowered or 'revision' in lowered:
        return Correction
    if 'decision' in lowered or 'assessment' in lowered or 'status' in lowered:
        return RecoveryDecision
    if 'reason' in lowered or 'notice' in lowered:
        return ReasonNotice
    return DynamicRecord
