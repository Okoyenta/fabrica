#!/usr/bin/env python3
"""Take, check and upload the files of a hosted static site, or build a hosted program for our Arm servers (pons spec
009). Used by .github/workflows/hosted-sites.yml only.

usage: hosted-sites/site.py inputs             refuse inputs this workflow does not know
       hosted-sites/site.py take <folder>      copy the files out of the image, or fetch and build the commit
       hosted-sites/site.py pack <folder> <tar>
       hosted-sites/site.py unpack <tar> <folder>    the same checks again, where nothing foreign has run
       hosted-sites/site.py project            make the Pages project if it is missing
       hosted-sites/site.py uploaded           print the address of the upload this run made
       hosted-sites/site.py delete             delete the Pages project and every upload in it
       hosted-sites/site.py image <tar>        build the commit's Dockerfile; the image as docker save writes it
       hosted-sites/site.py facts <layout> <report>   check the image and print what pons has to know of it, in one line
       hosted-sites/site.py push <layout>      push the image to fabrica/sites, under a label used once

Inputs come as environment variables (ACTION, SITE, REQUEST, IMAGE, FILES, SOURCE, COMMIT, BUILD, OUTPUT) and are data:
none is ever part of a command line, but BUILD, which is a command by nature and runs in a job without any credential.
A reason to stop goes to GITHUB_OUTPUT as `error`, in plain words, for pons to show. Exit 0: done. 1: stopped.
"""

import json
import os
import re
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

NAME = re.compile(r"[a-z][a-z0-9-]{1,30}")
FORMS = {
    "REQUEST": re.compile(r"[0-9a-f]{16}"),
    "IMAGE": re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+(:[0-9]{1,5})?(/[a-z0-9]+([._-]+[a-z0-9]+)*)+@sha256:[0-9a-f]{64}"),
    "FILES": re.compile(r"(/[A-Za-z0-9_-][A-Za-z0-9._-]*)+"),
    "SOURCE": re.compile(r"https://[a-z0-9-]+(\.[a-z0-9-]+)+(/[A-Za-z0-9_][A-Za-z0-9._-]*){2,6}"),
    "COMMIT": re.compile(r"[0-9a-f]{40}"),
    "OUTPUT": re.compile(r"\.|[A-Za-z0-9_][A-Za-z0-9._-]*(/[A-Za-z0-9_][A-Za-z0-9._-]*)*"),
}
# Cloudflare Pages, https://developers.cloudflare.com/pages/platform/limits/
MOST_FILES, MOST_BYTES = 20_000, 25 * 2**20
# Pages would run these on our account: a static site is files only.
# The most pons runs, as downloaded (pons research.md R10).
MOST_IMAGE_BYTES = 10**9
PROGRAMS = ("_worker.js", "_worker.bundle", "functions")
API = "https://api.cloudflare.com/client/v4/accounts"


class Stopped(Exception):
    """Nothing is published; the text is the reason."""


def value(name):
    return os.environ.get(name, "").strip()


def check_inputs():
    if value("ACTION") not in ("publish", "build", "delete"):
        raise Stopped("action: must be publish, build or delete")
    if not NAME.fullmatch(value("SITE")):
        raise Stopped("site: not a site's name")
    given = {name for name in FORMS if value(name)}
    for name in given:
        if not FORMS[name].fullmatch(value(name)):
            raise Stopped(f"{name.lower()}: not in the form pons sends")
    if value("ACTION") == "delete":
        return
    if value("ACTION") == "build":
        if given - {"REQUEST"} != {"SOURCE", "COMMIT"} or value("BUILD"):
            raise Stopped("a program needs source and commit, and nothing else")
        return
    if given - {"REQUEST"} not in ({"IMAGE", "FILES"}, {"SOURCE", "COMMIT", "OUTPUT"}):
        raise Stopped("needs image and files, or source, commit and output")
    if value("BUILD") and not value("SOURCE"):
        raise Stopped("build: only with a source")


def run(command, reason, **options):
    if subprocess.run(command, check=False, **options).returncode:
        raise Stopped(reason)


def take_from_image(folder):
    """Copies out of a container that is made and never started, so nothing of the image runs."""
    image = value("IMAGE")
    for platform in ("linux/amd64", "linux/arm64"):
        if subprocess.run(["docker", "pull", "--quiet", "--platform", platform, image], check=False).returncode == 0:
            break
    else:
        raise Stopped("image: could not be fetched")
    made = subprocess.run(
        ["docker", "create", "--platform", platform, "--network", "none", image, "none"],
        check=False,
        capture_output=True,
        text=True,
    )
    if made.returncode:
        raise Stopped("image: could not be opened")
    container = made.stdout.strip().splitlines()[-1]
    run(
        ["docker", "cp", f"{container}:{value('FILES')}/.", str(folder)],
        f"files: the image has no folder {value('FILES')}",
    )


def fetch(work):
    """The commit's files, in a new folder."""
    work.mkdir(parents=True)
    git = [
        "git",
        "-C",
        str(work),
        "-c",
        "credential.helper=",
        "-c",
        "protocol.allow=never",
        "-c",
        "protocol.https.allow=always",
    ]
    run([*git, "init", "--quiet"], "source: git did not start")
    run(
        [*git, "fetch", "--quiet", "--depth", "1", value("SOURCE"), value("COMMIT")],
        "source: the commit could not be fetched",
    )
    run([*git, "checkout", "--quiet", "FETCH_HEAD"], "source: the commit could not be opened")


def take_from_source(folder):
    work = folder.parent / "source"
    fetch(work)
    if value("BUILD"):
        # Foreign code. This job has no credential, and what it leaves is checked again in the next one.
        run(["bash", "-c", value("BUILD")], "build: the command failed; its output is in the run's log", cwd=work)
    made = (work / value("OUTPUT")).resolve()
    if not made.is_dir() or not made.is_relative_to(work.resolve()):
        raise Stopped(f"files: the repository has no folder {value('OUTPUT')} after the build")
    folder.rmdir()
    made.rename(folder)
    # With output `.`: the repository's own data is not part of the website.
    run(["rm", "-rf", "--", str(folder / ".git")], "source: git's data could not be left out")


def check_files(folder):
    """What Pages takes, and nothing that is not a plain file."""
    if not (folder / "index.html").is_file():
        raise Stopped("files: no index.html in that folder; it is not the website's folder")
    count = 0
    for path in folder.rglob("*"):
        shown = path.relative_to(folder).as_posix()
        # A link could lead out of the folder, to a file of the machine that uploads.
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise Stopped(f"files: {shown} is a link or a special file, which is not published")
        if path.is_file():
            count += 1
            if path.stat().st_size > MOST_BYTES:
                raise Stopped(f"files: {shown} is over 25 MiB, the most Cloudflare Pages takes")
    if count > MOST_FILES:
        raise Stopped(f"files: {count} files; Cloudflare Pages takes at most {MOST_FILES}")
    for name in PROGRAMS:
        if (folder / name).exists():
            raise Stopped(f"files: {name} is a program, not a file of a static site")


def pack(folder, tar):
    check_files(folder)
    with tarfile.open(tar, "w") as archive:
        archive.add(folder, arcname=".")


def unpack(tar, folder):
    folder.mkdir()
    try:
        with tarfile.open(tar) as archive:
            archive.extractall(folder, filter="data")  # Refuses paths and links that lead out.
    except (tarfile.TarError, OSError):
        raise Stopped("files: could not be unpacked safely") from None
    check_files(folder)


def project_name():
    if not NAME.fullmatch(value("SITE")):
        raise Stopped("site: not a site's name")
    return f"site-{value('SITE')}"


def cloudflare(method, path, body=None):
    """The answer's result, or None when there is no such thing."""
    request = urllib.request.Request(
        f"{API}/{value('CLOUDFLARE_ACCOUNT_ID')}/pages/projects{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {value('CLOUDFLARE_API_TOKEN')}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:
            return json.load(answer)["result"]
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        try:
            told = "; ".join(str(item.get("message")) for item in json.load(error)["errors"])
        except (ValueError, KeyError, AttributeError):
            told = ""
        raise Stopped(f"Cloudflare Pages answered {error.code} {told}".strip()) from None
    except OSError:
        raise Stopped("Cloudflare Pages did not answer; try again later") from None


def make_project():
    if cloudflare("GET", f"/{project_name()}") is None:
        # Nothing is ever uploaded to its production branch: pons pins one upload (pons research.md R13).
        cloudflare("POST", "", {"name": project_name(), "production_branch": "main"})
        print(f"made the project {project_name()}")


def uploaded():
    """The address of this run's upload, found by its request, never the project's own changing address."""
    for item in cloudflare("GET", f"/{project_name()}/deployments?env=preview&per_page=10") or []:
        if ((item.get("deployment_trigger") or {}).get("metadata") or {}).get("commit_message") == value("REQUEST"):
            address = item["url"].removeprefix("https://")
            if re.fullmatch(rf"[0-9a-f]{{8}}\.{project_name()}(-[a-z0-9]{{3}})?\.pages\.dev", address):
                return address
    raise Stopped("Cloudflare Pages does not show the upload")


def delete():
    name = project_name()
    if cloudflare("GET", f"/{name}") is None:
        print(f"no project {name}")
        return
    # Cloudflare refuses to delete a project with many uploads, so they go first.
    while found := cloudflare("GET", f"/{name}/deployments?per_page=25"):
        before = len(found)
        for item in found:
            # The newest production upload could not be deleted; there never is one here.
            cloudflare("DELETE", f"/{name}/deployments/{item['id']}?force=true")
        if before < 25:
            break
    cloudflare("DELETE", f"/{name}")
    print(f"deleted the project {name}")


def build_image(tar):
    """Runs the repository's Dockerfile: foreign code, in a job without any credential."""
    work = tar.parent / "source"
    fetch(work)
    if not (work / "Dockerfile").is_file():
        raise Stopped("source: the repository has no Dockerfile in its first folder")
    # One plain image: no attached attestations (terra's docs/fabrica/image-registry.md).
    build = [
        "docker",
        "build",
        "--platform",
        "linux/arm64",
        "--provenance=false",
        "--sbom=false",
        "--tag",
        "site:built",
    ]
    run([*build, str(work)], "build: the Dockerfile failed; its output is in the run's log")
    run(["docker", "save", "--output", str(tar), "site:built"], "build: the image could not be saved")


def blob(layout, digest):
    """A document of an OCI layout, by its digest."""
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError(digest)
    return json.loads((layout / "blobs/sha256" / digest.removeprefix("sha256:")).read_bytes())


def image_facts(layout, report):
    """What pons decides on (pons contracts/workflows.md). The image is data here: it was built where foreign code runs."""
    try:
        (listed,) = json.loads((layout / "index.json").read_bytes())["manifests"]
        manifest = blob(layout, listed["digest"])
        settings = blob(layout, manifest["config"]["digest"])
        size = sum(layer["size"] for layer in manifest["layers"])
        inner = settings.get("config") or {}
        ports = sorted(int(p.split("/")[0]) for p in inner.get("ExposedPorts") or {} if not p.endswith("/udp"))
        volumes = sorted(inner.get("Volumes") or {})
        user = inner.get("User") or ""
        platform = f"{settings.get('os')}/{settings.get('architecture')}"
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise Stopped("image: could not be read after the build") from None
    if platform != "linux/arm64":
        raise Stopped(f"image: was built for {platform}, not for our Arm servers (linux/arm64)")
    if size > MOST_IMAGE_BYTES:
        raise Stopped(f"image: {size / 1e9:.1f} GB as downloaded; at most 1 GB")
    for folder in volumes:
        if not FORMS["FILES"].fullmatch(folder):
            raise Stopped("image: declares a volume that is not a full path of plain names")
    if not isinstance(user, str) or not re.fullmatch(r"[\w.:-]*", user):
        raise Stopped("image: its user is not a plain name")
    findings = {
        item["VulnerabilityID"]: f"{item['PkgName']} {item['InstalledVersion']}, fixed in {item['FixedVersion']}"
        for result in json.loads(report.read_bytes()).get("Results") or []
        for item in result.get("Vulnerabilities") or []
        if item.get("Severity") == "CRITICAL" and item.get("FixedVersion")
    }
    return {
        "digest": listed["digest"],
        "size": size,
        "user": user,
        "ports": ports,
        "volumes": volumes,
        "findings": findings,
    }


def push(layout, *options):
    """The login comes from the step before, in REGISTRY_AUTH_FILE. The registry's path is never printed."""
    place = f"{value('REGISTRY')}/{value('REGISTRY_PREFIX')}sites"
    if not re.fullmatch(r"[a-z0-9.:-]+/([a-z0-9._-]+/)*sites", place):
        raise Stopped("registry: REGISTRY or REGISTRY_PREFIX is not set as terra's docs/fabrica/hosted-sites.md says")
    if not NAME.fullmatch(value("SITE")) or not value("GITHUB_RUN_ID").isdigit():
        raise Stopped("site: not a site's name")
    # Never reused: a second build of the same commit is another image.
    label = f"{value('SITE')}-{value('COMMIT')[:12]}-{value('GITHUB_RUN_ID')}"
    command = [
        "skopeo",
        "copy",
        "--quiet",
        "--preserve-digests",
        *options,
        f"oci:{layout}",
        f"docker://{place}:{label}",
    ]
    done = subprocess.run(command, check=False, capture_output=True, text=True)
    if done.returncode:
        print(done.stderr.replace(place, "fabrica/sites"))
        raise Stopped("registry: the image could not be pushed; the run's log says why")
    print(f"pushed fabrica/sites:{label}")


def main(arguments):
    try:
        match arguments:
            case ["inputs"]:
                check_inputs()
            case ["take", folder]:
                check_inputs()
                path = Path(folder).resolve()
                path.mkdir(parents=True)
                (take_from_image if value("IMAGE") else take_from_source)(path)
                check_files(path)
            case ["pack", folder, tar]:
                pack(Path(folder), tar)
            case ["unpack", tar, folder]:
                unpack(tar, Path(folder))
            case ["image", tar]:
                check_inputs()
                build_image(Path(tar).resolve())
            case ["facts", layout, report]:
                print(json.dumps(image_facts(Path(layout), Path(report))))
            case ["push", layout, *options]:
                push(Path(layout).resolve(), *options)
            case ["project"]:
                make_project()
            case ["uploaded"]:
                print(uploaded())
            case ["delete"]:
                delete()
            case _:
                print(__doc__, file=sys.stderr)
                return 2
    except Stopped as error:
        reason = " ".join(str(error).split())[:500].replace("::", ": :")
        print(f"::error::{reason}")
        with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a", encoding="utf-8") as file:
            file.write(f"error={reason}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
