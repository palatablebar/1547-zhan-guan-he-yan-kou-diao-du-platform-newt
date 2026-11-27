import pytest

from venuegate.incident_recovery import (
    ArtifactTriple,
    IncidentRecoveryDesk,
)
from venuegate.pipeline import execute, open_fixture
from venuegate.entry import app


@pytest.fixture(scope='module')
def sample():
    document = open_fixture()
    return document['records'], document['as_of']


@pytest.fixture(autouse=True)
def reset_http_report_store():
    app.config.pop('RUN_REPORTS', None)
    app.config.pop('LAST_RUN_ID', None)
    yield
    app.config.pop('RUN_REPORTS', None)
    app.config.pop('LAST_RUN_ID', None)


def test_live_only_false_rain_holds_only_named_batch(sample):
    records, as_of = sample
    held = 'VG-1253'
    result = execute(records, as_of=as_of, bulletins=[{'keys': [held], 'scope': 'live'}])
    rows = {row['key']: row for row in result['rows']}

    assert rows[held]['state'] == '停派'
    assert rows[held]['reason'] in {'FALSE_RAIN_BATCH', 'LIVE_FEATURE_CONTAMINATED', 'RAIN_BULLETIN_HOLD'}
    assert rows[held]['dispatchable'] is False
    assert rows[held]['incident']['codes']
    assert all(row['state'] != '停派' or row['key'] == held for row in result['rows'])
    # 停派批次不占用工位，其余单据仍可由同一额度补位。
    assigned_cost = sum(row['cost'] for row in result['rows'] if row['state'] == '已分派')
    assert assigned_cost + result['metrics'][-1]['value'] == result['capacity']


def test_training_contamination_disables_all_implicated_predictions(sample):
    records, as_of = sample
    training_key = next(row['key'] for row in records if row['day'] < 40)
    result = execute(records, as_of=as_of, bulletins=[{'keys': [training_key]}])

    assert result['incidents']['contaminated_folds'] == ['train']
    assert {row['state'] for row in result['rows']} == {'停用'}
    assert all('TRAINING_CONTAMINATED' in row['incident_codes'] for row in result['rows'])


def test_unconfirmed_late_correction_is_quarantined_and_not_recomputed(sample):
    records, as_of = sample
    training_key = next(row['key'] for row in records if row['day'] < 40)
    correction = {'id': 'LATE-1', 'key': training_key, 'rain_mm': 1, 'confirmed': False}
    result = execute(records, as_of=as_of,
                     bulletins=[{'keys': [training_key]}], corrections=[correction])

    assert len(result['incidents']['quarantined_corrections']) == 1
    assert {row['state'] for row in result['rows']} == {'停用'}
    assert all('CORRECTION_UNCONFIRMED' in row['incident_codes'] for row in result['rows'])


def test_confirmed_correction_restores_only_matching_feature_model_interval(sample):
    records, as_of = sample
    training_record = next(row for row in records if row['day'] < 40)
    key = training_record['key']
    corrected_rain = 0 if training_record.get('rain_mm') else 1
    bulletin = {'id': 'RAIN-1', 'keys': [key]}
    correction = {'id': 'FIX-1', 'key': key, 'rain_mm': corrected_rain,
                  'confirmed': True, 'verifier': 'duty-manager'}

    stale = execute(records, as_of=as_of, bulletins=[bulletin])
    restored = execute(records, as_of=as_of, bulletins=[bulletin], corrections=[correction])

    assert restored['feature_stamp'] != stale['feature_stamp']
    assert restored['model_stamp'] != stale['model_stamp']
    assert restored['interval_stamp'] != stale['interval_stamp']
    assert not any(row['state'] == '停用' for row in restored['rows'])

    desk = IncidentRecoveryDesk()
    desk.receive_bulletin(bulletin)
    desk.submit_correction(correction)
    new_triple = ArtifactTriple(restored['feature_stamp'], restored['model_stamp'],
                                restored['interval_stamp'])
    desk.register_rebuild(new_triple)
    assert desk.evaluate('VG-ANY', triple=new_triple).dispatchable is True
    old = ArtifactTriple(stale['feature_stamp'], stale['model_stamp'], stale['interval_stamp'])
    old_decision = desk.evaluate('VG-ANY', triple=old)
    assert old_decision.dispatchable is False
    assert {'STALE_FEATURE', 'STALE_MODEL', 'STALE_INTERVAL'} <= set(old_decision.codes)


def test_restored_prediction_still_booth_break_suspended():
    desk = IncidentRecoveryDesk(folds={'B': 'live'})
    desk.receive_bulletin({'keys': ['B'], 'scope': 'live'})
    desk.submit_correction({'key': 'B', 'rain_mm': 1, 'confirmed': True})
    triple = desk.register_rebuild(feature='f', model='m', interval='i')

    decision = desk.evaluate('B', triple=triple,
                             measurements={'reservations': 300, 'turnstiles': 3})
    assert decision.prediction_usable is True
    assert decision.restored is True
    assert decision.state == '暂停'
    assert decision.code == 'BOOTH_BREAK'
    assert decision.dispatchable is False


def test_workbench_http_run_exposes_queryable_reasons():
    client = app.test_client()
    response = client.post('/api/venuegate/run', json={
        'capacity': 8,
        'bulletins': [{'id': 'B-HTTP', 'keys': ['VG-1253'], 'scope': 'live'}],
    })
    assert response.status_code == 200
    payload = response.get_json()
    row = next(row for row in payload['rows'] if row['key'] == 'VG-1253')
    assert row['state'] == '停派'
    assert row['incident']['messages']
    assert any('停派' in text or '污染' in text for text in row['incident']['messages'])
    assert payload['incidents']['decisions']['VG-1253']['reasons']
