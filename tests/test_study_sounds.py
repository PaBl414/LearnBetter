"""Study sound preference compatibility and device overrides."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from pydantic import ValidationError
from server.library import Library, DEVICE_FIELDS
from server.library_routes import Preferences


class StudySoundsTests(unittest.TestCase):
    def test_default_and_device_override(self):
        with TemporaryDirectory() as root:
            library = Library(Path(root))
            def command(base):
                return {"operation_id": str(uuid4()), "installation_id": library.installation_id, "base_revision": base}
            self.assertFalse(library.preferences("first")["global"]["study_sounds"])
            old = library.set_preferences("first", command(0), "global", {"volume": 30})
            self.assertFalse(old["global"]["study_sounds"])
            enabled = library.set_preferences("first", command(1), "global", {"study_sounds": True})
            self.assertTrue(enabled["global"]["study_sounds"])
            self.assertEqual(enabled["global"]["volume"], 30)
            self.assertIn("study_sounds", DEVICE_FIELDS)
            local = library.set_preferences("first", command(0), "local", {"study_sounds": False})
            self.assertFalse(local["local"]["study_sounds"])
            self.assertNotIn("study_sounds", library.preferences("second")["local"])
            reopened = Library(Path(root))
            self.assertTrue(reopened.preferences("second")["global"]["study_sounds"])
            reset = reopened.set_preferences("first", command(1), "local", {"study_sounds": None})
            self.assertNotIn("study_sounds", reset["local"])
            self.assertTrue(reset["global"]["study_sounds"])

    def test_strict_preference_contract(self):
        self.assertEqual(Preferences(study_sounds=True).model_dump(exclude_unset=True), {"study_sounds": True})
        self.assertEqual(Preferences(study_sounds=None).model_dump(exclude_unset=True), {"study_sounds": None})
        with self.assertRaises(ValidationError):
            Preferences(study_sounds="true")
