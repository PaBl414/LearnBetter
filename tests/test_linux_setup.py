import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from server.account_backup import export_accounts, restore_accounts
from server.account_keys import default_data_dir, installation_key, installation_key_path
from server.accounts import Accounts
from server.network import linux_neighbor_mac


@unittest.skipUnless(sys.platform == "linux", "Linux file permissions")
class LinuxStorageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "XDG_DATA_HOME": str(self.root / "data"),
            "XDG_CONFIG_HOME": str(self.root / "config"),
        }))
        self.data = default_data_dir()
        self.data.mkdir(parents=True)

    def test_key_persistence_and_permissions(self):
        key = installation_key(self.data)
        path = installation_key_path(self.data)
        self.assertEqual(self.data, self.root / "data" / "LernBetter")
        self.assertTrue(path.is_relative_to(self.root / "config"))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(installation_key(self.data), key)
        path.chmod(0o644)
        with self.assertRaises(OSError):
            installation_key(self.data)

    def test_restore_writes_private_key_for_the_new_location(self):
        source = Accounts(self.data)
        backup = self.root / "accounts.lbaccounts"
        export_accounts(source, backup, "sample-backup-password")
        restored = restore_accounts(backup, self.root, "sample-backup-password")
        self.assertEqual(Accounts(restored).key, source.key)
        self.assertEqual(stat.S_IMODE(restored.stat().st_mode), 0o700)


class NeighbourTests(unittest.TestCase):
    def test_accepts_only_an_unambiguous_cached_mac(self):
        from ipaddress import ip_address
        from subprocess import CompletedProcess

        with patch("server.network.subprocess.run") as run:
            run.return_value = CompletedProcess([], 0, stdout=b"""[
                {"dst":"192.168.1.2","lladdr":"00:11:22:33:44:55","state":["STALE"]},
                {"dst":"192.168.1.2","lladdr":"00:11:22:33:44:99","state":["FAILED"]},
                {"dst":"192.168.1.3","lladdr":"00:11:22:33:44:99","state":["REACHABLE"]}
            ]""")
            self.assertEqual(linux_neighbor_mac(ip_address("192.168.1.2")), "00:11:22:33:44:55")
            self.assertEqual(run.call_args.args[0], ["ip", "-4", "-j", "neigh", "show", "to", "192.168.1.2"])
