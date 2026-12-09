import fcntl
import os
import signal
import subprocess
import tarfile
import tempfile
import time
import unittest
from pathlib import Path


OPS = Path(__file__).resolve().parent
SCRIPT = OPS / "tmpserver-minecraft-snapshot"
TIMER = OPS / "tmpserver-minecraft-snapshot.timer"
STAMP = "20261209T090000+0000"
ARCHIVE = f"minecraft-{STAMP}.tar.gz"


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.minecraft = self.root / "minecraft"
        self.cloud = self.root / "cloud"
        self.hdd = self.root / "hdd"
        self.lockdir = self.root / "locks"
        self.bin = self.root / "bin"
        for directory in (self.minecraft / "data", self.cloud, self.hdd, self.lockdir, self.bin):
            directory.mkdir(parents=True)
        (self.minecraft / "data" / "world.txt").write_text("world data\n")
        (self.minecraft / "compose.yml").write_text("services: {}\n")
        (self.hdd / "tmpserver-cloud").symlink_to(self.cloud, target_is_directory=True)
        (self.root / "device").touch()

        source = SCRIPT.read_text()
        replacements = {
            "ROOT=/opt/tmpserver/minecraft": f"ROOT={self.minecraft}",
            "HDD_MOUNT=/mnt/tmpserver-hdd": f"HDD_MOUNT={self.hdd}",
            "CLOUD=/opt/tmpserver/cloud": f"CLOUD={self.cloud}",
            "/dev/disk/by-uuid/$HDD_UUID": str(self.root / "device"),
            "/run/lock/tmpserver-minecraft-snapshot.lock": str(self.lockdir / "snapshot.lock"),
            "/run/lock/tmpserver-minecraft-update.lock": str(self.lockdir / "update.lock"),
            "MAX_WAIT_SECONDS=300": "MAX_WAIT_SECONDS=1",
            "RETRY_SECONDS=30": "RETRY_SECONDS=1",
        }
        for old, new in replacements.items():
            self.assertIn(old, source)
            source = source.replace(old, new)
        self.script = self.root / "snapshot"
        self.script.write_text(source)
        self.mock("findmnt", r'''
            if [[ "$*" == *"$FAKE_HDD"* ]]; then
              printf '%s /dev/fake fuseblk 1:23\n' "$FAKE_HDD"
            else
              printf '%s /dev/fake fuseblk %s\n' "$FAKE_CLOUD" "${FAKE_CLOUD_DEVICE:-1:23}"
            fi
        ''')
        self.mock("blkid", 'echo "${FAKE_UUID:-4C52C2D352C2C146}"')
        self.mock("systemd-escape", 'echo mock.mount')
        self.mock("systemctl", 'exit 0')
        self.mock("date", f'echo "{STAMP}"')
        self.mock("docker", r'''
            mode="${DOCKER_MODE:-running}"
            if [[ "$1" == container ]]; then
              [[ "$mode" != daemon_error ]] || exit 1
              count=0; [[ ! -f "$WORK/list_count" ]] || read -r count < "$WORK/list_count"
              count=$((count + 1)); echo "$count" > "$WORK/list_count"
              [[ "$mode" != absent ]] || exit 0
              [[ "$mode" != absent_starts || "$count" -gt 1 ]] || exit 0
              echo tmpserver-minecraft
            elif [[ "$1" == inspect ]]; then
              [[ "$mode" != inspect_error ]] || exit 1
              count=0; [[ ! -f "$WORK/inspect_count" ]] || read -r count < "$WORK/inspect_count"
              count=$((count + 1)); echo "$count" > "$WORK/inspect_count"
              state=running; [[ "$mode" != stopped ]] || state=exited
              [[ "$mode" != transitional ]] || state=restarting
              started=2026-12-09T00:00:00Z
              [[ "$mode" != restarted || "$count" -lt 2 ]] || started=2026-12-09T09:01:00Z
              printf '%s %s %s\n' abcdef "$state" "$started"
            elif [[ "$1" == exec ]]; then
              command="$4"
              echo "$command" >> "$WORK/actions"
              case "$command" in
                save-off)
                  case "${SAVE_OFF:-ok}" in
                    fail) exit 1;;
                    already) echo 'Saving is already turned off';;
                    already_fail) echo 'Saving is already turned off'; exit 1;;
                    unknown) echo 'Unknown command';;
                    *) echo 'Automatic saving is now disabled';;
                  esac;;
                save-all)
                  case "${SAVE_ALL:-ok}" in
                    fail) exit 1;;
                    unknown) echo 'Unable to save the game';;
                    *) echo 'Saved the game';;
                  esac;;
                save-on)
                  case "${SAVE_ON:-ok}" in
                    fail) exit 1;;
                    already) echo 'Saving is already turned on';;
                    unknown) echo 'Unknown command';;
                    *) echo 'Automatic saving is now enabled';;
                  esac;;
              esac
            else
              exit 1
            fi
        ''')
        self.mock("ln", r'''
            if [[ "${COLLIDE:-}" == archive && "$4" == *.tar.gz ]]; then echo 'existing archive' > "$4"; fi
            if [[ "${COLLIDE:-}" == checksum && "$4" == *.sha256 ]]; then echo 'existing checksum' > "$4"; fi
            exec /usr/bin/ln "$@"
        ''')
        self.mock("sha256sum", r'''
            if [[ "$1" == -c && "${FAIL_READBACK:-}" == 1 ]]; then exit 1; fi
            exec /usr/bin/sha256sum "$@"
        ''')
        self.mock("tar", r'''
            [[ "${FAIL_TAR:-}" != 1 ]] || exit 1
            if [[ "${HOLD_TAR:-}" == 1 ]]; then
              touch "$WORK/tar_waiting"
              trap 'exit 143' TERM
              while :; do sleep 1; done
            fi
            exec /usr/bin/tar "$@"
        ''')
        self.env = os.environ.copy()
        self.env.update({
            "PATH": f"{self.bin}:{self.env['PATH']}",
            "WORK": str(self.root),
            "FAKE_HDD": str(self.hdd),
            "FAKE_CLOUD": str(self.cloud),
        })

    def tearDown(self):
        self.tmp.cleanup()

    def mock(self, name, body):
        path = self.bin / name
        path.write_text("#!/usr/bin/env bash\n" + body + "\n")
        path.chmod(0o755)

    @property
    def destination(self):
        return self.cloud / "minecraft-snapshots"

    def run_snapshot(self, **kwargs):
        return subprocess.run(
            ["bash", str(self.script)], env={**self.env, **kwargs},
            text=True, capture_output=True, timeout=12,
        )

    def actions(self):
        path = self.root / "actions"
        return path.read_text().splitlines() if path.exists() else []

    def assert_no_archive(self):
        self.assertFalse(list(self.destination.glob("*.tar.gz")))

    def test_live_server_archive_is_verified_and_rcon_ordered(self):
        result = self.run_snapshot()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Verified-HDD Minecraft snapshot written", result.stdout)
        self.assertEqual(self.actions(), ["save-off", "save-all", "save-on"])
        archive = self.destination / ARCHIVE
        with tarfile.open(archive, "r:gz") as contents:
            self.assertIn("data/world.txt", contents.getnames())
            self.assertIn("compose.yml", contents.getnames())
        check = subprocess.run(["sha256sum", "-c", f"{ARCHIVE}.sha256"], cwd=self.destination, capture_output=True)
        self.assertEqual(check.returncode, 0)

    def test_confirmed_absent_or_stopped_does_not_use_rcon(self):
        for mode in ("absent", "stopped"):
            with self.subTest(mode=mode):
                result = self.run_snapshot(DOCKER_MODE=mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.actions(), [])
                (self.destination / ARCHIVE).unlink()
                (self.destination / f"{ARCHIVE}.sha256").unlink()

    def test_unknown_docker_state_fails_closed(self):
        for mode in ("daemon_error", "inspect_error", "transitional"):
            with self.subTest(mode=mode):
                result = self.run_snapshot(DOCKER_MODE=mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.actions(), [])
                self.assert_no_archive()

    def test_unverified_hdd_and_wrong_bind_fail_closed(self):
        for options in ({"FAKE_UUID": "WRONG"}, {"FAKE_CLOUD_DEVICE": "8:9"}):
            with self.subTest(options=options):
                result = self.run_snapshot(**options)
                self.assertNotEqual(result.returncode, 0)
                self.assert_no_archive()
                self.assertEqual(self.actions(), [])

    def test_same_device_wrong_cloud_directory_fails_closed(self):
        (self.hdd / "tmpserver-cloud").unlink()
        (self.hdd / "tmpserver-cloud").mkdir()
        result = self.run_snapshot()
        self.assertNotEqual(result.returncode, 0)
        self.assert_no_archive()
        self.assertEqual(self.actions(), [])

    def test_symlink_snapshot_directory_is_refused(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        self.destination.symlink_to(elsewhere, target_is_directory=True)
        result = self.run_snapshot()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(elsewhere.iterdir()), [])
        self.assertEqual(self.actions(), [])

    def test_failed_or_unconfirmed_rcon_is_not_published_and_resumes(self):
        for name, value, actions in (
            ("SAVE_OFF", "fail", ["save-off", "save-on"]),
            ("SAVE_OFF", "unknown", ["save-off", "save-on"]),
            ("SAVE_ALL", "fail", ["save-off", "save-all", "save-on"]),
            ("SAVE_ALL", "unknown", ["save-off", "save-all", "save-on"]),
            ("SAVE_ON", "already", ["save-off", "save-all", "save-on"]),
            ("SAVE_ON", "fail", ["save-off", "save-all", "save-on", "save-on"]),
        ):
            with self.subTest(name=name, value=value):
                (self.root / "actions").unlink(missing_ok=True)
                result = self.run_snapshot(**{name: value})
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.actions(), actions)
                self.assert_no_archive()

    def test_already_disabled_saves_are_not_reenabled(self):
        for response in ("already", "already_fail"):
            with self.subTest(response=response):
                (self.root / "actions").unlink(missing_ok=True)
                result = self.run_snapshot(SAVE_OFF=response)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.actions(), ["save-off"])
                self.assert_no_archive()

    def test_tar_failure_resumes_saving(self):
        result = self.run_snapshot(FAIL_TAR="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.actions(), ["save-off", "save-all", "save-on"])
        self.assert_no_archive()

    def test_term_during_copy_attempts_to_resume_saving(self):
        process = subprocess.Popen(
            ["bash", str(self.script)], env={**self.env, "HOLD_TAR": "1"},
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 8
            while not (self.root / "tar_waiting").exists() and time.monotonic() < deadline:
                if process.poll() is not None:
                    break
                time.sleep(0.05)
            self.assertTrue((self.root / "tar_waiting").exists())
            os.killpg(process.pid, signal.SIGTERM)
            process.communicate(timeout=8)
            self.assertNotEqual(process.returncode, 0)
            self.assertEqual(self.actions(), ["save-off", "save-all", "save-on"])
            self.assert_no_archive()
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()

    def test_container_restart_or_start_during_copy_aborts(self):
        for mode in ("restarted", "absent_starts"):
            with self.subTest(mode=mode):
                for filename in ("actions", "inspect_count", "list_count"):
                    (self.root / filename).unlink(missing_ok=True)
                result = self.run_snapshot(DOCKER_MODE=mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("changed during the snapshot", result.stderr)
                self.assert_no_archive()

    def test_existing_archive_and_checksum_are_never_replaced(self):
        self.destination.mkdir()
        for name in (ARCHIVE, f"{ARCHIVE}.sha256"):
            with self.subTest(name=name):
                target = self.destination / name
                target.write_text("keep me")
                result = self.run_snapshot()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(target.read_text(), "keep me")
                target.unlink()

    def test_publication_collision_is_atomic_and_preserved(self):
        for collision in ("archive", "checksum"):
            with self.subTest(collision=collision):
                result = self.run_snapshot(COLLIDE=collision)
                self.assertNotEqual(result.returncode, 0)
                target = self.destination / (ARCHIVE if collision == "archive" else f"{ARCHIVE}.sha256")
                self.assertEqual(target.read_text(), f"existing {collision}\n")
                for item in self.destination.iterdir():
                    item.unlink()

    def test_checksum_readback_failure_leaves_published_files_for_inspection(self):
        result = self.run_snapshot(FAIL_READBACK="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checksum verification failed", result.stderr)
        self.assertTrue((self.destination / ARCHIVE).is_file())
        self.assertTrue((self.destination / f"{ARCHIVE}.sha256").is_file())
        self.assertNotIn("Verified-HDD Minecraft snapshot written", result.stdout)

    def test_snapshot_and_updater_locks_refuse_overlap(self):
        for name in ("snapshot.lock", "update.lock"):
            with self.subTest(name=name):
                with (self.lockdir / name).open("w") as held:
                    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    result = self.run_snapshot()
                    self.assertNotEqual(result.returncode, 0)
                    self.assert_no_archive()
                    self.assertEqual(self.actions(), [])


class TimerTests(unittest.TestCase):
    def test_timer_schedule_and_persistence(self):
        timer = TIMER.read_text()
        self.assertIn("OnCalendar=*-*-* 09:00:00 Europe/London", timer)
        self.assertIn("Persistent=true", timer)
        self.assertNotIn("22:00", timer)

    def test_london_schedule_tracks_both_clock_changes(self):
        for base, expected in (
            ("2026-03-28 12:00:00 UTC", "Sun 2026-03-29 08:00:00 UTC"),
            ("2026-10-24 12:00:00 UTC", "Sun 2026-10-25 09:00:00 UTC"),
        ):
            with self.subTest(base=base):
                result = subprocess.run(
                    ["systemd-analyze", "calendar", f"--base-time={base}",
                     "*-*-* 09:00:00 Europe/London"],
                    text=True, capture_output=True, check=True,
                )
                self.assertIn(expected, result.stdout)


if __name__ == "__main__":
    unittest.main()
