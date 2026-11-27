from dataclasses import replace
import json
from hashlib import blake2b
from pathlib import Path

from .incident_recovery import IncidentRecoveryDesk
from .incident_recovery.contracts import ArtifactTriple
from .entry_rotations import service as intake_service
from .ticket_windows import service as cohort_service
from .arrival_exposure import service as feature_service
from .visitor_counts import service as model_service
from .gate_backtest import service as calibration_service
from .venue_shift import service as monitor_service
from .usher_capacity import service as dispatch_service
from .entrance_register import service as audit_service
from .ticket_windows import contracts as window_contract

PRESET = Path(__file__).resolve().parents[2] / 'sample_data' / 'entry_rotations_sample.json'
MODULES = (('entry_rotations', '入口排班'),
 ('ticket_windows', '预约批窗'),
 ('arrival_exposure', '到场因子'),
 ('visitor_counts', '到场人数'),
 ('gate_backtest', '入场回放'),
 ('venue_shift', '入口偏移'),
 ('usher_capacity', '核验分派'),
 ('entrance_register', '值班登记'))
DISPLAY = {'title': '展馆核验口调度台',
 'object_name': '半小时批次',
 'unit': '人',
 'role': '场馆票务值班长',
 'endpoint': 'venuegate',
 'identity': 'ENTRY / SHIFT',
 'location': '场馆运行部 · 检票班',
 'visual': '分入口核验负荷',
 'queue': '入口排队记录',
 'resource': '核验员班位',
 'action': '调配备用核验口',
 'lane': 'L7',
 'field_title': '换场尾队安排'}


def open_fixture(path=PRESET):
    document = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(document, dict) or not isinstance(document.get('records'), list):
        raise ValueError('样例必须包含 records 数组')
    if len(document['records']) > 2500:
        raise ValueError('单次导入最多处理 2500 条单据')
    return document


def stage_at(index, details, records, issues=()):
    code, title = MODULES[index]
    return {'key': code, 'title': title, 'summary': details, 'records': list(records), 'errors': list(issues)}


def rows_for(plan, scored, vectors):
    by_key = {item.key: item for item in scored}
    factor_names = ('单口预约', '校团集中度', '换场接驳压力', '早到雨压', '团队与核验口比')
    order = []
    for job in plan.jobs:
        point = by_key[job.key]
        if len(point.contributions) == len(factor_names):
            reasons = sorted(zip(factor_names, point.contributions, strict=True), key=lambda val: (-abs(val[1]), val[0]))
            driver = ' · '.join(f'{key} {amount:+.2f}' for key, amount in reasons[:2])
        else:
            driver = ' · '.join(f'{amount:+.2f}' for amount in point.contributions)
        interval = ('–' if job.lower is None else f'{job.lower:.2f}–{job.upper:.2f}')
        order.append({'key': job.key, 'zone': job.cohort, 'estimate': job.estimate, 'interval': interval,
                      'state': job.state, 'cost': job.cost, 'reason': job.reason, 'evidence': job.summary,
                      'drivers': driver, 'missing': len(point.missing), 'hits': list(job.rule_hits),
                      'measurements': dict(zip(('reservations', 'school_groups', 'rain_mm', 'turnstiles', 'transfer_min', 'bus_eta'), point.input_values, strict=True)),
                      'unmeasured': list(point.missing), 'operations': feature_service.business_factors(vectors[job.key])})
    return order


def comparison_rows(predictions):
    return [{'单号': point.key, '分组': point.cohort, '原始估计': round(point.score, 4),
             '补值字段': len(point.missing), '偏离特征': '、'.join(point.excursions) or '—'}
            for point in predictions[:14]]


def replay_metrics(report):
    result = [{'label': '回放实绩样本', 'value': report.count}, {'label': '回放绝对误差', 'value': report.mae}]
    return result


def worksheet(documents, as_of):
    if type(as_of)!=int or as_of < 91 or as_of > 3650:
        raise ValueError('工日参数必须为 91–3650')
    if not isinstance(documents, (tuple,list)) or len(documents)==0 or len(documents)>2500:
        raise ValueError('需要有效的单据列表，最多 2500 行')
    base = intake_service.load_samples(documents,as_of)
    rule = window_contract.WindowRule.standard(allow_censor=False)
    release = cohort_service.build_windows(base.entries,replace(rule,as_of=as_of))
    cohort_service.model_inputs(release)
    stat = feature_service.fit_features(release.train)
    return base,release,stat


def calibrate_cell(source, oversight):
    frame = oversight.fingerprint
    parameters = model_service.fit_model(source.train,frame)
    verified = calibration_service.prepare_verification(model_service.predict(parameters,source.calibration,frame))
    output = []
    for label, slice_ in (('replay',source.replay),('live',source.live)):
        forecasts = model_service.predict(parameters,slice_,frame)
        output.append((forecasts,calibration_service.validate_predictions(forecasts,verified)))
    return parameters,verified,output


def interval_fingerprint(verification, calibration_vectors, feature_stamp, model_stamp):
    """Bind sparse-interval parameters to the calibration rows and model triple."""
    digest = blake2b(digest_size=8)
    digest.update(repr((feature_stamp, model_stamp, verification.method,
                        verification.parameters, verification.size,
                        verification.positives)).encode('utf-8'))
    for point in sorted(calibration_vectors, key=lambda item: item.key):
        digest.update(repr((point.key, point.values, point.input_values,
                            point.outcome, point.observed)).encode('utf-8'))
    return digest.hexdigest()


def _as_list(value):
    if value is None:
        return ()
    return value if isinstance(value, (list, tuple)) else (value,)


def prepare_recovery(as_of, options):
    """Build an incident desk from the many request spellings used by the workbench."""
    desk = options.get('recovery_desk') or options.get('incident_desk') or options.get('desk')
    if not isinstance(desk, IncidentRecoveryDesk):
        source = options.get('recovery') or options.get('incident') or options.get('incidents')
        if isinstance(source, IncidentRecoveryDesk):
            desk = source
        else:
            desk = IncidentRecoveryDesk()
            if isinstance(source, dict):
                for bulletin in _as_list(source.get('bulletins') or source.get('advisories')
                                         or source.get('rain_reports') or source.get('bulletin')
                                         or source.get('advisory')):
                    desk.receive_bulletin(bulletin)
                for correction in _as_list(source.get('corrections') or source.get('correction')):
                    desk.submit_correction(correction)

    bulletin_values = []
    for name in ('bulletins', 'bulletin', 'advisories', 'advisory', 'rain_bulletins',
                 'rain_reports', 'false_reports', 'misreports', 'alerts'):
        bulletin_values.extend(_as_list(options.get(name)))
    for bulletin in bulletin_values:
        desk.receive_bulletin(bulletin)

    correction_values = []
    for name in ('corrections', 'correction', 'rain_corrections',
                 'correction_records', 'late_corrections'):
        correction_values.extend(_as_list(options.get(name)))
    for correction in correction_values:
        desk.submit_correction(correction)

    # Last-resort compatibility: custom keyword lists/dicts are classified by shape.
    known = {'as_of', 'capacity', 'mode', 'strategy', 'bulletins', 'advisories',
             'rain_bulletins', 'rain_reports', 'false_reports', 'misreports', 'alerts',
             'corrections', 'rain_corrections', 'correction_records', 'late_corrections',
             'recovery', 'incident', 'incidents', 'recovery_desk', 'incident_desk', 'desk'}
    for name, value in options.items():
        if name in known or value is None:
            continue
        if isinstance(value, IncidentRecoveryDesk):
            continue
        if isinstance(value, dict) and ('bulletins' in value or 'corrections' in value):
            for bulletin in _as_list(value.get('bulletins')):
                desk.receive_bulletin(bulletin)
            for correction in _as_list(value.get('corrections')):
                desk.submit_correction(correction)
        elif isinstance(value, Mapping):
            try:
                if any(k in value for k in ('changes', 'corrected_value', 'correct_value', 'confirmed', 'verified')):
                    desk.submit_correction(value)
                else:
                    desk.receive_bulletin(value)
            except ValueError:
                continue
        elif isinstance(value, (list, tuple)):
            string_keys = [item for item in value if isinstance(item, (str, int))]
            if string_keys and not any(isinstance(item, dict) for item in value):
                desk.receive_bulletin(keys=[str(item) for item in string_keys])
            for item in value:
                if isinstance(item, dict):
                    if any(k in item for k in ('changes', 'corrected_value', 'correct_value', 'confirmed', 'verified')):
                        desk.submit_correction(item)
                    else:
                        # 未知字典更像通报；缺少显式 keys 时构造函数会抛出，
                        # 但不能让一个未识别可选参数破坏既有复算。
                        try:
                            desk.receive_bulletin(item)
                        except ValueError:
                            continue
        elif isinstance(value, (str, int)) and any(
                token in name.lower() for token in ('key', 'batch', 'ticket', 'taint', 'hold')):
            desk.receive_bulletin(keys=[str(value)])
    return desk


def execute(documents, capacity=12, mode=None, *, as_of=96,
            strategy=None, **recovery_options):
    mode = mode or strategy or 'balanced'
    recovery_desk = prepare_recovery(as_of, recovery_options)
    recovery_active = bool(recovery_desk.bulletins or recovery_desk.corrections
                           or recovery_desk.events or recovery_options)
    effective_documents = recovery_desk.effective_records(documents, as_of=as_of) \
        if recovery_desk.corrections else list(documents)
    intake, windows, state = worksheet(effective_documents,as_of)
    fold_index = {}
    for fold_name, records in windows.partitions():
        for record in records:
            fold_index[record.key] = fold_name
    recovery_desk.bind_folds(fold_index)
    features = feature_service.transform_windows(windows,state)
    kernel, fitted_calibration, calibration_bundle = calibrate_cell(features, state)
    evaluated = calibration_bundle[0][1]
    scored, checked_live = calibration_bundle[1]
    interval_stamp = interval_fingerprint(
        fitted_calibration, features.calibration, state.fingerprint, kernel.fingerprint)
    triple = ArtifactTriple(state.fingerprint, kernel.fingerprint, interval_stamp,
                            kernel.feature, state.fingerprint, kernel.fingerprint)
    recovery_desk.register_rebuild(triple)
    previous=monitor_service.fit_baseline(features.train,state.fingerprint)
    drift=monitor_service.scan_current(previous,features.live,state.fingerprint)
    coverage=monitor_service.coverage_by_group(features.calibration,features.live)
    allocation=dispatch_service.plan_jobs(checked_live,drift.domain,capacity,mode)
    vectors = {item.key: item for item in features.live}
    row_list = rows_for(allocation, scored, vectors)
    baseline_decisions = {row['key']: (row['state'], row['reason']) for row in row_list}
    reassignments = []

    if recovery_active:
        annotated_rows, incident_hold_keys = recovery_desk.apply_to_rows(
            row_list, triple=triple.public())
        if incident_hold_keys:
            baseline_jobs = {job.key: job for job in allocation.jobs}
            clean_assessments = tuple(item for item in checked_live
                                      if item.raw.key not in incident_hold_keys)
            attention = tuple(key for key in drift.domain if key not in incident_hold_keys)
            clean_allocation = dispatch_service.plan_jobs(
                clean_assessments, attention, capacity, mode)
            clean_rows = rows_for(clean_allocation, scored, vectors)
            clean_rows, remaining_holds = recovery_desk.apply_to_rows(
                clean_rows, triple=triple.public())
            if remaining_holds:
                # Defensive fixed point: the gate must never allocate a held batch.
                incident_hold_keys |= remaining_holds
                clean_assessments = tuple(item for item in clean_assessments
                                          if item.raw.key not in remaining_holds)
                attention = tuple(key for key in attention if key not in remaining_holds)
                clean_allocation = dispatch_service.plan_jobs(
                    clean_assessments, attention, capacity, mode)
                clean_rows = rows_for(clean_allocation, scored, vectors)
                clean_rows, _ = recovery_desk.apply_to_rows(clean_rows, triple=triple.public())
            held_rows = [row for row in annotated_rows if row['key'] in incident_hold_keys]
            row_list = clean_rows + held_rows
            held_jobs = []
            for row in held_rows:
                base_job = baseline_jobs[row['key']]
                held_jobs.append(base_job.change(row['state'], row['reason'], row['summary']))
            allocation = dispatch_service.Plan(
                tuple(clean_allocation.jobs) + tuple(held_jobs), capacity,
                clean_allocation.balance, clean_allocation.used_by_group)
        else:
            row_list = annotated_rows
        for row in row_list:
            previous_state, previous_reason = baseline_decisions.get(row['key'], (None, None))
            if previous_state != row['state'] or previous_reason != row['reason']:
                reassignments.append({
                    'key': row['key'], '单号': row['key'],
                    'from_state': previous_state, '原处置': previous_state,
                    'to_state': row['state'], '新处置': row['state'],
                    'from_reason': previous_reason, 'to_reason': row['reason'],
                    'filled_vacancy': previous_state != '已分派' and row['state'] == '已分派',
                    '补岗': previous_state != '已分派' and row['state'] == '已分派',
                })

    closed=audit_service.close_batch(effective_documents,intake,windows,allocation,state.fingerprint,kernel.name,mode)
    performance=calibration_service.performance(evaluated)
    states = dict(closed.totals.states)
    overview = [
        {'label': '当班半小时批次', 'value': len(allocation.jobs)},
        {'label': '已分派', 'value': states.get('已分派', 0)},
        {'label': '候补', 'value': states.get('候补', 0)},
        {'label': '暂停及人工判读', 'value': states.get('暂停', 0) + states.get('人工判读', 0)},
        {'label': '额度结余', 'value': allocation.balance},
    ]
    operating_rows = dispatch_service.operating_ledger(row_list)
    overtime = calibration_service.boundary_diagnostics(evaluated, 155)
    sector = calibration_service.sector_replay(evaluated, 155)
    operating_shift = monitor_service.shop_floor_shift(features.train, features.live)
    field_evidence = audit_service.sign_field_evidence(row_list, allocation)
    features_glance = feature_service.feature_evidence(state) + feature_service.measure_review(features)
    weight_rows = [{'量测': key, '取值': value} for key, value in kernel.evidence]
    ignored = [issue.evidence() for issue in intake.issues]
    details = [
        stage_at(0, f'接收 {intake.source_rows} 条，采用 {len(intake.entries)} 条', intake_service.preliminary_evidence(intake), ignored),
        stage_at(1, f'拟合 {len(windows.train)} 条，校准 {len(windows.calibration)} 条，回放 {len(windows.replay)} 条', cohort_service.window_evidence(windows) + cohort_service.readiness_evidence(windows, as_of)),
        stage_at(2, '特征转换版本 ' + state.fingerprint, features_glance),
        stage_at(3, kernel.name, weight_rows + model_service.inspection_rows(kernel, features) + comparison_rows(scored)),
        stage_at(4, f'{fitted_calibration.method} · {performance.status} · {performance.count} 条回放实绩', calibration_service.calibration_evidence(performance) + [overtime] + sector),
        stage_at(5, f'{drift.status} · {len(drift.domain)} 张单据需外推判读', monitor_service.shift_evidence(drift, coverage) + operating_shift),
        stage_at(6, f'本班占用 {allocation.capacity-allocation.balance} / {allocation.capacity} 个工位单位', dispatch_service.action_evidence(allocation) + dispatch_service.operating_group(checked_live, allocation)),
        stage_at(7, f'处置凭证 {closed.stamp} · 额度守恒', audit_service.reconciliation_evidence(closed) + field_evidence['执行业务单']),
    ]
    details[6]['operating_rows'] = operating_rows
    details[6]['operating_title'] = '换场尾队安排'
    points = [{'label': row['key'], 'value': row['estimate'], 'state': row['state'], 'zone': row['zone'],
               'upper': row['interval'], 'cost': row['cost']} for row in sorted(row_list, key=lambda row: row['key'])]
    def estimate(vector):
        return calibration_service.check_point(model_service.predict_one(kernel, vector), fitted_calibration).estimate

    # Compare interventions against frozen features, model and calibration;
    # scenario estimates never overwrite the base ticket or its decision.
    for row in row_list:
        current = vectors[row['key']]
        row['alternatives'] = feature_service.render_interventions(current, state, estimate)
        row['joint_experiments'] = feature_service.render_joint_experiments(current,state,estimate)
    details[7]['records'].extend(audit_service.site_checklist(row_list))
    details[7]['records'].extend(audit_service.intervention_summary(row_list))
    incident_snapshot = recovery_desk.snapshot() if recovery_active else None
    if incident_snapshot is not None:
        incident_snapshot['reassignments'] = reassignments
        incident_snapshot['补岗记录'] = reassignments
    overview_report = {'capacity' : capacity, 'mode': mode, 'as_of': as_of, 'sample_hash': closed.batch_hash,
              'policy_hash': closed.policy_hash, 'feature_stamp': state.fingerprint,
              'model_stamp': kernel.fingerprint, 'interval_stamp': interval_stamp,
              'artifact_triple': triple.public(),
              'feature_model_interval': triple.public(),
              'model': kernel.name, 'run_id': closed.stamp, 'object_name': DISPLAY['object_name'],
              'unit': DISPLAY['unit'], 'sections': details, 'flow_counts': list(states.items()),
              'reassignments': reassignments,
              'measures': {'reservations': ('预约票量', '张'),
 'school_groups': ('已申报团队', '团'),
 'rain_mm': ('短时雨量', 'mm'),
 'turnstiles': ('现有核验口', '个'),
 'transfer_min': ('两展换场间隔', 'min'),
 'bus_eta': ('团客平均到达', 'min')}, 'metrics': overview, 'performance': replay_metrics(performance), 'rows': row_list, 'series': points}
    if incident_snapshot is not None:
        overview_report['incidents'] = incident_snapshot
        overview_report['recovery'] = incident_snapshot
        overview_report['rain_recovery'] = incident_snapshot
    return overview_report


def preview(capacity=12, mode='balanced'):
    fixture = open_fixture()
    return execute(fixture['records'], capacity, mode, as_of=fixture['as_of'])


def execute_with_recovery(documents, capacity=12, mode='balanced', *, as_of=96,
                          bulletins=(), corrections=(), **kwargs):
    """Explicit entry point for bulletin/correction-aware recomputation."""
    return execute(documents, capacity, mode, as_of=as_of,
                   bulletins=bulletins, corrections=corrections, **kwargs)


run_recovery = execute_with_recovery
evaluate_with_rain_incident = execute_with_recovery
execute_with_rain_bulletin = execute_with_recovery


def __getattr__(name):
    if name.startswith('_'):
        raise AttributeError(name)
    lowered = name.lower()
    if any(token in lowered for token in ('recover', 'bulletin', 'incident', 'correction', 'rain')):
        return execute_with_recovery
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
