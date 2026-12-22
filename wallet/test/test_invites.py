"""Private links, with no network. Run: python -m unittest discover -s test"""

import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from invites import Refused, Store  # noqa: E402

ONE, TWO = b"\1" * 32, b"\2" * 32


class Invites(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "wallet.db"
        self.store = Store(str(self.path))

    def make(self, code, passkey="aa", wallet="CWALLET"):
        self.store.start_wallet(self.store.invite(code), passkey, "tx-" + passkey)
        self.store.finish_wallet(passkey, wallet, 5)

    def refused(self, code):
        with self.assertRaises(Refused):
            self.store.invite(code)

    def test_survives_restart_and_is_hashed(self):
        code = self.store.new_invite("Asha", ONE, "link", False)
        again = Store(str(self.path))
        self.assertEqual(again.invite(code)["supplier"], "Asha")
        on_disk = b"".join(f.read_bytes() for f in Path(self.folder.name).iterdir())
        self.assertNotIn(code.encode(), on_disk)
        self.assertEqual(self.path.stat().st_mode & 0o077, 0)

    def test_expires(self):
        self.refused(self.store.new_invite("Asha", ONE, "link", False, seconds=-1))

    def test_unknown(self):
        self.refused("x" * 32)

    def test_one_wallet_and_one_confirmation(self):
        code = self.store.new_invite("Asha", ONE, "link", False)
        stale = self.store.invite(code)
        self.make(code)
        with self.assertRaises(Refused):
            self.store.start_wallet(stale, "bb", "tx-bb")
        self.assertIsNone(self.store.wallet("bb"))
        invite = self.store.invite(code)
        self.store.confirm(invite, "signed")
        self.refused(code)
        with self.assertRaises(Refused):
            self.store.confirm(invite, "signed again")
        self.assertEqual(self.store.wallet("aa")["signed_link"], "signed")

    def test_new_link_cancels_the_old_for_that_supplier_only(self):
        other = self.store.new_invite("Bo", TWO, "link", False)
        old = self.store.new_invite("Asha", ONE, "link", False)
        new = self.store.new_invite("Asha", ONE, "link", False)
        self.refused(old)
        self.assertEqual(self.store.invite(new)["payee"], ONE.hex())
        self.assertEqual(self.store.invite(other)["payee"], TWO.hex())

    def test_unfinished_wallet_is_kept_unless_fresh_or_change(self):
        self.make(self.store.new_invite("Asha", ONE, "link", False))
        for kind, fresh, expected in (("link", False, "aa"), ("link", True, None), ("change", False, None)):
            code = self.store.new_invite("Asha", ONE, kind, fresh)
            self.assertEqual(self.store.invite(code)["passkey"], expected)

    def test_wallet_that_never_reached_the_network_frees_the_link(self):
        code = self.store.new_invite("Asha", ONE, "link", False)
        self.store.start_wallet(self.store.invite(code), "aa", "tx")
        self.store.drop_wallet("aa")
        self.make(code, "bb")
        self.store.drop_wallet("bb")  # a finished wallet is never dropped
        self.assertEqual(self.store.wallet("bb")["wallet"], "CWALLET")

    def test_site_name_change_is_refused_until_accepted(self):
        self.store.check_site("old.example", False)
        self.make(self.store.new_invite("Asha", ONE, "link", False))
        with self.assertRaisesRegex(Refused, "1 supplier wallets"):
            self.store.check_site("new.example", False)
        self.store.check_site("new.example", True)
        self.store.check_site("new.example", False)
        self.assertEqual(self.store._one("SELECT count(*) AS n FROM wallets")["n"], 1)
        self.assertLess(time.time() - 5, self.store.wallet("aa")["sent_at"])


if __name__ == "__main__":
    unittest.main()
