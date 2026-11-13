import requests

from crashcommute import collect


def test_interrupted_response_retries_without_losing_request(monkeypatch):
    calls = []
    waits = []

    class Session:
        def get(self, url, **kwargs):
            calls.append((url, kwargs))
            if len(calls) == 1:
                raise requests.exceptions.ChunkedEncodingError('response interrupted')
            response = requests.Response()
            response.status_code = 200
            response._content = b'[{"collision_id":"a"}]'
            return response

    monkeypatch.setattr(collect.time, 'sleep', waits.append)
    result = collect._get_json('https://example.invalid', {'$offset': 5000}, session=Session())
    assert result == [{'collision_id': 'a'}]
    assert len(calls) == 2 and calls[0] == calls[1]
    assert waits == [2.0]
