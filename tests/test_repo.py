import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from repo import choose_versions, available_releases
from pages import rewrite_primary, COMMON, REPOMD, sha


class PlanningTest(unittest.TestCase):
    def test_channels(self):
        releases = [{"tag_name": tag, "draft": draft, "prerelease": pre}
                    for tag, draft, pre in [
                        ("v7.0.2", False, False), ("v7.7.0", False, False),
                        ("v7.6", False, False), ("v7.8.0", False, True),
                        ("v8.0.0", True, False), ("v7.0.10", False, False)]]
        recipe = {"lts_series": "7.0", "release": 1, "testing": {"version": "7.7.0", "release": 2}}
        self.assertEqual(choose_versions(recipe, releases), {
            "lts": ("7.0.10", 1), "latest": ("7.7.0", 1), "testing": ("7.7.0", 2)})
        recipe["testing"] = None
        self.assertEqual(choose_versions(recipe, releases)["testing"], ("7.7.0", 1))


class PlatformReleaseTest(unittest.TestCase):
    def test_incomplete_package_does_not_block_other_package(self):
        targets = [
            dict(package="example", version="2.1.0", release=1, tag="example-v2.1.0-r1-el10",
                 platforms=[{"el":"10","arch":"x86_64"}], channels=["latest"]),
            dict(package="incus", version="7.7.0", release=1, tag="incus-v7.7.0-r1-el10",
                 platforms=[{"el":"10","arch":"x86_64"}], channels=["latest"]),
        ]
        result = available_releases(targets, {"incus-v7.7.0-r1-el10","example-v2.0.0-r1-el10"})
        self.assertEqual({r["tag"] for r in result}, {"incus-v7.7.0-r1-el10","example-v2.0.0-r1-el10"})
        self.assertEqual(len(available_releases(targets, {"incus-v7.7.0-r1-el10"})),1)

    def test_supported_platforms(self):
        from repo import EL_VERSIONS, RUNNERS
        self.assertEqual(EL_VERSIONS, ("10",))
        self.assertEqual(set(RUNNERS), {"x86_64", "aarch64"})
        for recipe in (Path(__file__).resolve().parents[1] / "packages").glob("*/package.json"):
            config = json.loads(recipe.read_text())
            self.assertEqual(config["platforms"]["el"], ["10"])
            self.assertEqual(set(config["platforms"]["arch"]), set(RUNNERS))


class IncusPackagingTest(unittest.TestCase):
    def test_upstream_build_and_runtime_gate(self):
        root = Path(__file__).resolve().parents[1]
        recipe = json.loads((root / "packages/incus/package.json").read_text())
        spec = (root / "packages/incus/incus.spec").read_text()
        self.assertIn("make %{?_smp_mflags} deps", spec)
        self.assertIn("make %{?_smp_mflags} build", spec)
        self.assertNotIn("go build -tags", spec)
        self.assertNotIn("%patch", spec)
        self.assertNotIn("rm -f po/zh", spec)
        self.assertIn("rpm-go-test", spec)
        self.assertTrue((root / recipe["runtime_test_script"]).is_file())
        workflow = (root / ".github/workflows/publish.yml").read_text()
        self.assertLess(workflow.index("run: bash scripts/test-rpm.sh"), workflow.index("name: rpm-${{ matrix.tag }}"))


class MetadataTest(unittest.TestCase):
    def test_absolute_location_and_recomputed_hashes(self):
        with tempfile.TemporaryDirectory() as t:
            directory = Path(t) / "repodata"
            directory.mkdir()
            raw = f'<metadata xmlns="{COMMON}" packages="1"><package type="rpm"><name>test</name><location href="test.rpm"/></package></metadata>'.encode()
            comp = gzip.compress(raw)
            (directory / "old-primary.xml.gz").write_bytes(comp)
            (directory / "repomd.xml").write_text(f'<repomd xmlns="{REPOMD}"><data type="primary"><checksum type="sha256">{sha(comp)}</checksum><open-checksum type="sha256">{sha(raw)}</open-checksum><location href="repodata/old-primary.xml.gz"/><size>{len(comp)}</size><open-size>{len(raw)}</open-size></data></repomd>')
            url = "https://github.com/ControlNodeService/Repo/releases/download/test/test.rpm"
            rewrite_primary(directory, {"test.rpm": url})
            data = ET.parse(directory / "repomd.xml").getroot().find(f"{{{REPOMD}}}data")
            new = Path(t) / data.find(f"{{{REPOMD}}}location").attrib["href"]
            self.assertEqual(data.find(f"{{{REPOMD}}}checksum").text, sha(new.read_bytes()))
            raw = gzip.decompress(new.read_bytes())
            self.assertEqual(data.find(f"{{{REPOMD}}}open-checksum").text, sha(raw))
            self.assertEqual(data.find(f"{{{REPOMD}}}open-size").text, str(len(raw)))
            loc = ET.fromstring(raw).find(f".//{{{COMMON}}}location")
            self.assertEqual(loc.attrib["{http://www.w3.org/XML/1998/namespace}base"] + loc.attrib["href"], url)
            self.assertFalse((directory / "old-primary.xml.gz").exists())


if __name__ == "__main__":
    unittest.main()
