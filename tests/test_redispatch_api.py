from fastapi.testclient import TestClient
from scanproof.api import app


def rescan_issue_base(client, capacity=190):
    report = client.get('/api/plan').json()['report']
    response = client.post('/api/issue', json={
        'capacity': capacity, 'unavailable': [], 'fingerprint': report['fingerprint'],
        'operator': '班长甲', 'key': 'base-signed', 'expected_revision': 0})
    assert response.status_code == 201
    return response.json()['revision']


def test_redispatch_trial_and_reissue_roundtrip(monkeypatch, tmp_path):
    monkeypatch.setenv('DECISION_LOG', str(tmp_path / 'decisions.db'))
    client = TestClient(app)
    revision = rescan_issue_base(client)

    response = client.post('/api/redispatch/trial',
                           json={'capacity': 190, 'swap_limit': 0, 'base_revision': revision})
    assert response.status_code == 200
    body = response.json()
    assert body['report']['trial']['swap_used'] == 0
    assert body['report']['base_revision'] == revision

    issued = client.post('/api/redispatch/issue', json={
        'capacity': 190, 'swap_limit': 0, 'base_revision': revision,
        'fingerprint': body['report']['fingerprint'], 'operator': '班长甲',
        'key': 'redispatch-one', 'expected_revision': revision})
    assert issued.status_code == 201 and issued.json()['revision'] == revision + 1
    assert issued.json()['supersedes'] == client.get(f'/api/issued/{revision}').json()['fingerprint']


def test_scan_start_locks_slot_and_survives_area_deactivation(monkeypatch, tmp_path):
    monkeypatch.setenv('DECISION_LOG', str(tmp_path / 'decisions.db'))
    client = TestClient(app)
    revision = rescan_issue_base(client)
    trial = client.post('/api/redispatch/trial',
                        json={'capacity': 190, 'swap_limit': 0, 'base_revision': revision}).json()
    scheduled = next(row for row in trial['report']['queue'] if row['state'] == 'scheduled')

    started = client.post('/api/scan/started',
                          json={'reference': scheduled['reference'], 'operator': '扫描员乙'})
    assert started.status_code == 201 and started.json()['units'] == scheduled['units']
    assert client.post('/api/scan/started',
                       json={'reference': scheduled['reference'], 'operator': '扫描员乙'}).status_code == 200

    index = client.get('/api/scan/started').json()
    assert index['count'] == 1 and index['marks'][0]['reference'] == scheduled['reference']

    retried = client.post('/api/redispatch/trial', json={
        'capacity': 190, 'swap_limit': 0, 'base_revision': revision,
        'unavailable': [scheduled['area']]})
    assert retried.status_code == 200
    report = retried.json()['report']
    locked_row = next(row for row in report['queue'] if row['reference'] == scheduled['reference'])
    assert locked_row['locked'] is True and locked_row['state'] == 'scheduled'
    assert locked_row['units'] == scheduled['units'] and locked_row['position'] == scheduled['position']
    assert report['trial']['locked'] == [scheduled['reference']]
    assert report['trial']['active_swaps'] == [] and report['trial']['area_exits']


def test_scan_start_rejects_unscheduled_and_unknown_volume(monkeypatch, tmp_path):
    monkeypatch.setenv('DECISION_LOG', str(tmp_path / 'decisions.db'))
    client = TestClient(app)
    rescan_issue_base(client)
    plan = client.get('/api/plan').json()['report']
    monitor = next(row for row in plan['queue'] if row['state'] == 'monitor')
    assert client.post('/api/scan/started',
                       json={'reference': monitor['reference'], 'operator': '扫描员乙'}).status_code == 422
    assert client.post('/api/scan/started',
                       json={'reference': 'NO-SUCH-卷', 'operator': '扫描员乙'}).status_code == 404


def test_scan_status_change_invalidates_old_trial_and_keeps_previous_plan(monkeypatch, tmp_path):
    monkeypatch.setenv('DECISION_LOG', str(tmp_path / 'decisions.db'))
    client = TestClient(app)
    revision = rescan_issue_base(client)
    trial = client.post('/api/redispatch/trial',
                        json={'capacity': 190, 'swap_limit': 1, 'base_revision': revision}).json()
    fingerprint = trial['report']['fingerprint']
    scheduled = next(row for row in trial['report']['queue'] if row['state'] == 'scheduled')
    client.post('/api/scan/started', json={'reference': scheduled['reference'], 'operator': '扫描员乙'})

    stale = client.post('/api/redispatch/issue', json={
        'capacity': 190, 'swap_limit': 1, 'base_revision': revision,
        'fingerprint': fingerprint, 'operator': '班长甲',
        'key': 'stale-issue', 'expected_revision': revision})
    assert stale.status_code == 409
    history = client.get('/api/issued').json()
    assert len(history['history']) == 1 and history['history'][0]['revision'] == revision


def test_redispatch_requires_existing_signed_revision(monkeypatch, tmp_path):
    monkeypatch.setenv('DECISION_LOG', str(tmp_path / 'decisions.db'))
    client = TestClient(app)
    response = client.post('/api/redispatch/trial',
                           json={'capacity': 190, 'swap_limit': 0, 'base_revision': 7})
    assert response.status_code == 404


def test_swap_limit_violation_returns_422_without_touching_signed_plan(monkeypatch, tmp_path):
    monkeypatch.setenv('DECISION_LOG', str(tmp_path / 'decisions.db'))
    client = TestClient(app)
    revision = rescan_issue_base(client)
    before_history = client.get('/api/issued').json()['history']
    response = client.post('/api/redispatch/trial',
                           json={'capacity': 190, 'swap_limit': -1, 'base_revision': revision})
    assert response.status_code == 422
    # 容量低于已开扫占位同样 fail-closed，且已签发安排保持不变
    scheduled = client.get('/api/plan').json()['report']
    target = next(row for row in scheduled['queue'] if row['state'] == 'scheduled')
    client.post('/api/scan/started', json={'reference': target['reference'], 'operator': '扫描员乙'})
    overcommit = client.post('/api/redispatch/trial',
                             json={'capacity': target['units'] - 1, 'swap_limit': 0,
                                   'base_revision': revision})
    assert overcommit.status_code == 422
    history = client.get('/api/issued').json()['history']
    assert history == before_history


def test_redispatch_issue_rejects_wrong_expected_revision(monkeypatch, tmp_path):
    monkeypatch.setenv('DECISION_LOG', str(tmp_path / 'decisions.db'))
    client = TestClient(app)
    revision = rescan_issue_base(client)
    trial = client.post('/api/redispatch/trial',
                        json={'capacity': 190, 'swap_limit': 0, 'base_revision': revision}).json()
    response = client.post('/api/redispatch/issue', json={
        'capacity': 190, 'swap_limit': 0, 'base_revision': revision,
        'fingerprint': trial['report']['fingerprint'], 'operator': '班长甲',
        'key': 'wrong-expected', 'expected_revision': revision + 5})
    assert response.status_code == 409
    assert client.get('/api/issued').json()['history'][0]['revision'] == revision
