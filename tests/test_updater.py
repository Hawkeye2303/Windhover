"""The updater (v0.75.0, src/windhover/updater.py, ui/update_jobs.py, About's Updates panel;
docs/installer.md "Updates"): Ed25519, the signed manifest, GitHub's latest release, the
checked download, the daily check, and that only the updater may reach GitHub.
No test reaches the network (tests/__init__.py); GitHub is a fake transport here."""
import dataclasses
import hashlib
import json
import tempfile
import time
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import tests
from tests import system_fakes
from windhover import APP_NAME, APP_VERSION, ed25519, updater
from windhover.pricing.http import (project_agent, ALLOWED_HOSTS, NAME_SOURCE_HOSTS, PICTURE_HOSTS,
                                    UPDATE_HOSTS, HttpError, HttpResponse, check_request)
from windhover.system.windows import updates

SRC = Path(__file__).resolve().parent.parent / "src" / "windhover"
SEED = bytes(range(32))                      # a test key, never the release key
PUBLIC = ed25519.public_key(SEED).hex()
SLUG = "owner/app"
NEXT = "9.8.7"


def answer(status=200, body=b"", headers=None) -> HttpResponse:
    if not isinstance(body, bytes):
        body = json.dumps(body).encode("utf-8")
    return HttpResponse(status, {k.lower(): v for k, v in (headers or {}).items()}, body)


class FakeGitHub:
    """Answers by address; applies the real guard with UPDATE_HOSTS; records each request.
    `download` writes the body to the file like UrllibTransport.download."""

    def __init__(self, routes: dict):
        self.routes = dict(routes)
        self.requests: list[tuple[str, dict]] = []

    def _answer(self, url, headers):
        check_request(url, headers, UPDATE_HOSTS)
        self.requests.append((url, dict(headers)))
        if url not in self.routes:
            raise AssertionError(f"unexpected request: {url}")
        found = self.routes[url]
        if isinstance(found, Exception):
            raise found
        return found

    def send(self, method, url, headers, body):
        assert method == "GET" and body is None
        return self._answer(url, headers)

    def download(self, url, headers, dest, max_bytes, progress=None, cancelled=None):
        response = self._answer(url, headers)
        if response.status == 200:
            if cancelled is not None and cancelled():
                Path(dest).unlink(missing_ok=True)
                raise HttpError("cancelled")
            if len(response.body) > max_bytes:
                raise HttpError("too large")
            Path(dest).write_bytes(response.body)
            if progress is not None:
                progress(len(response.body), len(response.body))
        return response


def release_files(version=NEXT, installer=b"MZ fake installer", seed=SEED):
    names = updater.asset_names(version)
    manifest = updater.manifest_bytes(version, names.installer, len(installer),
                                      hashlib.sha256(installer).hexdigest())
    signature = ed25519.sign(seed, manifest).hex().encode("ascii")
    return names, installer, manifest, signature


def github_release(version=NEXT, slug=SLUG, names=None, body="Fixed things.\nNew things."):
    names = names or updater.asset_names(version)
    base = f"https://github.com/{slug}/releases/download/v{version}/"
    return {"tag_name": f"v{version}", "body": body,
            "html_url": f"https://github.com/{slug}/releases/tag/v{version}",
            "assets": [{"name": n, "browser_download_url": base + n}
                       for n in (names.installer, names.manifest, names.signature)]}


def routes_for(version=NEXT, slug=SLUG, installer=b"MZ fake installer", redirect=True,
               served=None):
    """The API answer plus the three files, each behind GitHub's redirect to its file host."""
    names, installer, manifest, signature = release_files(version, installer)
    api = updater.API.format(slug=slug)
    routes = {api: answer(200, github_release(version, slug, names))}
    base = f"https://github.com/{slug}/releases/download/v{version}/"
    for name, data in ((names.installer, served if served is not None else installer),
                       (names.manifest, manifest), (names.signature, signature)):
        if redirect:
            target = f"https://release-assets.githubusercontent.com/x/{name}?sig=abc"
            routes[base + name] = answer(302, headers={"Location": target})
            routes[target] = answer(200, data)
        else:
            routes[base + name] = answer(200, data)
    return routes


class Ed25519Tests(unittest.TestCase):
    def test_rfc8032_vectors(self):
        cases = (  # RFC 8032 section 7.1, tests 1 and 2
            ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
             "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
             "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
             "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
            ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
             "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
             "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
             "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"))
        for seed, public, message, signature in cases:
            seed, message = bytes.fromhex(seed), bytes.fromhex(message)
            self.assertEqual(ed25519.public_key(seed).hex(), public)
            self.assertEqual(ed25519.sign(seed, message).hex(), signature)
            self.assertTrue(ed25519.is_valid(bytes.fromhex(public), message,
                                             bytes.fromhex(signature)))

    def test_changed_message_or_signature_is_refused(self):
        signature = ed25519.sign(SEED, b"message")
        public = bytes.fromhex(PUBLIC)
        self.assertTrue(ed25519.is_valid(public, b"message", signature))
        self.assertFalse(ed25519.is_valid(public, b"messagE", signature))
        bad = bytes([signature[0] ^ 1]) + signature[1:]
        self.assertFalse(ed25519.is_valid(public, b"message", bad))
        self.assertFalse(ed25519.is_valid(public, b"message", signature[:63]))
        self.assertFalse(ed25519.is_valid(public[:31], b"message", signature))

    def test_the_built_in_key_is_a_public_key(self):
        self.assertRegex(updater.RELEASE_PUBLIC_KEY, r"^[0-9a-f]{64}$")
        self.assertNotEqual(updater.RELEASE_PUBLIC_KEY, PUBLIC)


class ManifestTests(unittest.TestCase):
    def test_a_signed_manifest_is_accepted(self):
        names, installer, manifest, signature = release_files()
        info = updater.check_manifest(manifest, signature, NEXT, PUBLIC)
        self.assertEqual((info["app"], info["version"], info["file"], info["size"]),
                         (APP_NAME, NEXT, names.installer, len(installer)))

    def test_refused_when_tampered_or_signed_by_another_key(self):
        names, installer, manifest, signature = release_files()
        tampered = manifest.replace(b'"size":', b'"size":1')
        with self.assertRaises(updater.UpdateError):
            updater.check_manifest(tampered, signature, NEXT, PUBLIC)
        other = ed25519.sign(bytes(32), manifest).hex().encode()
        with self.assertRaises(updater.UpdateError):
            updater.check_manifest(manifest, other, NEXT, PUBLIC)
        with self.assertRaises(updater.UpdateError):   # the real key didn't sign it
            updater.check_manifest(manifest, signature, NEXT)
        with self.assertRaises(updater.UpdateError):
            updater.check_manifest(manifest, b"not hex", NEXT, PUBLIC)

    def test_refused_for_another_version(self):
        _, _, manifest, signature = release_files("9.9.9")
        with self.assertRaises(updater.UpdateError):
            updater.check_manifest(manifest, signature, NEXT, PUBLIC)


class VersionTests(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(updater.parse_version("v1.2.3"), (1, 2, 3))
        self.assertIsNone(updater.parse_version("latest"))
        self.assertTrue(updater.is_newer("0.10.0", "0.9.9"))
        self.assertFalse(updater.is_newer("0.9.9", "0.10.0"))
        self.assertFalse(updater.is_newer(APP_VERSION))
        self.assertFalse(updater.is_newer("nonsense"))

    def test_builds_between_releases_have_a_fourth_part(self):
        """CLAUDE.md section 6 (1.0.0): 1.0.X for a published release, 1.0.X.Y between."""
        self.assertEqual(updater.parse_version("v1.0.1"), (1, 0, 1))      # asset names: as is
        self.assertEqual(updater.parse_version("1.0.0.3"), (1, 0, 0, 3))
        self.assertTrue(updater.is_newer("1.0.1", "1.0.0.3"))
        self.assertTrue(updater.is_newer("1.0.0.3", "1.0.0"))
        self.assertFalse(updater.is_newer("1.0.1", "1.0.1.0"))
        self.assertFalse(updater.is_newer("1.0.0", "1.0.0.2"))
        self.assertIsNone(updater.parse_version("1.0.0.0.1"))

    def test_repository_is_one_setting_in_any_spelling(self):
        for text in ("owner/app", "https://github.com/owner/app", "github.com/owner/app/",
                     "https://github.com/owner/app.git"):
            self.assertEqual(updater.repository_slug(text), "owner/app", text)
        for text in ("", "owner", "https://example.com/owner/app", "a/b/c"):
            with self.assertRaises(ValueError, msg=text):
                updater.repository_slug(text)

    def test_daily_check_is_due_after_a_day(self):
        now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        self.assertTrue(updater.due("", now))
        self.assertTrue(updater.due("garbage", now))
        self.assertFalse(updater.due((now - timedelta(hours=23)).isoformat(), now))
        self.assertTrue(updater.due((now - timedelta(hours=24)).isoformat(), now))
        self.assertFalse(updater.due("2026-12-10T11:00:00", now))   # no zone: UTC


class LatestReleaseTests(unittest.TestCase):
    def check(self, routes):
        via = FakeGitHub(routes)
        return updater.latest_release(SLUG, via), via

    def test_one_request_with_the_honest_user_agent(self):
        release, via = self.check(routes_for())
        self.assertEqual(release.version, NEXT)
        self.assertIn("New things.", release.notes)
        self.assertEqual(release.page, f"https://github.com/{SLUG}/releases/tag/v{NEXT}")
        self.assertEqual(len(via.requests), 1)
        url, headers = via.requests[0]
        self.assertEqual(url, f"https://api.github.com/repos/{SLUG}/releases/latest")
        self.assertIn(APP_VERSION, headers["User-Agent"])
        # 1.0.16.43: the project's page, never the contact set in Settings
        self.assertEqual(headers["User-Agent"], project_agent())
        self.assertNotIn("Mozilla", headers["User-Agent"])
        self.assertNotIn("Cookie", headers)

    def test_private_or_missing_repository(self):
        api = updater.API.format(slug=SLUG)
        with self.assertRaisesRegex(updater.UpdateError, "^Couldn't check for updates"):
            self.check({api: answer(404, {"message": "Not Found"})})

    def test_rate_limit_says_when(self):
        api = updater.API.format(slug=SLUG)
        with self.assertRaisesRegex(updater.UpdateError, "60 s"):
            self.check({api: answer(429, headers={"Retry-After": "60"})})
        with self.assertRaisesRegex(updater.UpdateError, "try again after"):
            self.check({api: answer(403, headers={"X-RateLimit-Reset": str(int(time.time()))})})

    def test_network_error(self):
        api = updater.API.format(slug=SLUG)
        with self.assertRaisesRegex(updater.UpdateError, "couldn't be reached"):
            self.check({api: HttpError("network error: offline")})

    def test_a_release_without_its_signed_files_is_not_offered(self):
        api = updater.API.format(slug=SLUG)
        data = github_release()
        data["assets"] = data["assets"][:1]
        with self.assertRaisesRegex(updater.UpdateError, "signed files"):
            self.check({api: answer(200, data)})

    def test_files_elsewhere_are_not_offered(self):
        api = updater.API.format(slug=SLUG)
        data = github_release()
        data["assets"][0]["browser_download_url"] = "https://github.com/other/repo/x.exe"
        with self.assertRaisesRegex(updater.UpdateError, "somewhere else"):
            self.check({api: answer(200, data)})

    def test_tag_that_is_not_a_version(self):
        api = updater.API.format(slug=SLUG)
        data = github_release()
        data["tag_name"] = "nightly"
        with self.assertRaisesRegex(updater.UpdateError, "isn't a version"):
            self.check({api: answer(200, data)})


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.folder = Path(self._dir.name) / "updates"
        patcher = mock.patch.object(updater, "RELEASE_PUBLIC_KEY", PUBLIC)
        patcher.start()
        self.addCleanup(patcher.stop)

    def get(self, routes, **kw):
        via = FakeGitHub(routes)
        release = updater.latest_release(SLUG, via)
        return updater.download(release, self.folder, via, **kw), via

    def test_checked_download_through_redirects(self):
        seen = []
        path, via = self.get(routes_for(), progress=lambda d, t: seen.append((d, t)))
        self.assertEqual(path.name, updater.asset_names(NEXT).installer)
        self.assertEqual(path.read_bytes(), b"MZ fake installer")
        self.assertTrue(seen)
        self.assertEqual([p.name for p in self.folder.iterdir()], [path.name])
        hosts = {url.split("/")[2] for url, _ in via.requests}
        self.assertLessEqual(hosts, UPDATE_HOSTS)

    def test_a_changed_installer_is_deleted_and_not_run(self):
        served = b"MZ evil installer"   # same size, other bytes
        with self.assertRaisesRegex(updater.UpdateError, "SHA-256"):
            self.get(routes_for(served=served))
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_a_larger_installer_is_refused(self):
        with self.assertRaises(updater.UpdateError):
            self.get(routes_for(served=b"MZ fake installer and more"))
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_bad_signature_downloads_no_installer(self):
        routes = routes_for()
        names = updater.asset_names(NEXT)
        sig = next(u for u in routes if f"/{names.signature}?" in u)
        routes[sig] = answer(200, ed25519.sign(bytes(32), b"x").hex().encode())
        with self.assertRaisesRegex(updater.UpdateError, "signature"):
            self.get(routes)
        self.assertFalse(self.folder.exists() and any(self.folder.iterdir()))

    def test_cancel(self):
        with self.assertRaisesRegex(updater.UpdateError, "cancelled"):
            self.get(routes_for(redirect=False), cancelled=lambda: True)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_old_installers_and_parts_are_removed(self):
        self.folder.mkdir()
        old = self.folder / f"{APP_NAME}-0.1.0-setup.exe"
        same = self.folder / f"{APP_NAME}-{APP_VERSION}-setup.exe"
        part = self.folder / f"{APP_NAME}-{NEXT}-setup.exe.part"
        newer = self.folder / f"{APP_NAME}-{NEXT}-setup.exe"
        other = self.folder / "notes.txt"
        for p in (old, same, part, newer, other):
            p.write_bytes(b"x")
        removed = updater.remove_old(self.folder)
        self.assertEqual(set(removed), {old, same, part})
        self.assertTrue(newer.exists() and other.exists())

    def test_four_part_installers_are_removed_too(self):
        """1.0.0.1: 1.0.0.Y installers (the pattern knew only three parts)."""
        self.folder.mkdir()
        names = ["1.0.0", "1.0.0.1", "1.0.0.2", "1.0.1"]
        for v in names:
            (self.folder / f"{APP_NAME}-{v}-setup.exe").write_bytes(b"x")
        (self.folder / f"{APP_NAME}-1.0.0.3-setup.exe.part").write_bytes(b"x")
        removed = {p.name for p in updater.remove_old(self.folder, current="1.0.0.1")}
        self.assertEqual(removed, {f"{APP_NAME}-1.0.0-setup.exe", f"{APP_NAME}-1.0.0.1-setup.exe",
                                   f"{APP_NAME}-1.0.0.3-setup.exe.part"})


class InstallerLaunchTests(unittest.TestCase):
    """Windows' start of the installer, with the process faked, and the app's use of it."""

    def test_runs_silently_as_an_update_outside_our_job(self):
        calls = []
        updates.start_installer(Path("C:/x/setup.exe"),
                                lambda cmd, **kw: calls.append((cmd, kw)))
        cmd, kw = calls[0]
        self.assertEqual(cmd[1:], ["/SILENT", "/UPDATE=1", "/NORESTART"])
        self.assertTrue(kw["creationflags"] & updates.CREATE_BREAKAWAY_FROM_JOB)
        self.assertTrue(kw["creationflags"] & updates.DETACHED_PROCESS)

    def test_falls_back_inside_a_job_that_refuses_breaking_away(self):
        calls = []

        def popen(cmd, **kw):
            calls.append(kw["creationflags"])
            if kw["creationflags"] & updates.CREATE_BREAKAWAY_FROM_JOB:
                raise PermissionError("access denied")

        updates.start_installer(Path("C:/x/setup.exe"), popen)
        self.assertEqual(len(calls), 2)
        self.assertFalse(calls[1] & updates.CREATE_BREAKAWAY_FROM_JOB)

    def test_the_app_uses_the_systems_part(self):
        started = []
        system_fakes.use(self, updates=types.SimpleNamespace(start_installer=started.append))
        updater.launch_installer(Path("C:/x/setup.exe"))
        self.assertEqual(started, [Path("C:/x/setup.exe")])

    def test_a_system_without_an_installer_opens_the_release_page(self):
        system_fakes.use(self, "updates")
        with mock.patch("sys.frozen", True, create=True):
            self.assertFalse(updater.can_install())
        self.assertRaises(OSError, updater.launch_installer, Path("x"))

    def test_only_the_installed_app_installs(self):
        system_fakes.use(self, updates=updates)   # Windows', on every system
        self.assertFalse(updater.can_install())   # tests run from source
        with mock.patch("sys.frozen", True, create=True):
            self.assertTrue(updater.can_install())


class HostRuleTests(unittest.TestCase):
    """GitHub (UPDATE_HOSTS) only through the updater's transport, and only the update
    check's and download's jobs use the updater (CLAUDE.md section 1)."""

    def test_update_hosts_are_separate(self):
        self.assertEqual(updater.transport().allowed, UPDATE_HOSTS)
        for other in (ALLOWED_HOSTS, NAME_SOURCE_HOSTS, PICTURE_HOSTS):
            self.assertFalse(UPDATE_HOSTS & other)
        self.assertEqual(UPDATE_HOSTS, {"api.github.com", "github.com",
                                        "objects.githubusercontent.com",
                                        "release-assets.githubusercontent.com"})

    def test_only_the_updater_names_the_hosts(self):
        users = {str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
                 if "UPDATE_HOSTS" in p.read_text(encoding="utf-8")}
        self.assertEqual(users, {str(Path("pricing") / "http.py"), "updater.py"})
        for path in SRC.rglob("*.py"):
            if "api.github.com" in path.read_text(encoding="utf-8"):
                self.assertIn(path.name, ("updater.py", "http.py", "reads.py"), path)

    def test_only_the_jobs_reach_the_network(self):
        callers = {str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
                   if any(f"updater.{f}(" in p.read_text(encoding="utf-8")
                          for f in ("latest_release", "download", "transport"))}
        self.assertEqual(callers, {str(Path("ui") / "update_jobs.py")})
        app = (SRC / "ui" / "app.py").read_text(encoding="utf-8")
        self.assertEqual(app.count("UpdateCheckJob("), 1)
        self.assertEqual(app.count("UpdateDownloadJob("), 1)

    def test_settings_keys_defaults(self):
        """1.0.0 (the maintainer's release prompt): the check at start is on by default; since
        1.0.2 (the maintainer's decision of 2026-12-16) against the public source repository's
        own releases, no longer the releases repository; a saved choice is kept."""
        from windhover import OLD_UPDATE_REPOSITORY, REPOSITORY_URL, UPDATE_REPOSITORY
        from windhover.config.settings import Settings
        s = Settings()
        self.assertTrue(s.update_check_daily)
        self.assertEqual(updater.repository_slug(UPDATE_REPOSITORY),
                         updater.repository_slug(REPOSITORY_URL))
        self.assertEqual(updater.DEFAULT_REPOSITORY, UPDATE_REPOSITORY)
        self.assertEqual(updater.repository_slug(OLD_UPDATE_REPOSITORY),
                         updater.repository_slug(REPOSITORY_URL) + "-releases")
        with tempfile.TemporaryDirectory() as folder:   # a saved "off" stays off
            path = Path(folder) / "settings.json"
            path.write_text(json.dumps({"update_check_daily": False}), encoding="utf-8")
            self.assertIs(Settings.load(path).update_check_daily, False)
        self.assertEqual((s.update_last_check, s.update_repository), ("", ""))
        self.assertTrue(s.update_check_periodic)   # 1.0.4.5: on by default

    def test_the_new_key_backs_the_settings_up_first(self):
        """1.0.4.5: a file saved by 1.0.4 (no update_check_periodic) is copied to backups/
        before the first save that adds the key, once."""
        from windhover.config.settings import Settings
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            Settings().save(path)
            for name in (path, path.with_name("settings.full.json")):
                data = json.loads(name.read_text(encoding="utf-8"))
                data.pop("update_check_periodic", None)   # as 1.0.4 writes it
                name.write_text(json.dumps(data), encoding="utf-8")
            Settings.load(path).save(path)
            backups = sorted(p.name for p in (Path(folder) / "backups").iterdir()
                             if "1.0.4.5" in p.name)
            self.assertEqual(len(backups), 2)   # settings.json and settings.full.json
            self.assertTrue(json.loads(path.read_text(encoding="utf-8"))["update_check_periodic"])

    def test_the_notified_version_backs_the_settings_up_first(self):
        """1.0.4.6: a file without update_notified_version (as 1.0.4 and 1.0.4.5 write it)
        is copied to backups/ before the first save that adds the key, once; a file that
        has it is read back."""
        from windhover.config.settings import Settings
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            Settings().save(path)
            for name in (path, path.with_name("settings.full.json")):
                data = json.loads(name.read_text(encoding="utf-8"))
                data.pop("update_notified_version", None)
                name.write_text(json.dumps(data), encoding="utf-8")
            settings = Settings.load(path)
            self.assertEqual(settings.update_notified_version, "")
            settings.update_notified_version = "1.0.5"
            settings.save(path)
            backups = sorted(p.name for p in (Path(folder) / "backups").iterdir()
                             if "1.0.4.6" in p.name)
            self.assertEqual(len(backups), 2)   # settings.json and settings.full.json
            self.assertEqual(Settings.load(path).update_notified_version, "1.0.5")
            Settings.load(path).save(path)
            self.assertEqual(len([p for p in (Path(folder) / "backups").iterdir()
                                  if "1.0.4.6" in p.name]), 2)   # once


class PeriodicCheckTests(unittest.TestCase):
    """1.0.4.5 (the maintainer's request for 1.0.5): GitHub's ETag and its rate limits."""
    API = updater.API.format(slug=SLUG)

    def test_the_etag_makes_an_unchanged_answer_a_304(self):
        first = answer(200, github_release(), {"ETag": 'W/"abc123"'})
        via = FakeGitHub({self.API: first})
        got = updater.check_latest(SLUG, via)
        self.assertEqual((got.release.version, got.etag, got.not_modified),
                         (NEXT, 'W/"abc123"', False))
        self.assertNotIn("If-None-Match", via.requests[0][1])   # nothing to compare yet
        via.routes[self.API] = answer(304)
        again = updater.check_latest(SLUG, via, got.etag)
        self.assertEqual(via.requests[1][1]["If-None-Match"], 'W/"abc123"')
        self.assertEqual((again.release, again.etag, again.not_modified),
                         (None, 'W/"abc123"', True))

    def test_an_odd_etag_is_never_sent(self):
        via = FakeGitHub({self.API: answer(200, github_release(), {"ETag": "no quotes\r\n"})})
        got = updater.check_latest(SLUG, via, 'bad\r\nX-Evil: 1')
        self.assertNotIn("If-None-Match", via.requests[0][1])
        self.assertEqual(got.etag, "")

    def test_a_403_or_429_says_when_to_ask_again(self):
        now = 1_000_000.0
        cases = ((answer(429, headers={"Retry-After": "120"}), now + 120),
                 (answer(403, headers={"X-RateLimit-Reset": str(int(now) + 900),
                                       "X-RateLimit-Remaining": "0"}), now + 900),
                 (answer(403), now + updater.LIMIT_FALLBACK_SECONDS))
        for response, retry_at in cases:
            with self.subTest(response.status):
                via = FakeGitHub({self.API: response})
                with self.assertRaises(updater.UpdateError) as caught:
                    updater.check_latest(SLUG, via, now=now)
                self.assertEqual(caught.exception.retry_at, retry_at)
                self.assertEqual(len(via.requests), 1)   # never retried here
        via = FakeGitHub({self.API: HttpError("network error: offline")})
        with self.assertRaises(updater.UpdateError) as caught:
            updater.check_latest(SLUG, via)
        self.assertIsNone(caught.exception.retry_at)   # the next turn, no wait of its own


try:
    from tests.test_ui import UiTestCase
except ImportError:   # no PySide6
    UiTestCase = None


if UiTestCase is not None:
    class AppUpdateTests(UiTestCase):
        def setUp(self):
            super().setUp()
            patcher = mock.patch.object(updater, "RELEASE_PUBLIC_KEY", PUBLIC)
            patcher.start()
            self.addCleanup(patcher.stop)

        def app_with(self, routes, slug=SLUG):
            app = self.make_app()
            app.settings.update_repository = slug
            app.update_transport = FakeGitHub(routes)
            return app

        def wait(self, app):
            for _ in range(200):
                for job in app.threads.running():
                    self.assertTrue(job.wait(10_000))
                self.qt.processEvents()
                if not app.update_busy():
                    return
            self.fail("the update job didn't end")

        def test_no_request_at_start_unless_switched_on(self):
            app = self.app_with({})
            app.settings.update_check_periodic = False   # 1.0.4.5: on by default
            app.settings.update_check_daily = False   # on by default since 1.0.0
            self.assertFalse(app.start_daily_update_check())
            self.assertEqual(app.update_transport.requests, [])
            app.settings.update_check_daily = True
            app.settings.update_last_check = datetime.now(timezone.utc).isoformat()
            self.assertFalse(app.start_daily_update_check())   # checked within the day
            self.assertEqual(app.update_transport.requests, [])

        def test_daily_check_finds_a_newer_release_and_notes_it(self):
            app = self.app_with(routes_for())
            app.settings.update_check_daily = True
            self.assertTrue(app.start_daily_update_check())
            self.wait(app)
            self.assertEqual(app.update_release.version, NEXT)
            self.assertEqual(len(app.update_transport.requests), 1)
            self.assertTrue(app.settings.update_last_check)
            self.assertIn(f"Update {NEXT}", app._overlay_status() + "".join(
                n.short for n in app._overlay_notes()))

        def test_about_shows_the_notes_and_the_release_page_from_source(self):
            app = self.app_with(routes_for())
            app.open_main_window()
            panel = next(p for _, icon, p in app.main_window.pages if icon == "about").updates
            panel.check.click()
            self.wait(app)
            self.assertIn(NEXT, panel.status.text())
            self.assertFalse(panel.notes.isHidden())
            self.assertIn("New things.", panel.notes.text())
            # 1.0.14.6: the download block and Markdown's marks aren't shown, in the banner too
            release = app.update_release
            app.update_release = dataclasses.replace(
                release, notes="**Download: [x](https://example.com/x)**\nThis is the only file "
                               "you need.\n\nCalmer.\n\n- **More**")
            panel.refresh()
            self.assertEqual(panel.notes.text(), "Calmer.\n\n• More")
            banner = app.main_window.update_banner
            banner.refresh()
            self.assertEqual(banner.note.toolTip(), "Calmer.\n\n• More")
            app.update_release = dataclasses.replace(release, notes="**Download: x**")
            panel.refresh()
            self.assertTrue(panel.notes.isHidden() and panel.notes_title.isHidden())
            app.update_release = release
            panel.refresh()
            self.assertTrue(panel.install.isHidden())   # from source: no install
            self.assertFalse(panel.page.isHidden())
            with mock.patch("windhover.ui.pages.about.QDesktopServices.openUrl") as opened:
                panel.page.click()
            self.assertEqual(opened.call_args[0][0].toString(), app.update_release.page)

        def built_in(self, routes):
            """The app with no repository set: the built-in one (since 1.0.2 the public
            source repository's releases)."""
            app = self.app_with(routes, slug="")
            return app

        def test_the_built_in_check_asks_the_public_repository(self):
            from windhover import REPOSITORY_URL
            slug = updater.repository_slug(REPOSITORY_URL)
            self.assertFalse(slug.endswith("-releases"))
            url = f"https://api.github.com/repos/{slug}/releases/latest"
            app = self.built_in(routes_for(slug=slug))
            self.assertEqual(app.update_repository(), updater.DEFAULT_REPOSITORY)
            app.check_for_updates()
            self.wait(app)
            self.assertEqual([u for u, _ in app.update_transport.requests], [url])

        def test_an_older_version_sees_a_newer_release_there(self):
            slug = updater.repository_slug(updater.DEFAULT_REPOSITORY)
            app = self.built_in(routes_for(slug=slug))
            app.check_for_updates()
            self.wait(app)
            self.assertEqual(app.update_release.version, NEXT)
            self.assertTrue(updater.is_newer(NEXT))
            self.assertEqual(app.update_message, f"{APP_NAME} {NEXT} is available.")

        def test_up_to_date_when_the_newest_release_is_this_version(self):
            slug = updater.repository_slug(updater.DEFAULT_REPOSITORY)
            app = self.built_in(routes_for(version=APP_VERSION, slug=slug))
            app.check_for_updates()
            self.wait(app)
            self.assertIsNone(app.update_release)
            self.assertEqual(app.update_message, f"You have the latest version ({APP_VERSION}).")

        def test_a_404_says_it_calmly_once(self):
            """The public repository answers 404 while it is still private or has no release:
            one calm line on About, no crash, no banner, note or notification, and the daily
            check counts as done, so it doesn't ask again until the next day."""
            slug = updater.repository_slug(updater.DEFAULT_REPOSITORY)
            api = updater.API.format(slug=slug)
            app = self.built_in({api: answer(404, {"message": "Not Found"})})
            app.settings.update_check_daily = True
            app.settings.update_check_periodic = False   # 1.0.4.5: the daily rule alone
            app.tray.notify = mock.Mock()
            self.assertTrue(app.start_daily_update_check())
            self.wait(app)
            self.assertIsNone(app.update_release)
            self.assertTrue(app.update_message.startswith("Couldn't check for updates"))
            self.assertNotIn("Update", "".join(n.short for n in app._overlay_notes()))
            app.tray.notify.assert_not_called()
            self.assertTrue(app.settings.update_last_check)
            self.assertFalse(app.start_daily_update_check())   # not again the same day
            self.assertEqual(len(app.update_transport.requests), 1)
            app.open_main_window()
            panel = next(p for _, icon, p in app.main_window.pages if icon == "about").updates
            self.assertTrue(panel.install.isHidden())

        def test_a_saved_old_releases_repository_means_the_public_one(self):
            from windhover import OLD_UPDATE_REPOSITORY
            app = self.app_with({})
            for saved in (updater.repository_slug(OLD_UPDATE_REPOSITORY), OLD_UPDATE_REPOSITORY,
                          updater.repository_slug(OLD_UPDATE_REPOSITORY).upper()):
                app.settings.update_repository = saved
                self.assertEqual(app.update_repository(), updater.DEFAULT_REPOSITORY, saved)
            app.settings.update_repository = "friend/releases"   # any other choice is kept
            self.assertEqual(app.update_repository(), "friend/releases")

        def test_same_version_says_latest(self):
            app = self.app_with(routes_for(version=APP_VERSION))
            app.check_for_updates()
            self.wait(app)
            self.assertIsNone(app.update_release)
            self.assertIn("latest version", app.update_message)

        def test_install_downloads_checks_runs_and_quits(self):
            app = self.app_with(routes_for())
            app.check_for_updates()
            self.wait(app)
            ran = []
            app.run_installer = ran.append
            with mock.patch.object(app, "quit") as quit_:
                self.assertTrue(app.install_update())
                self.wait(app)
            self.assertEqual(len(ran), 1)
            self.assertEqual(ran[0].read_bytes(), b"MZ fake installer")
            self.assertEqual(ran[0].parent, app.updates_folder())
            quit_.assert_called_once()

        def test_a_bad_download_is_not_run(self):
            app = self.app_with(routes_for(served=b"MZ evil installer"))
            app.check_for_updates()
            self.wait(app)
            app.run_installer = mock.Mock()
            with mock.patch.object(app, "quit") as quit_:
                app.install_update()
                self.wait(app)
            app.run_installer.assert_not_called()
            quit_.assert_not_called()
            self.assertIn("SHA-256", app.update_message)

        # ---- 1.0.0.1: the banner and one notification (a player missed the overlay note) ----

        def found_at_start(self, window):
            from tests.test_hotkeys import GAME, OTHER
            app = self.app_with(routes_for())
            self.backend.window = {"game": GAME, "other": OTHER}[window]
            app.settings.update_check_daily = True
            self.assertTrue(app.start_daily_update_check())
            self.wait(app)
            self.assertEqual(app.update_release.version, NEXT)
            return app

        # ---- 1.0.4.5: the check every 10 minutes ----

        def periodic_app(self, window="other"):
            from tests.test_hotkeys import GAME, OTHER
            app = self.app_with(routes_for())
            self.backend.window = {"game": GAME, "other": OTHER}[window]
            self.clock = [1_000_000.0]
            app._update_clock = lambda: self.clock[0]
            return app

        def api(self):
            return updater.API.format(slug=SLUG)

        def turn(self, app):
            """The timer's turn, as its timeout would call it."""
            app._periodic_update_check()
            self.wait(app)

        def test_one_single_shot_timer_of_10_minutes(self):
            app = self.periodic_app()
            self.assertTrue(app.settings.update_check_periodic)
            self.assertTrue(app.start_daily_update_check())   # the check at start
            self.wait(app)
            timer = app._update_timer
            self.assertTrue(timer.isSingleShot())
            self.assertTrue(timer.isActive())
            self.assertEqual(timer.interval(), 600_000)
            self.assertEqual(updater.PERIODIC_SECONDS, 600)
            self.turn(app)
            self.assertEqual(len(app.update_transport.requests), 2)   # start + one turn
            self.assertEqual(app._update_timer.interval(), 600_000)   # set again
            self.assertIs(app._update_timer, timer)                  # still the one timer

        def test_quit_stops_the_timer(self):
            """1.0.5 (the release's full run): a timer left running outlived its app and
            crashed the test process at its end; quit stops it like the other timers."""
            app = self.periodic_app()
            app.start_daily_update_check()
            self.wait(app)
            self.assertTrue(app._update_timer.isActive())
            app.quit()
            self.assertFalse(app._update_timer.isActive())

        def test_an_unchanged_answer_is_a_304_and_changes_nothing(self):
            routes = routes_for()
            routes[self.api()] = answer(200, github_release(), {"ETag": '"v1"'})
            app = self.periodic_app()
            app.update_transport.routes.update(routes)
            app.start_daily_update_check()
            self.wait(app)
            self.assertEqual(len(app.tray.sent), 1)
            message, release = app.update_message, app.update_release
            app.update_transport.routes[self.api()] = answer(304)
            self.turn(app)
            url, headers = app.update_transport.requests[-1]
            self.assertEqual(headers["If-None-Match"], '"v1"')
            self.assertIs(app.update_release, release)   # the banner stays
            self.assertEqual(app.update_message, message)
            self.assertEqual(len(app.tray.sent), 1)       # no second notification
            self.assertTrue(app._update_timer.isActive())

        def test_a_rate_limit_waits_until_the_time_github_gives(self):
            app = self.periodic_app()
            app.start_daily_update_check()
            self.wait(app)
            app.update_transport.routes[self.api()] = answer(
                403, headers={"X-RateLimit-Reset": str(int(self.clock[0]) + 3000),
                              "X-RateLimit-Remaining": "0"})
            self.turn(app)
            self.assertEqual(app._update_retry_at, self.clock[0] + 3000)
            self.assertEqual(app._update_timer.interval(), 3000 * 1000)   # not 10 minutes
            self.assertEqual(app.update_release.version, NEXT)   # nothing shown changed
            sent = len(app.update_transport.requests)
            self.clock[0] += 600                                  # 10 minutes later: too soon
            self.turn(app)
            self.assertEqual(len(app.update_transport.requests), sent)   # nothing sent
            self.clock[0] += 2400                                 # the reset time
            app.update_transport.routes[self.api()] = answer(200, github_release())
            self.turn(app)
            self.assertEqual(len(app.update_transport.requests), sent + 1)

        def test_githubs_wait_is_kept_over_a_restart(self):
            """Review finding E: the time a 403/429 gave was forgotten at a restart, and the
            check at start went at once."""
            app = self.periodic_app()
            app.start_daily_update_check()
            self.wait(app)
            app.update_transport.routes[self.api()] = answer(
                403, headers={"X-RateLimit-Reset": str(int(self.clock[0]) + 3000),
                              "X-RateLimit-Remaining": "0"})
            self.turn(app)
            over = self.clock[0] + 3000
            self.assertEqual(self.saved().update_retry_at, over)
            app.quit()

            def restarted(at):
                again = self.periodic_app()
                self.clock[0] = at
                return again
            for periodic in (True, False):
                with self.subTest(periodic=periodic):
                    again = restarted(over - 2900)
                    again.settings.update_check_periodic = periodic
                    again.settings.update_last_check = ""        # the daily check is due
                    self.assertFalse(again.start_daily_update_check())
                    self.wait(again)
                    self.assertEqual(again.update_transport.requests, [])
                    if periodic:                                 # goes when the wait is over
                        self.assertEqual(again._update_timer.interval(), 2900 * 1000)
                    again.quit()
            again = restarted(over)
            self.assertTrue(again.start_daily_update_check())
            self.wait(again)
            self.assertEqual(len(again.update_transport.requests), 1)

        def test_a_kept_wait_far_in_the_future_is_ignored(self):
            """The PC's clock was wrong when it was saved: never checked again otherwise."""
            app = self.periodic_app()
            app.settings.update_retry_at = self.clock[0] + 30 * 86400
            self.assertTrue(app.start_daily_update_check())
            self.wait(app)

        def test_a_network_error_waits_for_the_next_turn(self):
            app = self.periodic_app()
            app.start_daily_update_check()
            self.wait(app)
            app.update_transport.routes[self.api()] = HttpError("network error: offline")
            self.turn(app)
            self.assertEqual(len(app.update_transport.requests), 2)   # no retry
            self.assertEqual(app.update_release.version, NEXT)
            self.assertEqual(app._update_timer.interval(), 600_000)

        def test_one_notification_per_version(self):
            app = self.periodic_app()
            app.start_daily_update_check()
            self.wait(app)
            self.assertEqual(len(app.tray.sent), 1)
            self.turn(app)                                        # the same version again
            self.assertEqual(len(app.tray.sent), 1)
            later = "9.9.9"
            app.update_transport.routes.update(routes_for(later))
            self.turn(app)                                        # a newer one: one more
            self.assertEqual([t for _k, t, _x in app.tray.sent],
                             [f"{APP_NAME} {NEXT} is available",
                              f"{APP_NAME} {later} is available"])
            self.assertEqual(app.update_release.version, later)
            app.open_main_window()
            self.assertTrue(app.main_window.update_banner.isVisible())

        def test_a_restart_doesnt_notify_again_for_the_same_version(self):
            """1.0.4.6: the notified version is kept in the settings file; after a restart
            the same version shows the banner but no second notification; a newer one
            notifies once."""
            app = self.periodic_app()
            app.start_daily_update_check()
            self.wait(app)
            self.assertEqual(len(app.tray.sent), 1)
            self.assertEqual(self.saved().update_notified_version, NEXT)
            app.quit()
            again = self.periodic_app()                           # the next start
            self.assertEqual(again.settings.update_notified_version, NEXT)
            again.start_daily_update_check()
            self.wait(again)
            self.assertEqual(again.update_release.version, NEXT)  # still offered
            self.assertEqual(again.tray.sent, [])                 # not notified again
            again.open_main_window()
            self.assertTrue(again.main_window.update_banner.isVisible())
            later = "9.9.9"
            again.update_transport.routes.update(routes_for(later))
            self.turn(again)
            self.assertEqual([t for _k, t, _x in again.tray.sent],
                             [f"{APP_NAME} {later} is available"])
            self.assertEqual(self.saved().update_notified_version, later)

        def test_found_by_the_timer_no_notification_while_the_game_is_in_front(self):
            from tests.test_hotkeys import OTHER
            app = self.periodic_app("game")
            app.settings.update_check_daily = False
            app.update_transport.routes[self.api()] = answer(404, {"message": "Not Found"})
            app.start_daily_update_check()                        # nothing released yet
            self.wait(app)
            app.update_transport.routes.update(routes_for())
            self.turn(app)                                        # found by the timer
            self.assertEqual(app.update_release.version, NEXT)
            app.refresh()
            self.assertEqual(app.tray.sent, [])                   # never over the game
            self.backend.window = OTHER
            app.refresh()
            self.assertEqual([k for k, _t, _x in app.tray.sent], ["update"])

        def test_never_while_an_update_downloads(self):
            app = self.periodic_app()
            app.start_daily_update_check()
            self.wait(app)
            app._update_download = object()                       # downloading
            app._periodic_update_check()                          # the timer's turn
            self.qt.processEvents()
            self.assertFalse(app.check_for_updates())             # nor any other check
            self.assertEqual(len(app.update_transport.requests), 1)
            self.assertTrue(app._update_timer.isActive())         # the next turn instead
            app._update_download = None

        def test_the_setting_turns_it_off(self):
            app = self.periodic_app()
            app.start_daily_update_check()
            self.wait(app)
            app.set_periodic_update_check(False)
            self.assertFalse(app._update_timer.isActive())
            self.turn(app)
            self.assertEqual(len(app.update_transport.requests), 1)
            app.set_periodic_update_check(True)                  # back on: in 10 minutes
            self.assertTrue(app._update_timer.isActive())
            self.assertEqual(app._update_timer.interval(), 600_000)
            self.assertEqual(len(app.update_transport.requests), 1)

        def test_off_only_the_check_at_start_remains(self):
            app = self.periodic_app()
            app.settings.update_check_periodic = False
            app.settings.update_check_daily = True
            self.assertTrue(app.start_daily_update_check())
            self.wait(app)
            self.assertTrue(app._update_timer is None or not app._update_timer.isActive())
            app.settings.update_last_check = datetime.now(timezone.utc).isoformat()
            self.assertFalse(app.start_daily_update_check())     # within the day: nothing

        def test_about_has_the_box_and_it_saves(self):
            from windhover.config.settings import Settings
            from windhover.ui.pages.about import UpdatesPanel
            app = self.periodic_app()
            panel = UpdatesPanel(app)
            self.addCleanup(panel.deleteLater)
            self.assertEqual(panel.periodic.text(), "Check for updates every 10 minutes")
            self.assertTrue(panel.periodic.isChecked())
            panel.periodic.setChecked(False)
            self.assertFalse(app.settings.update_check_periodic)
            self.assertFalse(Settings.load(app.settings_path).update_check_periodic)

        def test_found_at_start_one_notification_and_the_banner(self):
            app = self.found_at_start("other")
            self.assertEqual(app.tray.sent, [("update", f"{APP_NAME} {NEXT} is available",
                                              "Click here to see what's new and install it.")])
            for _ in range(3):
                app.refresh()                                   # one, never again
            self.assertEqual(len(app.tray.sent), 1)
            app.tray.message_clicked.emit("update")             # its click: the main window
            window = app.main_window
            self.assertTrue(window.isVisible())
            banner = window.update_banner
            self.assertTrue(banner.isVisible())
            self.assertEqual(banner.title.text(), f"{APP_NAME} {NEXT} is available")
            self.assertEqual(banner.note.text(), "Fixed things.")
            self.assertTrue(banner.install.isHidden())          # from source: the page
            self.assertFalse(banner.page.isHidden())
            banner.more.click()
            self.assertEqual(window.current_page(), next(
                p for _, icon, p in window.pages if icon == "about"))

        def test_the_notification_waits_while_the_game_is_in_front(self):
            from tests.test_hotkeys import OTHER
            app = self.found_at_start("game")
            app.refresh()
            self.assertEqual(app.tray.sent, [])                 # never over the game
            self.backend.window = OTHER
            app.refresh()                                       # the tick that already runs
            self.assertEqual([k for k, _t, _x in app.tray.sent], ["update"])
            app.refresh()
            self.assertEqual(len(app.tray.sent), 1)

        def test_a_check_on_the_click_sends_no_notification(self):
            from tests.test_hotkeys import OTHER
            app = self.app_with(routes_for())
            self.backend.window = OTHER
            app.open_main_window()
            banner = app.main_window.update_banner
            self.assertFalse(banner.isVisible())                # nothing known yet
            app.check_for_updates()                             # About's click
            self.wait(app)
            self.assertEqual(app.tray.sent, [])
            self.assertTrue(banner.isVisible())                 # the banner still shows it

        def test_the_banner_installs_and_its_cross_hides_it_until_the_next_start(self):
            app = self.found_at_start("other")
            app.open_main_window()
            window = app.main_window
            banner = window.update_banner
            low = window.stack.minimumHeight()
            with mock.patch.object(updater, "can_install", return_value=True):
                banner.refresh()
                self.assertFalse(banner.install.isHidden())
                self.assertTrue(banner.page.isHidden())
                ran = []
                app.run_installer = ran.append
                with mock.patch.object(app, "quit") as quit_:
                    banner.install.click()                      # the same checked download
                    self.wait(app)
                self.assertEqual(len(ran), 1)
                quit_.assert_called_once()
            banner.dismiss.click()
            self.assertFalse(banner.isVisible())
            self.assertTrue(app.update_banner_closed)
            self.assertGreater(window.stack.minimumHeight(), low)   # the room is the page's

        def test_a_failed_download_is_said_on_the_banner(self):
            app = self.app_with(routes_for(served=b"MZ evil installer"))
            app.check_for_updates()
            self.wait(app)
            app.open_main_window()
            banner = app.main_window.update_banner
            app.run_installer = mock.Mock()
            with mock.patch.object(app, "quit"):
                app.install_update()
                self.wait(app)
            app.run_installer.assert_not_called()
            self.assertIn("SHA-256", banner.note.text())

        def test_repository_field_validates_and_stores_one_setting(self):
            app = self.app_with({})
            app.open_main_window()
            panel = next(p for _, icon, p in app.main_window.pages if icon == "about").updates
            panel.repository.setText("not a repository")
            panel._repository_set()
            self.assertEqual(app.settings.update_repository, SLUG)
            self.assertIn("Not a GitHub repository", panel.repository_note.text())
            panel.repository.setText("https://github.com/friend/releases")
            panel._repository_set()
            self.assertEqual(app.settings.update_repository, "friend/releases")
            self.assertEqual(app.update_repository(), "friend/releases")
            panel.repository.setText(updater.DEFAULT_REPOSITORY)
            panel._repository_set()
            self.assertEqual(app.settings.update_repository, "")
            panel.daily.setChecked(True)
            from windhover.config.settings import Settings
            self.assertTrue(Settings.load(self.settings_path).update_check_daily)


class ShortNoteTests(unittest.TestCase):
    def test_the_first_line_that_says_something(self):
        try:
            from windhover.ui.update_banner import NO_NOTE, short_note
        except ImportError:   # no PySide6
            self.skipTest("PySide6")
        self.assertEqual(short_note("## Windhover 1.0.0.1\n\n- **Setup** at the first start.\n- x"),
                         "Setup at the first start.")
        self.assertEqual(short_note("1. One `fix`"), "One fix")
        self.assertEqual(short_note(""), NO_NOTE)
        self.assertEqual(short_note("# only a heading\n---"), NO_NOTE)
        long = short_note("word " * 100)
        self.assertLessEqual(len(long), 160)
        self.assertTrue(long.endswith("…"))


if __name__ == "__main__":
    unittest.main()
