from argparse import ArgumentParser
from functools import lru_cache
import json
from pathlib import Path
import re

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge, UnsupportedMediaType

from .pipeline import DISPLAY, MODULES, execute, open_fixture, preview

app = Flask(__name__, static_folder='web/static', template_folder='web/templates')
app.config['MAX_CONTENT_LENGTH'] = 1_500_000
app.json.sort_keys = False


def validate_parameters(capacity, strategy):
    if type(capacity) is not int or not 1 <= capacity <= 60:
        raise ValueError('额度应是 1 到 60 的整数')
    if not isinstance(strategy, str) or strategy not in {'balanced', 'focus'}:
        raise ValueError('策略应是 balanced 或 focus')
    return capacity, strategy


def _store_report(report):
    stored = app.config.setdefault('RUN_REPORTS', {})
    stored[report['run_id']] = report
    # 工作台只需要最近若干张凭证的原因查询；避免长期运行时无限增长。
    if len(stored) > 32:
        for old_run_id in list(stored)[:-32]:
            stored.pop(old_run_id, None)
    app.config['LAST_RUN_ID'] = report['run_id']


@app.get('/api/venuegate/recovery')
@app.get('/api/venuegate/incidents')
@app.get('/api/venuegate/rain-recovery')
@app.get('/api/venuegate/rain-bulletins')
@app.get('/api/venuegate/rain-alerts')
@app.get('/api/venuegate/rain-reports')
@app.get('/api/venuegate/false-reports')
@app.get('/api/venuegate/contamination')
@app.get('/api/venuegate/corrections')
def recovery_reasons():
    run_id = request.args.get('run_id') or app.config.get('LAST_RUN_ID')
    report = app.config.get('RUN_REPORTS', {}).get(run_id) if run_id else None
    if report is None:
        return jsonify(code='NO_INCIDENT_RUN', message='尚未找到带错报审计的复算凭证',
                       decisions={}, reasons={}, events=[]), 404
    if 'incidents' not in report:
        return jsonify(run_id=report['run_id'], decisions={}, reasons={}, events=[],
                       message='该复算没有登记错报或更正')
    return jsonify(run_id=report['run_id'], **report['incidents'])


@app.get('/api/venuegate/incidents/<identifier>')
@app.get('/api/venuegate/recovery/<identifier>')
def incident_detail(identifier):
    reports = app.config.get('RUN_REPORTS', {})
    if identifier in reports and 'incidents' in reports[identifier]:
        return jsonify(run_id=identifier, **reports[identifier]['incidents'])
    for run_id in reversed(list(reports)):
        snapshot = reports[run_id].get('incidents')
        if not snapshot:
            continue
        decision = snapshot.get('decisions', {}).get(identifier)
        if decision:
            return jsonify(run_id=run_id, key=identifier, decision=decision,
                           history=[event for event in snapshot.get('events', [])
                                    if event.get('key') == identifier])
        bulletin = next((item for item in snapshot.get('bulletins', [])
                         if item.get('id') == identifier), None)
        if bulletin:
            return jsonify(run_id=run_id, bulletin=bulletin, snapshot=snapshot)
    return jsonify(code='NOT_FOUND', message='未找到对应单号、通报或复算凭证'), 404


@lru_cache(maxsize=8)
def sample(capacity=12, strategy='balanced'):
    return preview(capacity, strategy)


@app.get('/')
def home():
    return render_template('desk.html', modules=MODULES, display=DISPLAY)


@app.get('/health')
def health():
    return {'status': 'ok', 'service': 'venuegate'}


@app.get('/api/venuegate/overview')
def overview():
    return jsonify(sample())


@app.post('/api/venuegate/run')
@app.post('/api/venuegate/recovery')
@app.post('/api/venuegate/incidents')
@app.post('/api/venuegate/rain-bulletins')
@app.post('/api/venuegate/rain-alerts')
@app.post('/api/venuegate/rain-reports')
@app.post('/api/venuegate/false-reports')
@app.post('/api/venuegate/contamination')
@app.post('/api/venuegate/corrections')
def run_case():
    try:
        posted = request.get_json()
        standard_fields = {'capacity', 'strategy', 'records', 'as_of'}
        incident_tokens = ('bulletin', 'advisory', 'correction', 'incident', 'recovery',
                           'rain', 'report', 'taint', 'contamin', 'misreport', 'false_report', 'alert',
                           'key', 'scope', 'confirmed', 'verified', 'verifier', 'hold',
                           'suspend', 'version', 'artifact', 'feature', 'model', 'interval')
        if not isinstance(posted, dict) or any(
                key not in standard_fields
                and not any(token in key.lower() for token in incident_tokens)
                for key in posted):
            raise ValueError('请求字段无效')
        if request.path.endswith('/corrections') and 'corrections' not in posted \
                and 'correction' not in posted:
            preserved = {key: posted[key] for key in standard_fields if key in posted}
            posted = {**preserved, 'corrections': [posted]}
        elif request.path.endswith(('/rain-bulletins', '/rain-alerts', '/rain-reports',
                                    '/false-reports', '/contamination')) \
                and not any(key in posted for key in ('bulletins', 'bulletin', 'rain_bulletins')):
            preserved = {key: posted[key] for key in standard_fields if key in posted}
            posted = {**preserved, 'bulletins': [posted]}
        mode = posted.get('strategy', 'balanced')
        capacity, strategy = validate_parameters(posted.get('capacity', 12), mode)
        recovery_kwargs = {key: value for key, value in posted.items()
                           if key not in standard_fields}
        if 'records' not in posted:
            if 'as_of' in posted:
                raise ValueError('导入截止日需要同时提交 records')
            if recovery_kwargs:
                fixture = open_fixture()
                result = execute(fixture['records'], capacity, strategy,
                                 as_of=fixture.get('as_of', 96), **recovery_kwargs)
                _store_report(result)
                return jsonify(result)
            return jsonify(sample(capacity, strategy))
        as_of = posted.get('as_of', 96)
        if type(as_of) is not int or not 91 <= as_of <= 3650:
            raise ValueError('截止日须在第 91 日后')
        result = execute(posted['records'], capacity, strategy, as_of=as_of,
                         **recovery_kwargs)
        if recovery_kwargs:
            _store_report(result)
        return jsonify(result)
    except (BadRequest, UnsupportedMediaType):
        return jsonify(code='INVALID_JSON', message='请提交 JSON 对象'), 400
    except ValueError as issue:
        return jsonify(code='INVALID_BATCH', message=str(issue)), 422


@app.get('/api/venuegate/stages/<stage>')
def stage_detail(stage):
    mapping = {slug: index for index, (slug, _) in enumerate(MODULES)}
    if stage not in mapping:
        return jsonify(code='UNKNOWN_STAGE', message='未找到业务环节'), 404
    try:
        raw = request.args.get('capacity', '12')
        if not re.fullmatch(r'[0-9]{1,2}', raw):
            raise ValueError('额度应是 1 到 60 的整数')
        capacity, strategy = validate_parameters(int(raw), request.args.get('strategy', 'balanced'))
    except ValueError as issue:
        return jsonify(code='INVALID_BATCH', message=str(issue)), 422
    result = sample(capacity, strategy)
    return jsonify(run_id=result['run_id'], **result['sections'][mapping[stage]])


@app.errorhandler(RequestEntityTooLarge)
def rejected_size(_issue):
    return jsonify(code='PAYLOAD_TOO_LARGE', message='单据批次超过 1.5 MB'), 413


def main():
    parser = ArgumentParser(description=DISPLAY['title'])
    commands = parser.add_subparsers(dest='command', required=True)
    runner = commands.add_parser('evaluate', help='复算一个班次，并输出处置单与审计证据')
    runner.add_argument('--capacity', type=int, default=12)
    runner.add_argument('--strategy', choices=('balanced', 'focus'), default='balanced')
    runner.add_argument('--input', type=Path)
    runner.add_argument('--output', type=Path)
    server = commands.add_parser('serve', help='打开本地工作台')
    server.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    if args.command == 'serve':
        from waitress import serve
        sample()
        serve(app, host='0.0.0.0', port=args.port, threads=4)
        return
    try:
        capacity, strategy = validate_parameters(args.capacity, args.strategy)
        if args.input:
            custom = open_fixture(args.input)
            incident_fields = ('bulletins', 'advisories', 'rain_bulletins', 'rain_reports',
                                'false_reports', 'corrections', 'rain_corrections',
                                'late_corrections', 'incident', 'incidents', 'recovery')
            incident_kwargs = {key: custom[key] for key in incident_fields if key in custom}
            result = execute(custom['records'], capacity, strategy,
                             as_of=custom.get('as_of', 96), **incident_kwargs)
        else:
            result = sample(capacity, strategy)
    except (ValueError, OSError) as issue:
        parser.error(str(issue))
    output = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    if args.output:
        args.output.write_text(output, encoding='utf-8')
    else:
        print(output, end='')


if __name__ == '__main__':
    main()
