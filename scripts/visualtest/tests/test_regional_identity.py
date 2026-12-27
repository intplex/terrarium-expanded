"""Regional resume identities follow actual producer inputs in a real Git tree."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from visualtest.previews.regional import code_identity


@unittest.skipUnless(
    shutil.which("git"), "Git is required to certify checkout identity"
)
class RegionalIdentityTests(unittest.TestCase):
    PRODUCER_FILES = (
        "common/src/main/java/terrain/Production.java",
        "common/src/main/resources/data/example/resource.json",
        "common/src/preview/java/Worker.java",
        "scripts/visualtest/__init__.py",
        "scripts/visualtest/__main__.py",
        "scripts/visualtest/commands/previews.py",
        "scripts/visualtest/runtime/process.py",
        "scripts/visualtest/previews/controller.py",
        "scripts/visualtest/maps/renderer.py",
        "scripts/visualtest/assets/map-viewer.js",
        "pyproject.toml",
        "scripts/visualtest/java/ScenarioDefinition.java",
        "scripts/visualtest/gradle/java-preview.gradle",
        "scripts/visualtest/cli.py",
        "datapacks/server-earth/schema/earth-world-preset.schema.json",
        "fabric/src/gametest/resources/scenario.schema.json",
        "common/gradle/earth-overworld-generator.gradle",
        "buildSrc/src/main/groovy/GeneratedResources.groovy",
        "gradlew",
        "gradlew.bat",
        "gradle/wrapper/gradle-wrapper.properties",
        "gradle/wrapper/gradle-wrapper.jar",
        "build.gradle",
        "settings.gradle",
        "gradle.properties",
    )
    NONPRODUCER_FILES = (
        "README.md",
        "documentation/visualtest/previews.md",
        "common/src/test/java/ProductionTest.java",
        "scripts/visualtest/tests/test_renderer.py",
        "scripts/visualtest/tests/fixtures/resource.json",
        "fabric/src/gametest/resources/scenarios/catalogue-entry.json",
    )

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name).resolve()
        self.output = self.project / "evidence"
        self.git("init", "--quiet")
        for relative in self.PRODUCER_FILES + self.NONPRODUCER_FILES:
            self.write(relative)
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", "Identity fixture")
        self.baseline = code_identity(self.project, self.output)
        self.assertEqual("complete", self.baseline["status"])
        self.assertFalse(self.baseline["dirty"])

    def git(self, *arguments):
        return subprocess.run(
            [
                "git",
                "-c",
                f"safe.directory={self.project.as_posix()}",
                "-c",
                "user.name=Visualtest fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-C",
                str(self.project),
                *arguments,
            ],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def write(self, relative, content=b"original fixture bytes\n"):
        path = self.project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def test_documentation_and_test_edits_preserve_identity_and_dirty_state(self):
        for relative in self.NONPRODUCER_FILES:
            self.write(relative, b"changed documentation or fixture\n")
        self.write("documentation/new-note.md")
        self.write("scripts/visualtest/tests/new_test.py")
        self.assertEqual(self.baseline, code_identity(self.project, self.output))

    def test_each_tracked_production_tool_schema_and_build_input_changes_identity(self):
        for relative in self.PRODUCER_FILES:
            with self.subTest(path=relative):
                path = self.write(relative, b"changed producer bytes\n")
                try:
                    changed = code_identity(self.project, self.output)
                    self.assertEqual("complete", changed["status"])
                    self.assertEqual(self.baseline["commit"], changed["commit"])
                    self.assertNotEqual(
                        self.baseline["sourceTreeSha256"], changed["sourceTreeSha256"]
                    )
                    self.assertTrue(changed["dirty"])
                finally:
                    path.write_bytes(b"original fixture bytes\n")
        self.assertEqual(self.baseline, code_identity(self.project, self.output))

    def test_untracked_producer_and_deleted_tracked_input_are_not_hidden(self):
        path = self.write("common/src/main/java/terrain/NewProduction.java")
        added = code_identity(self.project, self.output)
        self.assertEqual(self.baseline["filesHashed"] + 1, added["filesHashed"])
        self.assertNotEqual(
            self.baseline["sourceTreeSha256"], added["sourceTreeSha256"]
        )
        self.assertTrue(added["dirty"])
        path.unlink()
        (self.project / self.PRODUCER_FILES[0]).unlink()
        deleted = code_identity(self.project, self.output)
        self.assertEqual(self.baseline["filesHashed"] - 1, deleted["filesHashed"])
        self.assertNotEqual(
            self.baseline["sourceTreeSha256"], deleted["sourceTreeSha256"]
        )
        self.assertTrue(deleted["dirty"])

    def test_new_evidence_under_explicitly_excluded_output_preserves_identity(self):
        self.write("evidence/preview.json")
        self.write("evidence/common/src/main/java/Unrelated.java")
        self.assertEqual(self.baseline, code_identity(self.project, self.output))


if __name__ == "__main__":
    unittest.main()
