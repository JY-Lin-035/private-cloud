import os

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from redis import Redis
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api.v1 import ipcontrol
from app.constants import Identity
from app.models.ip_control import IpControl
from app.services.security_policy import Snapshot


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    port = os.environ.get('MEOW_RECOVERY_TEST_REDIS_PORT')
    if not port:
        pytest.skip('Requires an isolated fixture Redis')
    redis = Redis(host='127.0.0.1', port=int(port), db=15)
    engine = create_engine(f'sqlite:///{tmp_path / "recovery.sqlite"}')
    IpControl.__table__.create(engine)
    app = FastAPI()
    app.include_router(ipcontrol.router)

    @app.middleware('http')
    async def identity(request: Request, call_next):
        if request.headers.get('x-fixture-admin'):
            request.state.user = {'username': 'fixture', 'identity': Identity.ADMIN}
        request.state.policy_snapshot = Snapshot(0)
        return await call_next(request)

    def db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[ipcontrol.get_db] = db
    monkeypatch.setattr(ipcontrol.sec, '_client', lambda: redis)
    monkeypatch.setattr(ipcontrol, 'write_event', lambda *args: None)
    with TestClient(app, headers={'x-fixture-admin': '1'}) as client:
        yield client, redis, engine
    redis.close()
    engine.dispose()


def test_endpoint_only_and_scope_protected(fixture):
    client, redis, _ = fixture
    ip = '192.0.2.71'
    key = f'rate_limit:{ip}:/api/accounts/register'
    other = 'rate_limit:192.0.2.72:/api/accounts/register'
    redis.set(key, 6, ex=300)
    redis.set(f'{key}:strike', 1, ex=300)
    redis.set(other, 6, ex=300)
    subject = {'ip': ip}
    url = '/api/ipcontrol/admin/recovery/'
    assert client.post(url+'status', headers={'x-fixture-admin': ''}, json=subject).status_code == 401
    status = client.post(url+'status', json=subject).json()
    assert not status['rules']
    assert [(x['id'], x['at_limit']) for x in status['records']] == [('endpoint.accounts_register', True)]
    assert client.post(url+'apply', json={'subject': subject, 'counters': [other]}).status_code == 409
    result = client.post(url+'apply', json={'subject': subject, 'counters': ['endpoint.accounts_register']}).json()
    assert result == {'released': [], 'cleared': ['endpoint.accounts_register'], 'failed': []}
    assert redis.mget(key, f'{key}:strike', other) == [None, None, b'6']


def test_release_does_not_reset_or_remove_other_rules(fixture):
    client, redis, engine = fixture
    ip = '192.0.2.80'
    with Session(engine) as db:
        db.add_all([IpControl(subject_type='ip', ip=ip, action=action) for action in ('block', 'slow')])
        db.commit()
        block, slow = db.scalars(select(IpControl).order_by(IpControl.id)).all()
        ids = block.id, slow.id
    key = f'secStrikes:{ip}'
    redis.set(key, 1, ex=300)
    url = '/api/ipcontrol/admin/recovery/'
    subject = {'rule_id': ids[0]}
    assert [r['id'] for r in client.post(url+'status', json=subject).json()['rules']] == list(ids)
    assert client.post(url+'apply', json={'subject': subject, 'rule_ids': [123456]}).status_code == 409
    result = client.post(url+'apply', json={'subject': subject, 'rule_ids': [ids[0]]}).json()
    assert result['released'] == [ids[0]] and not result['failed']
    assert redis.get(key) == b'1'
    with Session(engine) as db:
        assert db.get(IpControl, ids[1]).action == 'slow'


def test_activity_counter_keeps_original_expiry_and_resets_markers(fixture):
    _, redis, _ = fixture
    from app.services import security_engine as sec

    key = 'glb:192.0.2.99'
    marker = 'secLogged:flood:192.0.2.99:-'
    redis.set(key, 5000, px=30000)  # bucket already open before release
    expiry = redis.pexpiretime(key)
    assert sec._incr_windowed(redis, key, 1, 60, marker) == 5001
    assert sec.claim_stage(redis, marker, 60, bucket=key)
    assert sec._incr_windowed(redis, key, 1, 120, marker) == 5002
    assert redis.pexpiretime(key) == redis.pexpiretime(marker) == expiry
    assert not sec.claim_stage(redis, marker, 60, bucket=key)
    redis.pexpireat(key, 1)
    assert sec._incr_windowed(redis, key, 1, 120, marker) == 1
    assert not redis.exists(marker)
    assert 119000 < redis.pttl(key) <= 120000
