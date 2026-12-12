"""Real HTTP round-trips against the local API with a stand-in core."""
import http.client
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import Server

TOKEN = "s3cret-token"


class StubCore:
    """Records calls; each method returns something distinguishable."""

    def __init__(self, thumb_path):
        self.calls = []
        self.thumb_path = thumb_path

    def state(self):
        return {"state": "recording"}

    def clips(self):
        return [{"name": "a.mp4"}]

    def settings(self):
        return {"hotkey": "F8"}

    def options(self):
        return {"monitors": []}

    def save_clip(self):
        self.calls.append(("save_clip",))
        return {"ok": True}

    def discord(self, name):
        self.calls.append(("discord", name))
        if name == "bad.mp4":
            raise ValueError("Clip neexistuje")
        return {"ok": True, "compressed": False}

    def thumb(self, name):
        if name != "a.mp4":
            raise LookupError(name)
        return self.thumb_path

    def update_settings(self, data):
        self.calls.append(("update_settings", data))
        return data

    def cs2_gsi(self, payload):
        self.calls.append(("cs2_gsi", payload))
        return payload.get("auth", {}).get("token") == "gsi"


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        web = os.path.join(self.tmp.name, "web")
        os.mkdir(web)
        with open(os.path.join(web, "index.html"), "w", encoding="utf-8") as f:
            f.write("<!doctype html><title>Lite Clip</title>")
        with open(os.path.join(web, "app.js"), "w") as f:
            f.write("console.log(1)")
        self.secret = os.path.join(self.tmp.name, "secret.txt")
        with open(self.secret, "w") as f:
            f.write("nope")
        thumb = os.path.join(self.tmp.name, "t.jpg")
        with open(thumb, "wb") as f:
            f.write(b"\xff\xd8JPEG")
        self.core = StubCore(thumb)
        self.srv = Server(self.core, web, port=0, token=TOKEN)
        self.srv.start()

    def tearDown(self):
        self.srv.stop()
        self.tmp.cleanup()

    def req(self, method, path, body=None, token=TOKEN, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=5)
        headers = {"Host": host or f"127.0.0.1:{self.srv.port}"}
        if token:
            headers["X-Token"] = token
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=headers)
        r = c.getresponse()
        out = r.status, r.read(), r.getheader("Content-Type")
        c.close()
        return out

    def test_api_needs_the_token(self):
        self.assertEqual(self.req("GET", "/api/state", token=None)[0], 403)
        self.assertEqual(self.req("GET", "/api/state", token="wrong")[0], 403)
        status, body, _ = self.req("GET", "/api/state")
        self.assertEqual((status, json.loads(body)), (200, {"state": "recording"}))

    def test_foreign_host_header_is_refused(self):
        # DNS rebinding: evil.com resolving to 127.0.0.1 still sends Host: evil.com
        self.assertEqual(self.req("GET", "/api/state", host="evil.com:9981")[0], 403)
        self.assertEqual(self.req("GET", "/", host="evil.com")[0], 403)

    def test_post_reaches_the_core_with_the_json_body(self):
        status, body, _ = self.req("POST", "/api/discord", {"name": "a.mp4"})
        self.assertEqual((status, json.loads(body)), (200, {"ok": True, "compressed": False}))
        self.assertEqual(self.core.calls, [("discord", "a.mp4")])

    def test_core_value_error_becomes_400_with_message(self):
        status, body, _ = self.req("POST", "/api/discord", {"name": "bad.mp4"})
        self.assertEqual((status, json.loads(body)), (400, {"error": "Clip neexistuje"}))

    def test_unknown_api_is_404_and_get_cannot_trigger_actions(self):
        self.assertEqual(self.req("GET", "/api/nope")[0], 404)
        self.assertEqual(self.req("GET", "/api/save")[0], 404)
        self.assertEqual(self.core.calls, [])

    def test_index_and_static_files_are_served(self):
        status, body, ctype = self.req("GET", "/", token=None)
        self.assertEqual((status, ctype.split(";")[0]), (200, "text/html"))
        self.assertIn(b"Lite Clip", body)
        status, body, ctype = self.req("GET", "/static/app.js", token=None)
        self.assertEqual((status, body, ctype.split(";")[0]), (200, b"console.log(1)", "text/javascript"))

    def test_static_cannot_escape_the_web_folder(self):
        for path in ("/static/../secret.txt", "/static/..%2Fsecret.txt", "/static/%2e%2e/secret.txt"):
            self.assertEqual(self.req("GET", path, token=None)[0], 404, path)

    def test_thumbnail_takes_token_from_query_for_img_tags(self):
        self.assertEqual(self.req("GET", "/thumb/a.mp4", token=None)[0], 403)
        status, body, ctype = self.req("GET", f"/thumb/a.mp4?t={TOKEN}", token=None)
        self.assertEqual((status, body, ctype), (200, b"\xff\xd8JPEG", "image/jpeg"))
        self.assertEqual(self.req("GET", f"/thumb/zzz.mp4?t={TOKEN}", token=None)[0], 404)

    def test_bad_json_is_400(self):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=5)
        c.request("POST", "/api/settings", body=b"{oops", headers={"X-Token": TOKEN,
                                                                    "Host": f"127.0.0.1:{self.srv.port}"})
        self.assertEqual(c.getresponse().status, 400)
        c.close()

    def test_cs2_posts_its_state_without_our_header_token(self):
        state = {"auth": {"token": "gsi"}, "player": {"steamid": "1"}}
        status, body, _ = self.req("POST", "/gsi/cs2", state, token=None)
        self.assertEqual((status, json.loads(body)), (200, {"ok": True}))
        self.assertEqual(self.core.calls, [("cs2_gsi", state)])

    def test_cs2_state_with_a_wrong_token_is_refused(self):
        self.assertEqual(self.req("POST", "/gsi/cs2", {"auth": {"token": "x"}}, token=None)[0], 403)

    def test_gsi_route_is_post_only_and_the_api_token_still_guards_the_rest(self):
        self.assertEqual(self.req("GET", "/gsi/cs2", token=None)[0], 403)
        self.assertEqual(self.req("POST", "/api/save", {"auth": {"token": "gsi"}}, token=None)[0], 403)


if __name__ == "__main__":
    unittest.main()
