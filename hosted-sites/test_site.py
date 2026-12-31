"""hosted-sites/site.py: what is refused, and that only this run's upload is named. Run: python3 hosted-sites/test_site.py"""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
# Its name is Python's own module `site`.
spec = importlib.util.spec_from_file_location("hosted_site", HERE / "site.py")
site = importlib.util.module_from_spec(spec)
spec.loader.exec_module(site)

IMAGE = {"ACTION": "publish", "SITE": "docs", "IMAGE": "docker.io/a/docs@sha256:" + "1" * 64, "FILES": "/html"}
SOURCE = {
    "ACTION": "publish",
    "SITE": "docs",
    "SOURCE": "https://github.com/a/docs",
    "COMMIT": "a" * 40,
    "OUTPUT": "dist",
    "BUILD": "make",
}
REPORT = {
    "Results": [
        {
            "Vulnerabilities": [
                {
                    "VulnerabilityID": "CVE-2026-0001",
                    "Severity": "CRITICAL",
                    "PkgName": "openssl",
                    "InstalledVersion": "1",
                    "FixedVersion": "2",
                },
                {"VulnerabilityID": "CVE-2026-0002", "Severity": "CRITICAL", "PkgName": "x", "InstalledVersion": "1"},
            ]
        }
    ]
}
BUILT = {"ACTION": "build", "SITE": "docs", "SOURCE": SOURCE["SOURCE"], "COMMIT": SOURCE["COMMIT"]}


class Site(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name).resolve()
        self.files = self.work / "files"

    def given(self, **values):
        clean = {name: "" for name in ("BUILD", *site.FORMS)}
        return mock.patch.dict(os.environ, clean | values)

    def website(self, **files):
        self.files.mkdir(exist_ok=True)
        for name, text in {"index.html": "hello", **files}.items():
            path = self.files / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def test_inputs(self):
        for good in (
            IMAGE,
            SOURCE,
            {**SOURCE, "OUTPUT": ".", "BUILD": ""},
            {"ACTION": "delete", "SITE": "docs"},
            BUILT,
        ):
            with self.subTest(good=good), self.given(**good):
                site.check_inputs()
        for bad in (
            {**IMAGE, "SITE": "../x"},
            {**IMAGE, "ACTION": "build"},
            {**SOURCE, "ACTION": "build"},
            {**BUILT, "COMMIT": ""},
            {**IMAGE, "IMAGE": "docker.io/a/docs:1"},
            {**IMAGE, "IMAGE": "--help"},
            {**IMAGE, "FILES": "/a/../etc"},
            {**IMAGE, "BUILD": "make"},
            {**IMAGE, "SOURCE": SOURCE["SOURCE"]},
            {**SOURCE, "SOURCE": "file:///etc"},
            {**SOURCE, "SOURCE": "https://u:p@github.com/a/b"},
            {**SOURCE, "COMMIT": "main"},
            {**SOURCE, "OUTPUT": "../x"},
            {**SOURCE, "OUTPUT": ""},
        ):
            with self.subTest(bad=bad), self.given(**bad), self.assertRaises(site.Stopped):
                site.check_inputs()

    def test_files_survive_the_way_between_the_jobs(self):
        self.website(**{"a/b.txt": "x", ".well-known/y": "z"})
        site.pack(self.files, self.work / "site.tar")
        site.unpack(self.work / "site.tar", self.work / "again")
        self.assertEqual((self.work / "again/.well-known/y").read_text(encoding="utf-8"), "z")

    def test_what_is_not_a_static_site(self):
        self.files.mkdir()
        with self.assertRaisesRegex(site.Stopped, "no index.html"):
            site.check_files(self.files)
        self.website(**{"_worker.js": "x"})
        with self.assertRaisesRegex(site.Stopped, "is a program"):
            site.check_files(self.files)

    def test_limits(self):
        self.website(big="12345678")
        with mock.patch.object(site, "MOST_BYTES", 7), self.assertRaisesRegex(site.Stopped, "big is over"):
            site.check_files(self.files)
        with mock.patch.object(site, "MOST_FILES", 1), self.assertRaisesRegex(site.Stopped, "2 files"):
            site.check_files(self.files)

    @unittest.skipIf(sys.platform == "win32", "links need rights on Windows")
    def test_links_are_refused(self):
        self.website()
        (self.files / "link").symlink_to("/etc/hostname")
        with self.assertRaisesRegex(site.Stopped, "link is a link"):
            site.check_files(self.files)

    def test_an_archive_cannot_write_elsewhere(self):
        for name, kind in (("../out", tarfile.REGTYPE), ("link", tarfile.SYMTYPE)):
            tar = self.work / "bad.tar"
            with tarfile.open(tar, "w") as archive:
                item = tarfile.TarInfo(name)
                item.type, item.linkname = kind, "/etc/hostname" if kind == tarfile.SYMTYPE else ""
                archive.addfile(item)
            with self.subTest(name=name), self.assertRaises(site.Stopped):
                site.unpack(tar, self.work / f"to-{kind!r}".replace("'", "").replace("\\", ""))
            self.assertFalse((self.work / "out").exists())

    @unittest.skipIf(sys.platform == "win32", "the workflow runs on Linux")
    def test_a_build_and_its_folder(self):
        source = self.work / "source"

        def git(command, **options):
            if command[0] != "git":
                return subprocess.run(command, **options)
            if "fetch" in command:
                self.assertEqual(command[-2:], [SOURCE["SOURCE"], SOURCE["COMMIT"]])
            return subprocess.CompletedProcess(command, 0)

        self.files.mkdir()
        build = "mkdir dist && echo hi > dist/index.html"
        real = subprocess.run
        with (
            self.given(**{**SOURCE, "BUILD": build}),
            mock.patch.object(site.subprocess, "run", lambda c, **o: real(c, **o) if c[0] != "git" else git(c, **o)),
        ):
            site.take_from_source(self.files)
        self.assertTrue((self.files / "index.html").is_file())
        self.assertFalse((source / "dist").exists())

    def test_only_this_run_s_upload_is_named(self):
        def upload(request, address):
            return {"url": f"https://{address}", "deployment_trigger": {"metadata": {"commit_message": request}}}

        found = [upload("0" * 16, "00000000.site-docs.pages.dev"), upload("1" * 16, "0a1b2c3d.site-docs-x1y.pages.dev")]
        with self.given(SITE="docs", REQUEST="1" * 16), mock.patch.object(site, "cloudflare", return_value=found):
            self.assertEqual(site.uploaded(), "0a1b2c3d.site-docs-x1y.pages.dev")
        with self.given(SITE="docs", REQUEST="2" * 16), mock.patch.object(site, "cloudflare", return_value=found):
            self.assertRaises(site.Stopped, site.uploaded)

    def test_delete_reaches_only_its_own_project(self):
        asked = []

        def cloudflare(method, path, body=None):
            asked.append((method, path))
            return [{"id": "7"}] if "deployments?" in path else {}

        with self.given(SITE="docs"), mock.patch.object(site, "cloudflare", cloudflare):
            with contextlib.redirect_stdout(io.StringIO()):
                site.delete()
        self.assertEqual(asked[-1], ("DELETE", "/site-docs"))
        self.assertTrue(all(path.startswith("/site-docs") for _, path in asked))
        with self.given(SITE="docs/../peel"), self.assertRaises(site.Stopped):
            site.delete()

    def layout(self, size=5, **settings):
        """An OCI layout with one image."""
        blobs = self.work / "image/blobs/sha256"
        blobs.mkdir(parents=True, exist_ok=True)

        def blob(document):
            data = json.dumps(document).encode()
            name = hashlib.sha256(data).hexdigest()
            (blobs / name).write_bytes(data)
            return {"digest": f"sha256:{name}"}

        config = blob({"os": "linux", "architecture": "arm64", "config": {}} | settings)
        listed = blob({"config": config, "layers": [{"size": size}, {"size": 2}]})
        (self.work / "image/index.json").write_text(json.dumps({"manifests": [listed]}), encoding="utf-8")
        (self.work / "report.json").write_text(json.dumps(REPORT), encoding="utf-8")
        return listed["digest"]

    def facts(self):
        return site.image_facts(self.work / "image", self.work / "report.json")

    def test_what_pons_is_told_of_an_image(self):
        inner = {"User": "app:app", "ExposedPorts": {"8080/tcp": {}, "53/udp": {}}, "Volumes": {"/data": {}}}
        digest = self.layout(config=inner)
        wanted = {"digest": digest, "size": 7, "user": "app:app", "ports": [8080], "volumes": ["/data"]}
        self.assertEqual(self.facts(), wanted | {"findings": {"CVE-2026-0001": "openssl 1, fixed in 2"}})

    def test_an_image_that_cannot_run_with_us(self):
        for reason, changes in (
            ("built for linux/amd64", {"architecture": "amd64"}),
            ("1.0 GB as downloaded", {"size": 10**9}),
            ("a volume", {"config": {"Volumes": {"/a b": {}}}}),
            ("its user", {"config": {"User": "a\nb"}}),
            ("could not be read", {"config": {"ExposedPorts": {"x": {}}}}),
        ):
            self.layout(**changes)
            with self.subTest(reason=reason), self.assertRaisesRegex(site.Stopped, reason):
                self.facts()

    def test_a_push_never_shows_the_registry_s_path(self):
        settings = {**BUILT, "GITHUB_RUN_ID": "7", "REGISTRY": "registry.example", "REGISTRY_PREFIX": "space/fabrica/"}
        place = f"registry.example/space/fabrica/sites:docs-{'a' * 12}-7"
        for code in (0, 1):
            out, done = io.StringIO(), subprocess.CompletedProcess([], code, "", f"denied: {place}")
            with (
                self.subTest(code=code),
                self.given(**settings),
                mock.patch.object(site.subprocess, "run", return_value=done) as ran,
                contextlib.redirect_stdout(out),
                self.assertRaises(site.Stopped) if code else contextlib.nullcontext(),
            ):
                site.push(self.work)
            self.assertEqual(ran.call_args.args[0][-1], f"docker://{place}")
            self.assertNotIn("space", out.getvalue())
        with self.given(**{**settings, "REGISTRY_PREFIX": ""}), mock.patch.object(site.subprocess, "run") as ran:
            with self.given(**{**settings, "REGISTRY": ""}), self.assertRaises(site.Stopped):
                site.push(self.work)
            ran.assert_not_called()


if __name__ == "__main__":
    unittest.main()
