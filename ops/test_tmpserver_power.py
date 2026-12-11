import tempfile
import unittest
from pathlib import Path

from ops.tmpserver_power import battery_state


class BatteryStateTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def device(self, name, *, supply_type="Battery", capacity="50", status="Discharging", energy_now=None, energy_full=None):
        path = self.root / name
        path.mkdir()
        values = {"type": supply_type, "capacity": capacity, "status": status}
        if energy_now is not None:
            values["energy_now"] = str(energy_now)
        if energy_full is not None:
            values["energy_full"] = str(energy_full)
        for key, value in values.items():
            (path / key).write_text(value, encoding="utf-8")
        return path

    def test_reports_one_battery_percentage_and_status(self):
        self.device("BAT0", capacity="73", status="Charging")
        self.device("AC", supply_type="Mains", capacity="100", status="Full")
        self.assertEqual(battery_state(self.root), {"available": True, "percent": 73, "status": "Charging"})

    def test_aggregates_multiple_batteries_by_energy(self):
        self.device("BAT0", capacity="25", energy_now=25, energy_full=100)
        self.device("BAT1", capacity="75", status="Full", energy_now=150, energy_full=200)
        self.assertEqual(battery_state(self.root), {"available": True, "percent": 58, "status": "Discharging"})

    def test_averages_capacity_when_energy_values_are_missing(self):
        self.device("BAT0", capacity="40")
        self.device("BAT1", capacity="80", status="Full")
        self.assertEqual(battery_state(self.root), {"available": True, "percent": 60, "status": "Discharging"})

    def test_reports_unavailable_without_battery(self):
        self.device("AC", supply_type="Mains", capacity="100", status="Full")
        self.assertEqual(battery_state(self.root), {"available": False, "percent": None, "status": "unavailable"})

    def test_ignores_invalid_capacity_and_missing_power_supply_directory(self):
        self.device("BAT0", capacity="101")
        self.assertEqual(battery_state(self.root), {"available": False, "percent": None, "status": "unavailable"})
        self.assertEqual(battery_state(self.root / "missing"), {"available": False, "percent": None, "status": "unavailable"})


if __name__ == "__main__":
    unittest.main()
