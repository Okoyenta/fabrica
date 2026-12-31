"""hosted-sites/site.py: what is refused, and that only this run's upload is named. Run: python3 hosted-sites/test_site.py"""

import contextlib
import importlib.util
import io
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
        for good in (IMAGE, SOURCE, {**SOURCE, "OUTPUT": ".", "BUILD": ""}, {"ACTION": "delete", "SITE": "docs"}):
            with self.subTest(good=good), self.given(**good):
                site.check_inputs()
        for bad in (
            {**IMAGE, "SITE": "../x"},
            {**IMAGE, "ACTION": "build"},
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
        with self.given(**{**SOURCE, "BUILD": build}), mock.patch.object(site.subprocess, "run", lambda c, **o: (
            real(c, **o) if c[0] != "git" else git(c, **o)
        )):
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


if __name__ == "__main__":
    unittest.main()
