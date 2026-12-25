from types import SimpleNamespace
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from lamtools_core.app.sunday_api import SundayApiKey, create_sunday_router
from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.local_models.reading import Reader


def test_shared_preferences_api_and_reader_migrate_without_overwriting(tmp_path):
    import asyncio
    key = SundayApiKey(tmp_path / 'key')
    reader = Reader(tmp_path / 'models')
    async def desktop(payload):
        assert payload['action'] == 'read_aloud'
        return await reader.action(payload['request'])
    app = FastAPI()
    app.include_router(create_sunday_router(key=key, context=lambda: SimpleNamespace(operations=OperationCatalog(), host=SimpleNamespace()), desktop=desktop))
    auth={'Authorization': 'Bearer '+key.read()}
    with TestClient(app) as client:
        def call(action, body={}):
            return client.post('/api/sunday/v1/operations/tts.'+action, headers=auth, json=body)
        assert call('preferences_get').json()['configured'] is False
        voice='user_'+'a'*32
        assert call('preferences_set', {'preferences':{'voice':voice,'style':'soft','rate':1.1}}).json()['preferences']['voice']==voice
        assert call('preferences_set', {'preferences':{'voice':'star'},'if_empty':True}).json()['preferences']['voice']==voice
        assert call('preferences_set', {'preferences':{'style':'bright'}}).json()['preferences']=={'voice':voice,'style':'bright','rate':1.1}
        assert call('preferences_set', {'preferences':{'voice':'wrong'}}).status_code==422
        assert call('preferences_set', {'preferences':{'rate':True}}).status_code==422
        assert call('preferences_set', {'preferences':{'style':'wrong'}}).status_code==422
        # same native Reader surface reads API's state; restart preserves it
        assert asyncio.run(reader.action({'kind':'preferences_get'}))['preferences']['voice']==voice
        restarted=Reader(tmp_path / 'models')
        assert asyncio.run(restarted.action({'kind':'preferences_get'}))['preferences']=={'voice':voice,'style':'bright','rate':1.1}
        assert asyncio.run(restarted.action({'kind':'preferences_set','preferences':{'voice':None}}))['preferences']['voice'] is None
        assert call('preferences_get').json()['preferences']['voice'] is None

@pytest.mark.asyncio
async def test_workshop_apply_changes_shared_default_only_for_valid_voice(tmp_path, monkeypatch):
    reader = Reader(tmp_path)
    voice = 'user_' + 'b' * 32
    monkeypatch.setattr(reader.workshop, 'voice_config', lambda selected: {'backend': 'shared-base-v1'} if selected == voice else None)
    monkeypatch.setattr(reader.workshop, '_status', lambda: {'busy': False, 'issue': ''})
    result = await reader.action({'kind': 'workshop_apply', 'voice': voice})
    assert result['preferences']['voice'] == voice
    assert (await reader.action({'kind': 'preferences_get'}))['preferences']['voice'] == voice
    invalid = await reader.action({'kind': 'workshop_apply', 'voice': 'user_' + 'c' * 32})
    assert invalid['issue'] == 'missing'
    assert (await reader.action({'kind': 'preferences_get'}))['preferences']['voice'] == voice


@pytest.mark.asyncio
async def test_shared_preference_responses_satisfy_native_reading_transport(tmp_path):
    reader = Reader(tmp_path)
    for request in ({'kind':'preferences_get'},
                    {'kind':'preferences_set','preferences':{'voice':'star'}},
                    {'kind':'preferences_set','preferences':{'voice':'star'},'if_empty':True},
                    {'kind':'preferences_get'}):
        result = await reader.action(request)
        # native_local_models/http.rs discards any response without busy.
        assert result['busy'] is False
        assert 'preferences' in result
