"""WattTimeClient against a stand-in for httpx.

The earlier client asked for its token at /v3/login, which is not where
WattTime API v3 serves it (the official ``watttime`` client uses /login), and
sent latitude and longitude to /v3/historical and /v3/signal-index, which
take a region. /v3/signal-index also returns a percentile, not a MOER.
"""

import sys
import types
import unittest
from unittest import mock

from olca_contrib.carbon import WattTimeClient


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def _fake_httpx(calls):
    def get(url, auth=None, headers=None, params=None):
        calls.append({"url": url, "auth": auth, "headers": headers,
                      "params": dict(params or {})})
        if url == "https://api.watttime.org/login":
            return _Resp({"token": "tok"})
        if url.endswith("/v3/region-from-loc"):
            return _Resp({"region": "PJM_DC", "region_full_name": "x"})
        if url.endswith("/v3/forecast"):
            return _Resp({"data": [{"point_time": "t", "value": 912.0}]})
        if url.endswith("/v3/historical"):
            return _Resp({"data": [{"point_time": "t", "value": 870.0}]})
        raise AssertionError(f"unexpected WattTime URL {url}")
    return types.SimpleNamespace(get=get)


class TestWattTimeClient(unittest.TestCase):
    def setUp(self):
        self.calls = []
        patcher = mock.patch.dict(sys.modules, {"httpx": _fake_httpx(self.calls)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_logs_in_at_the_login_url_outside_v3(self):
        client = WattTimeClient("user", "pw")
        self.assertEqual(client._get_token(), "tok")
        self.assertEqual(self.calls[0]["url"], "https://api.watttime.org/login")
        self.assertEqual(self.calls[0]["auth"], ("user", "pw"))

    def test_current_moer_reads_the_nowcast_for_the_resolved_region(self):
        client = WattTimeClient("user", "pw")
        self.assertEqual(client.get_current_moer(latitude=40.6, longitude=-75.4), 912.0)
        data_call = self.calls[-1]
        self.assertTrue(data_call["url"].endswith("/v3/forecast"))
        self.assertEqual(data_call["params"]["region"], "PJM_DC")
        self.assertEqual(data_call["params"]["horizon_hours"], 0)
        self.assertNotIn("latitude", data_call["params"])
        self.assertEqual(data_call["headers"], {"Authorization": "Bearer tok"})

    def test_historical_sends_a_region_not_coordinates(self):
        client = WattTimeClient(token="tok")
        out = client.get_historical_moer(latitude=40.6, longitude=-75.4,
                                         start="2026-01-01T00:00Z",
                                         end="2026-01-02T00:00Z")
        self.assertEqual(out, [{"point_time": "t", "value": 870.0}])
        params = self.calls[-1]["params"]
        self.assertEqual(params["region"], "PJM_DC")
        self.assertNotIn("latitude", params)
        self.assertEqual(params["start"], "2026-01-01T00:00Z")

    def test_region_lookup_is_cached_per_location(self):
        client = WattTimeClient(token="tok")
        client.get_current_moer(latitude=40.6, longitude=-75.4)
        client.get_current_moer(latitude=40.6, longitude=-75.4)
        lookups = [c for c in self.calls if c["url"].endswith("/region-from-loc")]
        self.assertEqual(len(lookups), 1)


if __name__ == "__main__":
    unittest.main()
