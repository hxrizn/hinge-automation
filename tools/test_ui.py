import ui


def test_pending_reads_run_questions():
    assert ui.pending("stopped here, 2 photo(s) on screen. like one? [y/n/q] ") == {
        "kind": "decide", "question": "stopped here, 2 photo(s) on screen. like one?"}
    q = "comment: \"it's lovely - really\" - enter to keep, type a new one, or - for none: "
    assert ui.pending(q) == {"kind": "comment", "suggestion": "it's lovely - really"}


def test_prompts_error_rejects_untypeable_lines():
    assert ui.prompts_error("hi there\n\nnice photo\n") is None
    assert "not printable ASCII" in ui.prompts_error("hi\nnice ❤\n")


import http.client
import json
import threading

import pytest


@pytest.fixture
def server():
    srv = ui.Server(("127.0.0.1", 0), ui.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()


def call(port, method, path, headers=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port)
    c.request(method, path, body=body, headers={"Host": f"127.0.0.1:{port}", **(headers or {})})
    r = c.getresponse()
    return r.status, r.read()


def test_page_carries_the_token(server):
    status, body = call(server, "GET", "/")
    assert status == 200 and ui.TOKEN.encode() in body


def test_routes_need_the_token(server, monkeypatch):
    started = []
    monkeypatch.setattr(ui, "start", started.append)
    assert call(server, "GET", "/state")[0] == 403
    assert call(server, "POST", "/start", {"Content-Type": "text/plain"}, '{"cap": 5}')[0] == 403
    assert started == []


def test_cross_site_and_rebinding_requests_are_refused(server, monkeypatch):
    started = []
    monkeypatch.setattr(ui, "start", started.append)
    ok = {"X-Hinge-Token": ui.TOKEN, "Content-Type": "application/json"}
    assert call(server, "POST", "/start", {**ok, "Origin": "https://evil.example"}, "{}")[0] == 403
    assert call(server, "GET", "/", {"Host": "evil.example"})[0] == 403
    assert call(server, "POST", "/start", {**ok, "Content-Type": "text/plain"}, "{}")[0] == 415
    assert started == []


def test_valid_request_goes_through(server, monkeypatch):
    started = []
    monkeypatch.setattr(ui, "start", started.append)
    ok = {"X-Hinge-Token": ui.TOKEN, "Content-Type": "application/json", "Origin": f"http://127.0.0.1:{server}"}
    status, body = call(server, "POST", "/start", ok, json.dumps({"cap": 3}))
    assert status == 200 and started == [{"cap": 3}]


def test_start_rejects_a_cap_over_the_limit():
    with pytest.raises(ValueError):
        ui.start({"cap": ui.MAX_CAP + 1, "source": "list", "full": False, "auto": True, "provider": "auto"})
