import json
import unittest
from pathlib import Path

from ww_runner import launcher
from ww_runner.settings import Account, WavesCredentials
from ww_runner.status import Status, StatusError, parse_waves, read_launcher, read_status, read_waves

FIXTURES = Path(__file__).parent / "fixtures"
APPDATA = str(FIXTURES / "appdata")  # made-up launcher caches

CN = Account(name="cn", server="cn")
US = Account(name="us", server="global", region="America")


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def fake_api(prefix="", role_answers=None):
    """A ``post`` that answers from the offline fixtures instead of the network."""
    answers = list(role_answers or [])

    def post(url, body):
        if url.endswith("queryPlayerInfo"):
            return fixture(prefix + "queryPlayerInfo.json")
        return answers.pop(0) if answers else fixture(prefix + "queryRole.json")

    return post


class LauncherTests(unittest.TestCase):
    def test_logins_are_decoded_from_the_cache(self):
        cn, = launcher.find_logins("cn", APPDATA)
        self.assertEqual((cn.server, cn.cuid, cn.oauth_code), ("cn", "900000001", "11111111-2222-3333-4444-555555555555"))
        self.assertEqual({login.server for login in launcher.find_logins(root=APPDATA)}, {"cn", "global"})
        self.assertEqual(launcher.find_logins(root=str(FIXTURES / "nowhere")), [])

    def test_the_call_goes_to_the_servers_own_host(self):
        seen = []

        def post(url, body):
            seen.append((url, body))
            return fixture("queryPlayerInfo.json")

        login, = launcher.find_logins("global", APPDATA)
        self.assertIn("America", launcher.regions(login, post))
        self.assertEqual(seen, [(launcher.SERVERS["global"][1] + "/game/queryPlayerInfo", {"oauthCode": login.oauth_code})])

    def test_global_fixture(self):
        expected = json.loads(fixture("queryRole.json")["data"]["America"])["Base"]
        status = read_launcher(US, root=APPDATA, post=fake_api())
        self.assertEqual(status.stamina, expected["Energy"])
        self.assertEqual(status.backup, expected["StoreEnergy"])
        self.assertEqual(status.daily_points, expected["Liveness"])
        self.assertEqual((status.region, status.source), ("America", "launcher"))

    def test_cn_fixture_finds_the_only_region(self):
        expected = json.loads(fixture("cn_queryRole.json")["data"]["China"])["Base"]
        status = read_launcher(CN, root=APPDATA, post=fake_api("cn_"))
        self.assertEqual((status.stamina, status.region), (expected["Energy"], "China"))

    def test_retry_answer_is_polled_again(self):
        factory = fake_api(role_answers=[fixture("retry.json"), fixture("queryRole.json")])
        self.assertEqual(read_launcher(US, root=APPDATA, post=factory).source, "launcher")

    def test_expired_login(self):
        factory = fake_api(role_answers=[fixture("invalidToken.json")])
        with self.assertRaisesRegex(StatusError, "expired"):
            read_launcher(US, root=APPDATA, post=factory)

    def test_wrong_region_and_no_login(self):
        asia = Account(name="x", server="global", region="Asia")
        with self.assertRaisesRegex(StatusError, "Asia"):
            read_launcher(asia, root=APPDATA, post=fake_api())
        with self.assertRaisesRegex(StatusError, "log in"):
            read_launcher(US, root=str(FIXTURES / "nowhere"), post=fake_api())


class WavesTests(unittest.TestCase):
    GOOD = {"code": 200, "data": json.dumps({
        "energyData": {"cur": 120}, "storeEnergyData": {"cur": 30}, "livenessData": {"cur": 100},
    })}

    def test_parse(self):
        status = parse_waves(self.GOOD)
        self.assertEqual((status.stamina, status.backup, status.daily_points, status.source), (120, 30, 100, "waves"))

    def test_refused_or_incomplete(self):
        for response in ({"code": 220, "msg": "login expired"}, {"code": 200, "data": {}}, {"code": 200, "data": "x"}):
            with self.subTest(response=response), self.assertRaises(StatusError):
                parse_waves(response)

    def test_credentials_are_sent_and_required(self):
        sent = {}

        def post(url, headers, form):
            sent.update(headers=headers, form=form)
            return self.GOOD

        account = Account(name="cn", server="cn", waves=WavesCredentials("123", "tok", "dev"))
        read_waves(account, post=post)
        self.assertEqual((sent["headers"]["token"], sent["headers"]["did"], sent["form"]["roleId"]), ("tok", "dev", "123"))
        with self.assertRaisesRegex(StatusError, "credentials"):
            read_waves(CN, post=post)


class FallbackOrderTests(unittest.TestCase):
    def setUp(self):
        self.calls = []

    def reader(self, name, result):
        def read(account):
            self.calls.append(name)
            if isinstance(result, Exception):
                raise result
            return result
        read.__name__ = f"read_{name}"
        return read

    def test_first_source_wins(self):
        good = Status(1, 2, 3, "China", "launcher", None)
        status, notes = read_status(CN, [self.reader("launcher", good), self.reader("waves", good)])
        self.assertEqual((self.calls, notes, status), (["launcher"], [], good))

    def test_falls_back_and_says_why(self):
        good = Status(1, 2, 3, "China", "waves", None)
        status, notes = read_status(CN, [self.reader("launcher", StatusError("boom")), self.reader("waves", good)])
        self.assertEqual(self.calls, ["launcher", "waves"])
        self.assertEqual((status.source, notes), ("waves", ["launcher: boom"]))

    def test_all_fail(self):
        readers = [self.reader("launcher", OSError("offline")), self.reader("waves", StatusError("none"))]
        with self.assertRaisesRegex(StatusError, "launcher: offline; waves: none"):
            read_status(CN, readers)


if __name__ == "__main__":
    unittest.main()
