import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

_SCRIPT = Path(__file__).with_name("tmpserver-cloudflare-ddns.py")
_SPEC = importlib.util.spec_from_file_location("tmpserver_cloudflare_ddns", _SCRIPT)
ddns = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ddns)


class CloudflareDDNSTests(unittest.TestCase):
    def setUp(self):
        self.zone = {"id": "zone-123", "name": "tmpserver.com"}
        self.record = {
            "id": "record-456",
            "name": "play.tmpserver.com",
            "type": "A",
            "content": "198.51.100.10",
            "proxied": False,
        }

    def api_responses(self, record=None):
        return [
            {"result": [self.zone]},
            {"result": [record or self.record]},
        ]

    @patch.object(ddns, "cloudflare_request")
    def test_updates_only_existing_dns_only_record_content(self, request):
        responses = self.api_responses()
        responses.append({"result": {**self.record, "content": "203.0.113.20"}})
        request.side_effect = lambda *args: responses.pop(0)

        result = ddns.update_record("not-a-real-token", "203.0.113.20")

        self.assertEqual(result, "updated")
        self.assertEqual(request.call_count, 3)
        update = request.call_args_list[2]
        self.assertEqual(update.args[0], "PATCH")
        self.assertEqual(update.args[1], "/zones/zone-123/dns_records/record-456")
        self.assertEqual(update.args[3], {"content": "203.0.113.20"})

    @patch.object(ddns, "cloudflare_request")
    def test_unchanged_address_does_not_patch(self, request):
        responses = self.api_responses()
        request.side_effect = lambda *args: responses.pop(0)

        result = ddns.update_record("not-a-real-token", self.record["content"])

        self.assertEqual(result, "unchanged")
        self.assertEqual(request.call_count, 2)

    @patch.object(ddns, "cloudflare_request")
    def test_refuses_proxied_record(self, request):
        responses = self.api_responses({**self.record, "proxied": True})
        request.side_effect = lambda *args: responses.pop(0)

        with self.assertRaisesRegex(RuntimeError, "not DNS-only"):
            ddns.update_record("not-a-real-token", "203.0.113.20")
        self.assertEqual(request.call_count, 2)

    @patch.object(ddns, "cloudflare_request")
    def test_refuses_ambiguous_record(self, request):
        responses = [
            {"result": [self.zone]},
            {"result": [self.record, {**self.record, "id": "another-record"}]},
        ]
        request.side_effect = lambda *args: responses.pop(0)

        with self.assertRaisesRegex(RuntimeError, "found 2"):
            ddns.update_record("not-a-real-token", "203.0.113.20")
        self.assertEqual(request.call_count, 2)

    @patch.object(ddns, "urlopen")
    def test_external_address_must_be_public_ipv4(self, urlopen):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, limit):
                return b"192.168.1.79"

        urlopen.return_value = Response()
        with self.assertRaisesRegex(RuntimeError, "public IPv4"):
            ddns.external_ipv4()


if __name__ == "__main__":
    unittest.main()
