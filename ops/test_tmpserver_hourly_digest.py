import unittest

from ops.tmpserver_hourly_digest import render_report


class HourlyDigestRenderTests(unittest.TestCase):
    def sample(self):
        return {
            "generated_at": "Thu, 10 Dec 2026 22:00 GMT",
            "hostname": "tmp-host",
            "os": "TMPxTriumphant OS 27.14.2",
            "architecture": "x86_64",
            "host_agent": "active",
            "cpu": "12% used",
            "memory": "43% used",
            "root_disk": "18% used",
            "uptime": "1d 2h 3m",
            "minecraft": {"status": "running", "version": "LATEST", "players": "2 / 20", "bedrock": "ready"},
            "hdd": "verified external HDD mounted",
            "cloud": "500 GiB free / 900 GiB",
            "snapshot_time": "2026-12-10 09:00 UTC",
            "snapshot_check": "verified",
            "full_backup_time": "2026-12-10 00:00 UTC",
            "full_backup_check": "verified encrypted archives",
            "services": [{"name": "Docker <test>", "state": "active", "detail": "docker.service & unit"}],
            "alerts": ["No issues <script>alert(1)</script>"],
            "overall_status": "ALL SYSTEMS OPERATIONAL",
            "summary": "Everything looks good.",
        }

    def test_template_renders_all_tokens_and_has_plain_text_content(self):
        html, text = render_report(self.sample())
        self.assertNotIn("{{", html)
        self.assertIn("TMPxTriumphant OS 27.14.2", html)
        self.assertIn("Minecraft", text)
        self.assertIn("Bedrock TCP/UDP 19132", text)
        self.assertIn("Latest encrypted full-server backup", text)
        self.assertIn("#fff7ed", html)
        self.assertIn("Services:", text)

    def test_dynamic_values_are_escaped_in_html(self):
        html, _ = render_report(self.sample())
        self.assertIn("Docker &lt;test&gt;", html)
        self.assertIn("&amp; unit", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("<script>alert(1)</script>", html)

    def test_missing_template_token_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "UNKNOWN_TOKEN"):
            render_report(self.sample(), "{{UNKNOWN_TOKEN}}")

    def test_html_rows_are_generated_markup_but_cell_content_is_escaped(self):
        html, _ = render_report(self.sample())
        self.assertIn("<td style=", html)
        self.assertIn("Docker &lt;test&gt;", html)
        self.assertIn("<div style=\"padding:5px 0;\">", html)


if __name__ == "__main__":
    unittest.main()
