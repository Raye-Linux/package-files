"""sync.py against a GitHub made of dicts."""
import hashlib
import pathlib
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import sync  # noqa: E402

FILES = {"pool/main/r/raye-store/raye-store_2.0~rc1_all.deb": b"one", "pool/main/r/raye-store/raye-store_2.1_all.deb": b"two",
         "pool/main/r/raye-wine/raye-wine_1_all.deb": b"three"}


def listing(files=FILES):
    return "".join(f"{hashlib.sha256(b).hexdigest()}  {p}\n" for p, b in files.items())


class FakeHub:
    def __init__(self):
        self.data, self.next = {}, 1

    def releases(self):
        return {t: (i, dict(a)) for t, (i, a) in self.data.items()}

    def create(self, tag, title, body):
        assert tag not in self.data
        self.next += 1
        self.data[tag] = (self.next, {})
        return self.next

    def upload(self, release, name, file):
        assets = next(a for i, a in self.data.values() if i == release)
        assert name not in assets, "GitHub refuses a second file of the same name"
        self.next += 1
        assets[name] = {"id": self.next, "state": "uploaded", "digest": "sha256:" + sync.sha256(file)}

    def delete_asset(self, asset):
        for _, assets in self.data.values():
            for name in [n for n, a in assets.items() if a["id"] == asset]:
                del assets[name]


def server(files):
    def get(path, folder):
        if path not in files:
            raise sync.Failed("404")
        target = pathlib.Path(folder) / "file"
        target.write_bytes(files[path])
        return target
    return get


class Sync(unittest.TestCase):
    def run_once(self, hub, files=FILES):
        wanted, there = sync.read_list(listing()), hub.releases()
        errors = sync.send(hub, sync.compare(wanted, there)[0], there, server(files), lambda *a, **k: None)
        return errors, sync.compare(wanted, hub.releases())

    def test_every_file_goes_to_the_release_of_its_folder(self):
        hub = FakeHub()
        self.assertEqual(self.run_once(hub), ([], ([], [])))
        self.assertEqual(sorted(hub.data["pool/main/r/raye-store"][1]), ["raye-store_2.0.rc1_all.deb", "raye-store_2.1_all.deb"])

    def test_a_damaged_download_is_not_sent(self):
        path = "pool/main/r/raye-wine/raye-wine_1_all.deb"
        errors, (missing, _) = self.run_once(FakeHub(), FILES | {path: b"damaged"})
        self.assertIn("checksum", errors[0])
        self.assertEqual([m[2] for m in missing], [path])

    def test_a_missing_file_is_named_and_sent_the_next_time(self):
        hub, path = FakeHub(), "pool/main/r/raye-wine/raye-wine_1_all.deb"
        errors, (missing, _) = self.run_once(hub, {k: v for k, v in FILES.items() if k != path})
        self.assertEqual((len(errors), len(missing)), (1, 1))
        self.assertEqual(self.run_once(hub), ([], ([], [])))

    def test_an_upload_that_was_cut_is_done_again(self):
        hub = FakeHub()
        self.run_once(hub)
        hub.data["pool/main/r/raye-wine"][1]["raye-wine_1_all.deb"] = {"id": 99, "state": "starter", "digest": None}
        self.assertEqual(self.run_once(hub), ([], ([], [])))

    def test_a_file_with_other_contents_is_an_error_and_stays(self):
        hub = FakeHub()
        self.run_once(hub)
        hub.data["pool/main/r/raye-wine"][1]["raye-wine_1_all.deb"]["digest"] = "sha256:" + "0" * 64
        errors, (missing, wrong) = self.run_once(hub)
        self.assertEqual((errors, missing, len(wrong)), ([], [], 1))

    def test_strange_lines_are_refused(self):
        for line in ("abc  pool/x/y", "0" * 64 + "  pool/../etc/x", "0" * 64 + "  dists/x/y"):
            with self.assertRaises(sync.Failed):
                sync.read_list(line)

    def test_two_files_with_one_name_are_refused(self):
        with self.assertRaises(sync.Failed):
            sync.read_list(listing({"pool/a/x_1~2.deb": b"1", "pool/a/x_1.2.deb": b"2"}))


if __name__ == "__main__":
    unittest.main()
