#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Puts every file that FILES names into the releases of this repository.

    sync.py            send what is missing, then check everything
    sync.py --check    only check: exit 1 when a file is missing or wrong

Runs on GitHub (.github/workflows/sync.yml) after each push of FILES.
FILES is written and signed by Raye's publishing tools (publish-package-files
in the iso repository); its signature is checked first. Each file comes from
dl.rayelinux.com and must have the checksum FILES gives it.

There is one release per folder of the update server, named like it. GitHub
does not take "~" in a name: such a file has "." there. Files are only
added: one that is there with other contents is an error, never replaced.
"""
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).resolve().parent
SOURCE = "https://dl.rayelinux.com/apt/"
AGENT = "raye-package-files/1"
WORKERS = 3
TRIES = 7


class Failed(Exception):
    pass


def retry(what, action, pause=time.sleep):
    """Runs the action; waits and tries again when a server asks for it or fails."""
    for attempt in range(TRIES):
        try:
            return action()
        except urllib.error.HTTPError as e:
            text = e.read()[:300].decode(errors="replace")
            slow = e.code == 429 or (e.code == 403 and "rate limit" in text.lower())
            if not (slow or e.code >= 500) or attempt == TRIES - 1:
                raise Failed(f"{what}: {e.code} {text}") from e
            wait = int(e.headers.get("Retry-After") or (60 * (attempt + 1) if slow else 5 * 2 ** attempt))
        except OSError as e:
            if attempt == TRIES - 1:
                raise Failed(f"{what}: {e}") from e
            wait = 5 * 2 ** attempt
        pause(wait)


class GitHub:
    def __init__(self, repo, token):
        self.repo, self.token = f"/repos/{repo}", token

    def call(self, method, path, body=None, file=None):
        def once():
            headers = {"User-Agent": AGENT, "Accept": "application/vnd.github+json"}
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            if file is None:
                data = None if body is None else json.dumps(body).encode()
                return ask("api", data, headers)
            headers |= {"Content-Type": "application/octet-stream", "Content-Length": str(os.path.getsize(file))}
            with open(file, "rb") as data:
                return ask("uploads", data, headers)

        def ask(host, data, headers):
            req = urllib.request.Request(f"https://{host}.github.com{self.repo}{path}", data=data,
                                         method=method, headers=headers)
            with urllib.request.urlopen(req, timeout=900) as r:
                return json.loads(r.read() or b"null")
        return retry(f"GitHub {method} {path}", once)

    def pages(self, path):
        out, page = [], 1
        while True:
            got = self.call("GET", f"{path}?per_page=100&page={page}")
            out += got
            if len(got) < 100:
                return out
            page += 1

    def releases(self):
        """{tag: (release id, {file name: asset})}"""
        found = self.pages("/releases")
        with ThreadPoolExecutor(6) as pool:
            assets = pool.map(lambda r: self.pages(f"/releases/{r['id']}/assets"), found)
            return {r["tag_name"]: (r["id"], {a["name"]: a for a in got}) for r, got in zip(found, assets)}

    def create(self, tag, title, body):
        return self.call("POST", "/releases", {"tag_name": tag, "target_commitish": "main", "name": title,
                                               "body": body, "make_latest": "false"})["id"]

    def upload(self, release, name, file):
        self.call("POST", f"/releases/{release}/assets?name={urllib.parse.quote(name)}", file=file)

    def delete_asset(self, asset):
        self.call("DELETE", f"/releases/assets/{asset}")


def fetch(path, folder):
    """Downloads one file of the update server; returns where it is."""
    target = pathlib.Path(folder) / path.replace("/", "_")

    def once():
        req = urllib.request.Request(SOURCE + urllib.parse.quote(path), headers={"User-Agent": AGENT})
        with urllib.request.urlopen(req, timeout=300) as r, open(target, "wb") as out:
            while chunk := r.read(1 << 20):
                out.write(chunk)
    retry(f"download {path}", once)
    return target


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def read_list(text):
    """{folder: {name on GitHub: (path, sha256)}}"""
    out = {}
    for line in text.splitlines():
        digest, _, path = line.partition("  ")
        folder, _, name = path.rpartition("/")
        if len(digest) != 64 or not folder.startswith("pool/") or ".." in path:
            raise Failed(f"FILES: not a valid line: {line!r}")
        group = out.setdefault(folder, {})
        if name.replace("~", ".") in group:
            raise Failed(f"FILES: {path}: two files would have the same name")
        group[name.replace("~", ".")] = (path, digest)
    return out


def compare(wanted, there):
    """(files to send, what is wrong with files that are there)"""
    missing, wrong = [], []
    for folder, group in wanted.items():
        have = there.get(folder, (None, {}))[1]
        for name, (path, digest) in group.items():
            asset = have.get(name)
            if asset is None or asset.get("state") == "starter":
                missing.append((folder, name, path, digest))
            elif asset.get("digest") != f"sha256:{digest}":
                wrong.append(f"{path}: the file on GitHub is not the published one")
    return missing, wrong


def send(hub, missing, there, get=fetch, say=print):
    """Creates the releases that are needed, then sends the files; returns the failures."""
    ids = {folder: release for folder, (release, _) in there.items()}
    for folder in sorted({m[0] for m in missing} - set(ids)):
        source = folder.rpartition("/")[2]
        ids[folder] = hub.create(folder, source, f"Published files of `{source}`. Raye Linux installs its updates by "
                                 "itself: Settings > Raye Update.\n\nThe README says how to check a file. "
                                 f"Same files: {SOURCE}{folder}/")

    def one(item):
        folder, name, path, digest = item
        try:
            with tempfile.TemporaryDirectory() as tmp:
                file = get(path, tmp)
                if sha256(file) != digest:
                    raise Failed("the download does not have the checksum FILES gives")
                stale = there.get(folder, (None, {}))[1].get(name)
                if stale:  # an upload that was cut: GitHub keeps an empty entry
                    hub.delete_asset(stale["id"])
                hub.upload(ids[folder], name, file)
            say(f"sent {path}", flush=True)
            return None
        except (Failed, OSError) as e:
            return f"{path}: {e}"
    with ThreadPoolExecutor(WORKERS) as pool:
        return [error for error in pool.map(one, missing) if error]


def main():
    check = sys.argv[1:] == ["--check"]
    p = subprocess.run(["gpgv", "--keyring", str(HERE / "raye-archive-keyring.gpg"), str(HERE / "FILES.asc"),
                        str(HERE / "FILES")], capture_output=True, text=True)
    if p.returncode:
        raise Failed(f"the signature of FILES is not good: {p.stderr.strip()}")
    wanted = read_list((HERE / "FILES").read_text())
    hub = GitHub(os.environ.get("GITHUB_REPOSITORY", "Raye-Linux/package-files"), os.environ.get("GITHUB_TOKEN", ""))
    there = hub.releases()
    missing, wrong = compare(wanted, there)
    print(f"{sum(map(len, wanted.values()))} files, {len(missing)} missing, {len(wrong)} wrong", flush=True)
    errors = []
    if missing and not check:
        errors = send(hub, missing, there)
        missing, wrong = compare(wanted, hub.releases())
    for line in errors + wrong + [f"{m[2]} is missing" for m in missing]:
        print(f"ERROR {line}")
    print("INCOMPLETE" if missing or wrong else "every file is there")
    return 1 if missing or wrong else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Failed as e:
        sys.exit(f"ERROR {e}")
