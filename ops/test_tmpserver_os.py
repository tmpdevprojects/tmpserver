import tempfile
import unittest
from pathlib import Path

from ops.tmpserver_os import VERSION_UNAVAILABLE_LABEL, get_tmp_os_label


class TmpOsLabelTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def write(self, name, content):
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        return str(path)

    def test_custom_release_marker_reports_current_version(self):
        marker = self.write("tmpxtriumphant-release", "TMP x Triumphant OS v27.14.2\n")
        os_release = self.write(
            "os-release",
            'NAME="TMP x Triumphant OS"\nVERSION_ID="27.13.0"\n',
        )

        label = get_tmp_os_label(
            os_release_paths=(os_release,), release_marker_paths=(marker,)
        )

        self.assertEqual(label, "TMP x Triumphant OS v27.14.2")

    def test_branded_os_release_uses_version_id(self):
        os_release = self.write(
            "os-release",
            'NAME="TMP x Triumphant OS"\nVERSION_ID="27.14.2"\n',
        )

        label = get_tmp_os_label(
            os_release_paths=(os_release,), release_marker_paths=()
        )

        self.assertEqual(label, "TMP x Triumphant OS v27.14.2")

    def test_branded_pretty_name_can_supply_version(self):
        os_release = self.write(
            "os-release",
            'NAME="TMP x Triumphant OS"\nVERSION_ID="12"\n'
            'PRETTY_NAME="TMP x Triumphant OS 27.14.2 (Bookworm)"\n',
        )

        label = get_tmp_os_label(
            os_release_paths=(os_release,), release_marker_paths=()
        )

        self.assertEqual(label, "TMP x Triumphant OS v27.14.2")

    def test_unbranded_underlying_distro_version_is_not_misrepresented(self):
        os_release = self.write(
            "os-release",
            'NAME="Debian GNU/Linux"\nVERSION_ID="12.9"\n'
            'PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\n',
        )

        label = get_tmp_os_label(
            os_release_paths=(os_release,), release_marker_paths=()
        )

        self.assertEqual(label, VERSION_UNAVAILABLE_LABEL)

    def test_missing_metadata_returns_explicit_fallback(self):
        label = get_tmp_os_label(
            os_release_paths=(str(self.root / "missing-os-release"),),
            release_marker_paths=(str(self.root / "missing-marker"),),
        )

        self.assertEqual(label, VERSION_UNAVAILABLE_LABEL)


if __name__ == "__main__":
    unittest.main()
