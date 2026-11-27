import unittest
import inspect
from types import SimpleNamespace
from unittest.mock import patch
import tempfile
from pathlib import Path

from core.koi_loader.cloud_mirror import CloudMirrorEntry
from ui.mod_completion import cloud_actions as koi_zipmod_page
from ui.mod_completion import dependency_table


class _Harness:
    def __init__(self):
        self.koi_zipmod_mod_usage_rows = [
            {
                "guid": f"repo-available-{index}",
                "local_status": "仓库可补",
                "cloud_status": "",
            }
            for index in range(6)
        ] + [
            {
                "guid": "repo-missing",
                "local_status": "仓库未找到",
                "cloud_status": "未检查",
            }
        ]
        self.logs = []

    def log(self, text):
        self.logs.append(str(text))


class ZipmodCloudStatusMessageTests(unittest.TestCase):
    def test_finish_message_explains_cloud_check_scope(self):
        harness = _Harness()
        result = {
            "entries": [SimpleNamespace(guid="repo-missing", available=False, name="")],
            "total_items": 1,
            "errors": [],
        }

        with (
            patch.object(koi_zipmod_page, "refresh_mod_usage_table", lambda _self: None),
            patch.object(koi_zipmod_page, "_set_cloud_download_progress", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_set_zipmod_repository_busy", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page.QMessageBox, "information") as information,
        ):
            koi_zipmod_page._finish_cloud_status_check(harness, result)

        message = str(information.call_args.args[2])
        self.assertIn("云端可补 0 / 1", message)
        self.assertIn("待补或待确认的表格引用：7 条", message)
        self.assertIn("仓库可补：6 项", message)
        self.assertIn("仓库未找到：1 项", message)
        self.assertIn("本次云端检查（去重后）GUID / Shader：1 项", message)
        self.assertEqual(harness.koi_zipmod_mod_usage_rows[-1]["cloud_status"], "not_listed")

    def test_shader_summary_separates_unique_names_from_card_references(self):
        rows = [
            {"shader_name": "KKUTS", "local_status": "shader_unmatched"},
            {"shader_name": "kkuts", "local_status": "Shader缺失"},
            {"shader_name": "KKUSS", "local_status": "shader_missing"},
            {"shader_name": "Installed", "local_status": "shader_installed"},
        ]

        unique_names, references = dependency_table.shader_unmatched_counts(rows)
        summary = "\n".join(koi_zipmod_page._mod_usage_cloud_scope_summary(rows, 2))

        self.assertEqual((unique_names, references), (2, 3))
        self.assertIn("Shader 来源未匹配：2 个唯一名称（3 条卡片引用）", summary)

    def test_builtin_shader_is_not_counted_as_unmatched(self):
        rows = [
            {
                "shader_name": "Shader Forge/main_alpha",
                "local_status": dependency_table.LOCAL_SHADER_BUILTIN,
            },
            {"shader_name": "Unknown/Shader", "local_status": "shader_unmatched"},
        ]

        self.assertEqual(dependency_table.shader_unmatched_counts(rows), (1, 1))
        self.assertEqual(
            dependency_table.local_status_label(
                dependency_table.LOCAL_SHADER_BUILTIN
            ),
            "游戏内置 Shader",
        )

        report = SimpleNamespace(
            shader_resolution_for=lambda _name: SimpleNamespace(
                status="builtin",
                mod_name="",
                path="",
                relative_path="",
                diagnostic="built in",
            )
        )
        status, _name, _path, diagnostic = (
            dependency_table._queue_report_shader_status(
                report,
                SimpleNamespace(shader_name="Shader Forge/main_alpha"),
            )
        )
        self.assertEqual(status, dependency_table.LOCAL_SHADER_BUILTIN)
        self.assertEqual(diagnostic, "built in")

    def test_legacy_shader_missing_status_uses_unmatched_wording(self):
        self.assertEqual(
            dependency_table.normalize_local_status("shader_missing"),
            dependency_table.LOCAL_SHADER_UNMATCHED,
        )
        self.assertEqual(
            dependency_table.local_status_label("Shader缺失"),
            "Shader 来源未匹配",
        )

    def test_unlisted_shader_is_not_reported_as_confirmed_missing_mod(self):
        harness = _Harness()
        harness.koi_zipmod_mod_usage_rows = [
            {
                "guid": "",
                "shader_name": "Game/OrPluginShader",
                "local_status": "shader_unmatched",
                "cloud_status": "unchecked",
            }
        ]
        entry = SimpleNamespace(
            guid="",
            shader_name="Game/OrPluginShader",
            kind="shader",
            status="not_found",
            available=False,
            name="",
        )

        with (
            patch.object(koi_zipmod_page, "refresh_mod_usage_table", lambda _self: None),
            patch.object(koi_zipmod_page, "_set_cloud_download_progress", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_set_zipmod_repository_busy", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page.QMessageBox, "information") as information,
        ):
            koi_zipmod_page._finish_cloud_status_check(
                harness,
                {"entries": [entry], "total_items": 1, "errors": []},
            )

        row = harness.koi_zipmod_mod_usage_rows[0]
        message = str(information.call_args.args[2])
        self.assertEqual(row["cloud_status"], dependency_table.CLOUD_NOT_LISTED)
        self.assertIn("不代表缺失 zipmod", row["diagnostic"])
        self.assertIn("不等于缺失 Mod", message)

    def test_cloud_download_destination_prefers_matching_game_mods(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            repository = tmp / "repository"
            kk_mods = tmp / "kk" / "mods"
            kks_mods = tmp / "kks" / "mods"
            repository.mkdir()
            kk_mods.mkdir(parents=True)
            kks_mods.mkdir(parents=True)
            harness = _Harness()
            harness.koi_paths = {
                "kk_mods": str(kk_mods),
                "kks_mods": str(kks_mods),
                "mod_repository": str(repository),
            }

            self.assertEqual(
                koi_zipmod_page._cloud_download_destination_for_usage_row(
                    harness, {"game": "KK"}
                ),
                kk_mods,
            )
            self.assertEqual(
                koi_zipmod_page._cloud_download_destination_for_usage_row(
                    harness, {"game": "KKS"}
                ),
                kks_mods,
            )

    def test_cloud_download_destination_falls_back_to_repository(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            repository = tmp / "repository"
            repository.mkdir()
            harness = _Harness()
            harness.koi_paths = {
                "kk_mods": str(tmp / "missing-game-mods"),
                "mod_repository": str(repository),
            }

            self.assertEqual(
                koi_zipmod_page._cloud_download_destination_for_usage_row(
                    harness, {"game": "KK"}
                ),
                repository,
            )

    def test_cloud_download_destination_uses_kks_for_kk_when_only_kks_is_configured(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            kks_mods = tmp / "kks" / "mods"
            kks_mods.mkdir(parents=True)
            harness = _Harness()
            harness.koi_paths = {"kk_mods": "", "kks_mods": str(kks_mods)}

            self.assertEqual(
                koi_zipmod_page._cloud_download_destination_for_usage_row(
                    harness, {"game": "KK"}
                ),
                kks_mods,
            )

    def test_finished_download_status_uses_actual_game_mods_destination(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            repository = tmp / "repository"
            game_mods = tmp / "game" / "mods"
            repository.mkdir()
            game_mods.mkdir(parents=True)
            downloaded_path = game_mods / "Downloaded.zipmod"
            harness = _Harness()
            harness.koi_paths = {
                "kk_mods": str(game_mods),
                "mod_repository": str(repository),
            }
            harness.koi_zipmod_mod_usage_rows = [
                {
                    "guid": "downloaded-guid",
                    "local_status": "not_found",
                    "cloud_status": "available",
                    "_cloud_entry": SimpleNamespace(sha256="a" * 64),
                }
            ]

            with (
                patch.object(koi_zipmod_page, "refresh_mod_usage_table", lambda _self: None),
                patch.object(koi_zipmod_page, "_set_cloud_download_progress", lambda *_args, **_kwargs: None),
                patch.object(koi_zipmod_page, "_set_zipmod_repository_busy", lambda *_args, **_kwargs: None),
                patch.object(koi_zipmod_page.QMessageBox, "information"),
            ):
                koi_zipmod_page._finish_cloud_mod_download(
                    harness,
                    {
                        "downloaded": {"a" * 64: str(downloaded_path)},
                        "ok": 1,
                        "total": 1,
                    },
                )

            row = harness.koi_zipmod_mod_usage_rows[0]
            self.assertEqual(row["local_status"], dependency_table.LOCAL_DOWNLOADED)
            self.assertEqual(row["path"], str(downloaded_path))

    def test_cloud_status_check_uses_selected_dependency_rows_when_present(self):
        harness = _Harness()
        selected_rows = [
            {
                "guid": "selected-missing",
                "local_status": "仓库未找到",
                "cloud_status": "未检查",
            },
            {
                "guid": "selected-installed",
                "local_status": "已安装",
                "cloud_status": "",
            },
        ]
        captured = {}

        class _Signal:
            def connect(self, *_args, **_kwargs):
                return None

        class _Worker:
            def __init__(self, requirements, shaders, _config):
                captured["requirements"] = list(requirements)
                captured["shaders"] = list(shaders)
                self.progress = _Signal()
                self.finishedResult = _Signal()
                self.finished = _Signal()

            def start(self):
                captured["started"] = True

            def deleteLater(self):
                return None

        config = SimpleNamespace(is_ready=True, max_guids_per_request=80)

        with (
            patch.object(koi_zipmod_page, "_zipmod_repository_busy", return_value=False),
            patch.object(koi_zipmod_page, "_mod_usage_rows_for_current_scope", return_value=(selected_rows, True)),
            patch.object(koi_zipmod_page, "normalize_cloud_config", return_value=config),
            patch.object(koi_zipmod_page, "_set_cloud_download_progress", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_set_zipmod_repository_busy", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_CloudStatusCheckWorker", _Worker),
        ):
            koi_zipmod_page.check_mod_usage_cloud_status(harness)

        self.assertEqual(captured["requirements"], [{"guid": "selected-missing", "category": "", "slot": "", "property_name": ""}])
        self.assertEqual(captured["shaders"], [])
        self.assertTrue(captured["started"])

    def test_cloud_status_check_includes_guid_only_and_mismatch_rows(self):
        harness = _Harness()
        selected_rows = [
            {
                "guid": "guid-only",
                "category": "105",
                "slot": "1",
                "property_name": "hair",
                "local_status": dependency_table.LOCAL_GUID_ONLY,
            },
            {
                "guid": "version-mismatch",
                "category": "106",
                "slot": "2",
                "property_name": "clothes",
                "local_status": dependency_table.LOCAL_VERSION_MISMATCH,
            },
        ]
        captured = {}

        class _Signal:
            def connect(self, *_args, **_kwargs):
                return None

        class _Worker:
            def __init__(self, requirements, shaders, _config):
                captured["requirements"] = list(requirements)
                captured["shaders"] = list(shaders)
                self.progress = _Signal()
                self.finishedResult = _Signal()
                self.finished = _Signal()

            def start(self):
                captured["started"] = True

            def deleteLater(self):
                return None

        config = SimpleNamespace(is_ready=True, max_guids_per_request=80)
        with (
            patch.object(koi_zipmod_page, "_zipmod_repository_busy", return_value=False),
            patch.object(
                koi_zipmod_page,
                "_mod_usage_rows_for_current_scope",
                return_value=(selected_rows, True),
            ),
            patch.object(koi_zipmod_page, "normalize_cloud_config", return_value=config),
            patch.object(koi_zipmod_page, "_set_cloud_download_progress", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_set_zipmod_repository_busy", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_CloudStatusCheckWorker", _Worker),
        ):
            koi_zipmod_page.check_mod_usage_cloud_status(harness)

        self.assertEqual(
            captured["requirements"],
            [
                {
                    "guid": "guid-only",
                    "category": "105",
                    "slot": "1",
                    "property_name": "hair",
                },
                {
                    "guid": "version-mismatch",
                    "category": "106",
                    "slot": "2",
                    "property_name": "clothes",
                },
            ],
        )
        self.assertTrue(captured["started"])

    def test_finish_cloud_status_matches_same_guid_by_category_and_slot(self):
        harness = _Harness()
        harness.koi_zipmod_mod_usage_rows = [
            {
                "guid": "shared-guid",
                "category": "105",
                "slot": "1",
                "property_name": "hair",
                "local_status": dependency_table.LOCAL_NOT_FOUND,
            },
            {
                "guid": "shared-guid",
                "category": "106",
                "slot": "2",
                "property_name": "clothes",
                "local_status": dependency_table.LOCAL_GUID_ONLY,
            },
        ]
        entries = [
            CloudMirrorEntry(
                guid="shared-guid",
                status="available",
                name="Hair candidate",
                sha256="a" * 64,
                expected_guid="shared-guid",
                expected_category="105",
                expected_slot="1",
                expected_property_name="hair",
            ),
            CloudMirrorEntry(
                guid="shared-guid",
                status="available",
                name="Clothes candidate",
                sha256="b" * 64,
                expected_guid="shared-guid",
                expected_category="106",
                expected_slot="2",
                expected_property_name="clothes",
            ),
        ]

        with (
            patch.object(koi_zipmod_page, "refresh_mod_usage_table", lambda _self: None),
            patch.object(koi_zipmod_page, "_set_cloud_download_progress", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_set_zipmod_repository_busy", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page.QMessageBox, "information"),
        ):
            koi_zipmod_page._finish_cloud_status_check(
                harness,
                {"entries": entries, "total_items": 2, "errors": []},
            )

        rows = harness.koi_zipmod_mod_usage_rows
        self.assertEqual(rows[0]["cloud_name"], "Hair candidate")
        self.assertEqual(rows[0]["_cloud_entry"].sha256, "a" * 64)
        self.assertEqual(rows[1]["cloud_name"], "Clothes candidate")
        self.assertEqual(rows[1]["_cloud_entry"].sha256, "b" * 64)

    def test_cloud_worker_attaches_requirement_identity_to_legacy_response_order(self):
        requirements = [
            {
                "guid": "shared-guid",
                "category": "105",
                "slot": "1",
                "property_name": "hair",
            },
            {
                "guid": "shared-guid",
                "category": "106",
                "slot": "2",
                "property_name": "clothes",
            },
        ]
        entries = [
            CloudMirrorEntry(guid="shared-guid", status="not_found"),
            CloudMirrorEntry(guid="shared-guid", status="not_found"),
        ]
        worker = koi_zipmod_page._CloudStatusCheckWorker(
            requirements,
            [],
            SimpleNamespace(max_guids_per_request=80),
        )
        payloads = []
        worker.finishedResult.connect(payloads.append)

        with patch.object(
            koi_zipmod_page,
            "resolve_cloud_mirror_v2",
            return_value=SimpleNamespace(entries=entries, errors=[]),
        ):
            worker.run()

        resolved = payloads[0]["entries"]
        self.assertEqual(
            (
                resolved[0].expected_category,
                resolved[0].expected_slot,
                resolved[0].expected_property_name,
            ),
            ("105", "1", "hair"),
        )
        self.assertEqual(
            (
                resolved[1].expected_category,
                resolved[1].expected_slot,
                resolved[1].expected_property_name,
            ),
            ("106", "2", "clothes"),
        )

    def test_cloud_status_check_no_longer_skips_excluded_rows(self):
        harness = _Harness()
        selected_rows = [
            {
                "guid": "previously-excluded",
                "local_status": "仓库未找到",
                "cloud_status": "已排除",
            },
        ]
        captured = {}

        class _Signal:
            def connect(self, *_args, **_kwargs):
                return None

        class _Worker:
            def __init__(self, requirements, shaders, _config):
                captured["requirements"] = list(requirements)
                captured["shaders"] = list(shaders)
                self.progress = _Signal()
                self.finishedResult = _Signal()
                self.finished = _Signal()

            def start(self):
                captured["started"] = True

            def deleteLater(self):
                return None

        config = SimpleNamespace(is_ready=True, max_guids_per_request=80)

        with (
            patch.object(koi_zipmod_page, "_zipmod_repository_busy", return_value=False),
            patch.object(koi_zipmod_page, "_mod_usage_rows_for_current_scope", return_value=(selected_rows, True)),
            patch.object(koi_zipmod_page, "normalize_cloud_config", return_value=config),
            patch.object(koi_zipmod_page, "_set_cloud_download_progress", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_set_zipmod_repository_busy", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_CloudStatusCheckWorker", _Worker),
        ):
            koi_zipmod_page.check_mod_usage_cloud_status(harness)

        self.assertEqual(captured["requirements"], [{"guid": "previously-excluded", "category": "", "slot": "", "property_name": ""}])
        self.assertEqual(captured["shaders"], [])
        self.assertTrue(captured["started"])

    def test_cloud_status_check_scene_rows_send_only_guid_requirements(self):
        harness = _Harness()
        selected_rows = [
            {
                "guid": "scene-missing",
                "shader_name": "",
                "card_type": "scene",
                "source": "scene_modid",
                "target_folder": "ForStudioScenesLoading",
                "local_status": "仓库未找到",
                "cloud_status": "未检查",
            },
            {
                "guid": "",
                "shader_name": "ScenePluginEffect",
                "card_type": "scene",
                "local_status": "Shader缺失",
                "cloud_status": "未检查",
            },
        ]
        captured = {}

        class _Signal:
            def connect(self, *_args, **_kwargs):
                return None

        class _Worker:
            def __init__(self, requirements, shaders, _config):
                captured["requirements"] = list(requirements)
                captured["shaders"] = list(shaders)
                self.progress = _Signal()
                self.finishedResult = _Signal()
                self.finished = _Signal()

            def start(self):
                captured["started"] = True

            def deleteLater(self):
                return None

        config = SimpleNamespace(is_ready=True, max_guids_per_request=80)

        with (
            patch.object(koi_zipmod_page, "_zipmod_repository_busy", return_value=False),
            patch.object(koi_zipmod_page, "_mod_usage_rows_for_current_scope", return_value=(selected_rows, True)),
            patch.object(koi_zipmod_page, "normalize_cloud_config", return_value=config),
            patch.object(koi_zipmod_page, "_set_cloud_download_progress", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_set_zipmod_repository_busy", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_CloudStatusCheckWorker", _Worker),
        ):
            koi_zipmod_page.check_mod_usage_cloud_status(harness)

        self.assertEqual(captured["requirements"], [{"guid": "scene-missing", "category": "", "slot": "", "property_name": ""}])
        self.assertEqual(captured["shaders"], [])
        self.assertTrue(captured["started"])

    def test_finish_cloud_status_keeps_multi_candidate_details(self):
        harness = _Harness()
        harness.koi_zipmod_mod_usage_rows = [
            {
                "guid": "multi-guid",
                "local_status": "仓库未找到",
                "cloud_status": "未检查",
            }
        ]
        entry = SimpleNamespace(
            guid="multi-guid",
            kind="guid",
            status="multi_candidate",
            available=False,
            candidates=[
                {"name": "Candidate A", "sha256": "a" * 64, "ticket": "ticket-a", "status": "available"},
                {"name": "Candidate B", "sha256": "b" * 64, "ticket": "ticket-b", "status": "available"},
            ],
        )

        with (
            patch.object(koi_zipmod_page, "refresh_mod_usage_table", lambda _self: None),
            patch.object(koi_zipmod_page, "_set_cloud_download_progress", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page, "_set_zipmod_repository_busy", lambda *_args, **_kwargs: None),
            patch.object(koi_zipmod_page.QMessageBox, "information"),
        ):
            koi_zipmod_page._finish_cloud_status_check(harness, {"entries": [entry], "total_items": 1})

        row = harness.koi_zipmod_mod_usage_rows[0]
        self.assertEqual(row["cloud_status"], "multi_candidate")
        self.assertEqual(len(row["_cloud_candidates"]), 2)
        self.assertIs(row["_cloud_multi_entry"], entry)

    def test_cloud_candidate_entries_are_deduped_by_sha256(self):
        parent = SimpleNamespace(guid="multi-guid", kind="guid", shader_name="", match_confidence="multi_candidate")
        row = {
            "_cloud_multi_entry": parent,
            "_cloud_candidates": [
                {"name": "Candidate A", "sha256": "a" * 64, "ticket": ""},
                {"name": "Candidate A duplicate", "sha256": "a" * 64, "ticket": "ticket-a"},
                {"name": "Candidate B", "sha256": "b" * 64, "ticket": "ticket-b"},
            ],
        }

        entries = koi_zipmod_page._cloud_candidate_entries_for_row(row)

        self.assertEqual(len(entries), 2)
        self.assertEqual([entry.sha256 for entry in entries], ["a" * 64, "b" * 64])
        self.assertEqual(entries[0].ticket, "ticket-a")

    def test_cloud_candidate_dict_becomes_downloadable_entry(self):
        parent = SimpleNamespace(guid="multi-guid", kind="guid", shader_name="", match_confidence="multi_candidate")
        entry = koi_zipmod_page._cloud_candidate_entry_from_dict(
            parent,
            {
                "name": "Candidate A",
                "primary_guid": "primary-guid",
                "sha256": "a" * 64,
                "ticket": "ticket-a",
                "expected_guid": "multi-guid",
                "match_confidence": "multi_candidate",
            },
        )

        self.assertTrue(entry.available)
        self.assertEqual(entry.guid, "multi-guid")
        self.assertEqual(entry.primary_guid, "primary-guid")
        self.assertEqual(entry.ticket, "ticket-a")

    def test_cloud_candidate_dialog_uses_themed_dialog_shell(self):
        source = inspect.getsource(koi_zipmod_page._choose_cloud_candidate_for_row)

        self.assertIn("ThemedDialog", source)
        self.assertNotIn("QDialog(self)", source)

    def test_download_cloud_available_prompts_for_multi_candidate_and_queues_choice(self):
        harness = _Harness()
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            chosen = koi_zipmod_page.CloudMirrorEntry(
                guid="multi-guid",
                status="available",
                kind="guid",
                name="Chosen.zipmod",
                sha256="c" * 64,
                ticket="ticket-c",
                size=123,
            )
            row = {
                "guid": "multi-guid",
                "game": "KK",
                "local_status": "仓库未找到",
                "cloud_status": "云端多候选需确认",
                "_cloud_candidates": [{"name": "Chosen.zipmod", "sha256": "c" * 64, "ticket": "ticket-c", "status": "available"}],
                "_cloud_entry": None,
            }
            harness.koi_zipmod_mod_usage_rows = [row]
            harness.koi_paths = {
                "cloud_mirror": {"enabled": True, "endpoint": "https://worker.example"},
                "mod_repository": str(tmp / "repo"),
            }
            captured = {}

            class _Signal:
                def connect(self, *_args, **_kwargs):
                    return None

            class _Worker:
                def __init__(self, jobs, config):
                    captured["jobs"] = list(jobs)
                    captured["config"] = config
                    self.progress = _Signal()
                    self.transferProgress = _Signal()
                    self.finishedResult = _Signal()
                    self.finished = _Signal()

                def start(self):
                    captured["started"] = True

                def deleteLater(self):
                    return None

            config = SimpleNamespace(is_ready=True, max_guids_per_request=80)

            with (
                patch.object(koi_zipmod_page, "_zipmod_repository_busy", return_value=False),
                patch.object(koi_zipmod_page, "_mod_usage_rows_for_current_scope", return_value=([row], True)),
                patch.object(koi_zipmod_page, "normalize_cloud_config", return_value=config),
                patch.object(koi_zipmod_page, "_choose_cloud_candidate_for_row", return_value=chosen),
                patch.object(koi_zipmod_page, "refresh_mod_usage_table", lambda _self: None),
                patch.object(koi_zipmod_page, "_set_cloud_download_progress", lambda *_args, **_kwargs: None),
                patch.object(koi_zipmod_page, "_set_zipmod_repository_busy", lambda *_args, **_kwargs: None),
                patch.object(koi_zipmod_page.QMessageBox, "question", return_value=koi_zipmod_page.QMessageBox.StandardButton.Yes),
                patch.object(koi_zipmod_page, "_CloudModDownloadWorker", _Worker),
            ):
                koi_zipmod_page.download_mod_usage_cloud_available(harness)

            self.assertTrue(captured["started"])
            self.assertEqual(captured["jobs"][0]["entry"], chosen)
            self.assertEqual(captured["jobs"][0]["key"], "c" * 64)
            self.assertEqual(row["cloud_status"], "available")

    def test_download_cloud_available_can_queue_all_multi_candidates(self):
        harness = _Harness()
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            entries = [
                koi_zipmod_page.CloudMirrorEntry(
                    guid="multi-guid",
                    status="available",
                    kind="guid",
                    name=f"Chosen {index}.zipmod",
                    sha256=char * 64,
                    ticket=f"ticket-{char}",
                    size=123,
                )
                for index, char in enumerate(("c", "d"), start=1)
            ]
            row = {
                "guid": "multi-guid",
                "game": "KK",
                "local_status": "仓库未找到",
                "cloud_status": "云端多候选需确认",
                "_cloud_candidates": [{"name": item.name, "sha256": item.sha256, "ticket": item.ticket, "status": "available"} for item in entries],
                "_cloud_entry": None,
            }
            harness.koi_zipmod_mod_usage_rows = [row]
            harness.koi_paths = {
                "cloud_mirror": {"enabled": True, "endpoint": "https://worker.example"},
                "mod_repository": str(tmp / "repo"),
            }
            captured = {}

            class _Signal:
                def connect(self, *_args, **_kwargs):
                    return None

            class _Worker:
                def __init__(self, jobs, config):
                    captured["jobs"] = list(jobs)
                    captured["config"] = config
                    self.progress = _Signal()
                    self.transferProgress = _Signal()
                    self.finishedResult = _Signal()
                    self.finished = _Signal()

                def start(self):
                    captured["started"] = True

                def deleteLater(self):
                    return None

            config = SimpleNamespace(is_ready=True, max_guids_per_request=80)

            with (
                patch.object(koi_zipmod_page, "_zipmod_repository_busy", return_value=False),
                patch.object(koi_zipmod_page, "_mod_usage_rows_for_current_scope", return_value=([row], True)),
                patch.object(koi_zipmod_page, "normalize_cloud_config", return_value=config),
                patch.object(koi_zipmod_page, "_choose_cloud_candidate_for_row", return_value=entries),
                patch.object(koi_zipmod_page, "refresh_mod_usage_table", lambda _self: None),
                patch.object(koi_zipmod_page, "_set_cloud_download_progress", lambda *_args, **_kwargs: None),
                patch.object(koi_zipmod_page, "_set_zipmod_repository_busy", lambda *_args, **_kwargs: None),
                patch.object(koi_zipmod_page.QMessageBox, "question", return_value=koi_zipmod_page.QMessageBox.StandardButton.Yes),
                patch.object(koi_zipmod_page, "_CloudModDownloadWorker", _Worker),
            ):
                koi_zipmod_page.download_mod_usage_cloud_available(harness)

            self.assertTrue(captured["started"])
            self.assertEqual([job["key"] for job in captured["jobs"]], ["c" * 64, "d" * 64])
            self.assertEqual(row["cloud_status"], "available")
            self.assertIn("已选择全部云端候选", row["diagnostic"])


if __name__ == "__main__":
    unittest.main()
