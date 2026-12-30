"""Functional tests for each pull request, using only local fixtures."""

import unittest


MODULES = (
    "stage_03_data", "stage_05_catalog", "stage_06_editor", "stage_08_assessment",
    "stage_09_flashcards", "stage_10_learning", "stage_11_exams", "stage_12_progress",
    "stage_13_games", "stage_18_rules", "stage_19_maintenance", "stage_21_accounts",
    "stage_22_registration", "test_api_errors", "test_change_feed", "test_linux_setup", "test_private_modules", "test_study_roadmap", "test_area_jkl", "test_study_sounds", "test_area_s", "test_area_t", "test_area_u", "test_area_v", "test_area_w", "test_area_x", "test_area_y",
)


if __name__ == "__main__":
    print("Outside this suite: browser journeys, legacy TLS, physical devices, model runs and benchmarks.", flush=True)
    suite = unittest.defaultTestLoader.loadTestsFromNames(["tests." + module for module in MODULES])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
