import importlib
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace


class TelegramManagerTests(unittest.TestCase):
    def tearDown(self):
        tm = importlib.import_module("apkfx.telegram_mgr")
        tm.WORK = os.environ.get("PACKAGETRACE_TG_DATA", "work")
        tm.ACCOUNTS_DIR = os.path.join(tm.WORK, "tg_accounts")
        tm._REGISTRY_PATH = os.path.join(tm.ACCOUNTS_DIR, "registry.json")
        tm._CASES_PATH = os.path.join(tm.ACCOUNTS_DIR, "cases.json")
        tm._JOB_DIR = os.path.join(tm.ACCOUNTS_DIR, "state", "jobs")
        tm._JOBS.clear()

    def _load_module(self, root: str):
        tm = importlib.import_module("apkfx.telegram_mgr")
        tm.ACCOUNTS_DIR = os.path.join(root, "tg_accounts")
        tm.WORK = root
        tm._REGISTRY_PATH = os.path.join(tm.ACCOUNTS_DIR, "registry.json")
        tm._CASES_PATH = os.path.join(tm.ACCOUNTS_DIR, "cases.json")
        tm._JOB_DIR = os.path.join(tm.ACCOUNTS_DIR, "state", "jobs")
        tm._JOBS.clear()
        os.makedirs(tm.ACCOUNTS_DIR, exist_ok=True)
        os.makedirs(tm._JOB_DIR, exist_ok=True)
        return tm

    def _write_json(self, path: str, payload: dict):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)

    def test_account_root_is_case_scoped_and_acquisition_is_deduped(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            account = {
                "name": "suspect",
                "account_id": "acct123",
                "case_id": "caseA",
                "source": "authkey",
                "verified": True,
                "created_at": "2026-08-13T00:00:00+0000",
                "updated_at": "2026-08-13T00:00:00+0000",
                "acquisitions": [],
            }
            self._write_json(tm._REGISTRY_PATH, {"suspect": account})
            root = tm._account_paths(account)["root"]
            self.assertIn(os.path.join("cases", "caseA", "accounts", "acct123"), root)

            acq_root = os.path.join(root, "acquisitions", "acq1")
            self._write_json(os.path.join(acq_root, "result.json"), {
                "acquisition_id": "acq1",
                "status": "done",
                "created_at": "2026-08-13T01:00:00+0000",
                "finished_at": "2026-08-13T01:05:00+0000",
                "selection": {"include_messages": True},
                "stats": {"dialogs": 1, "messages": 2, "media": 0},
                "me": {"id": 7, "name": "n"},
                "contacts": [],
                "group_members": [
                    {"dialog_id": 20, "dialog_name": "group", "id": 8, "name": "Leo", "username": "leo", "role": "member"},
                    {"dialog_id": 20, "dialog_name": "group", "id": 9, "name": "Admin", "role": "Admin"},
                ],
                "dialogs": [{"id": 10, "name": "chat", "is_group": False, "is_channel": False,
                             "messages": [{"id": 1, "date": "2026-08-13T00:00:00+0000", "out": False, "sender_id": 1, "text": "a"},
                                          {"id": 2, "date": "2026-08-13T00:01:00+0000", "out": True, "sender_id": 7, "text": "b"}]}],
            })
            rows = tm.list_acquisitions("suspect")
            self.assertEqual([r["acquisition_id"] for r in rows], ["acq1"])
            merged = tm.acquisition_data("suspect")
            self.assertEqual(merged["stats"]["messages"], 2)
            self.assertEqual(merged["stats"]["acquisitions"], 1)
            self.assertEqual(merged["stats"]["group_members"], 2)
            self.assertEqual([m["name"] for m in merged["group_members"]], ["Leo", "Admin"])

            summary = tm.acquisition_data("suspect", include_messages=False)
            self.assertEqual(summary["stats"]["messages"], 2)
            self.assertEqual(summary["dialogs"][0]["count"], 2)
            self.assertEqual(summary["dialogs"][0]["messages"], [])

            lightweight = tm.acquisition_data("suspect", include_messages=False, include_group_members=False)
            self.assertEqual(lightweight["group_members"], [])
            self.assertEqual(lightweight["stats"]["group_members"], 2)
            self.assertEqual(lightweight["group_member_groups"], [{"id": "20", "name": "group", "count": 2}])

            member_page = tm.acquisition_group_members("suspect", 20, limit=1, member_name="Leo")
            self.assertEqual(member_page["total"], 2)
            self.assertEqual(member_page["filtered_total"], 1)
            self.assertEqual([row["name"] for row in member_page["items"]], ["Leo"])
            self.assertEqual(member_page["group"]["name"], "group")

            detail = tm.acquisition_dialog_data("suspect", 10)
            self.assertEqual(detail["dialog"]["count"], 2)
            self.assertEqual([m["id"] for m in detail["dialog"]["messages"]], [1, 2])

    def test_ocr_sidecar_is_merged_and_searchable(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            account = {
                "name": "suspect",
                "account_id": "acct123",
                "case_id": "caseA",
                "source": "authkey",
                "verified": True,
                "created_at": "2026-08-13T00:00:00+0000",
                "updated_at": "2026-08-13T00:00:00+0000",
                "acquisitions": [],
            }
            self._write_json(tm._REGISTRY_PATH, {"suspect": account})
            root = tm._account_paths(account)["root"]
            acq_root = os.path.join(root, "acquisitions", "acq1")
            self._write_json(os.path.join(acq_root, "result.json"), {
                "acquisition_id": "acq1",
                "status": "done",
                "created_at": "2026-08-13T01:00:00+0000",
                "finished_at": "2026-08-13T01:05:00+0000",
                "selection": {"include_messages": True, "include_media": True},
                "stats": {"dialogs": 1, "messages": 1, "media": 1},
                "me": {"id": 7, "name": "n"},
                "contacts": [],
                "dialogs": [{"id": 10, "name": "chat", "is_group": False, "is_channel": False,
                             "messages": [{"id": 5, "date": "2026-08-13T00:00:00+0000", "out": False, "sender_id": 1,
                                           "text": "", "media_file": "cases/caseA/accounts/acct123/acquisitions/acq1/media/10_5.jpg",
                                           "media_sha256": "abc"}]}],
            })
            self._write_json(os.path.join(acq_root, "derived", "ocr_index.json"), {
                "schema_version": 1,
                "kind": "telegram_media_ocr_index",
                "acquisition_id": "acq1",
                "items": [{"dialog_id": 10, "message_id": 5, "media_sha256": "abc", "text": "简历Xray免费社工库"}],
            })
            merged = tm.acquisition_data("suspect")
            msg = merged["dialogs"][0]["messages"][0]
            self.assertEqual(msg["media_ocr_text"], "简历Xray免费社工库")
            hits = tm.acquisition_search("suspect", "社工库")
            self.assertEqual(hits["total"], 1)
            self.assertEqual(hits["hits"][0]["media_ocr_text"], "简历Xray免费社工库")

    def test_bundled_ocr_creates_searchable_derivative_without_changing_evidence(self):
        from PIL import Image, ImageDraw, ImageFont
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            account = {"name":"fixture", "account_id":"acct-ocr", "case_id":"test-ocr", "acquisitions":[]}
            self._write_json(tm._REGISTRY_PATH, {"fixture":account})
            acq = Path(tm._account_paths(account)["root"])/"acquisitions"/"acq1"
            media = acq/"media"/"中文 fixture.png"; media.parent.mkdir(parents=True)
            image = Image.new("RGB", (1000,170), "white")
            ImageDraw.Draw(image).text((30,30), "Invoice TEST 20261001", font=ImageFont.truetype("C:/Windows/Fonts/msyh.ttc",44), fill="black")
            image.save(media)
            self._write_json(str(acq/"result.json"), {
                "acquisition_id":"acq1", "status":"done", "stats":{"dialogs":1,"messages":2,"media":2},
                "dialogs":[{"id":10, "name":"fixture", "messages":[
                    {"id":1,"text":"", "media_file":tm._archive_relative(str(media))},
                    {"id":2,"text":"", "media_file":tm._archive_relative(str(acq/"media/missing.png"))}]}]})
            self._write_json(str(acq/"manifest.json"), {"synthetic":True})
            self._write_json(str(acq/"signature.json"), {"synthetic":True})
            originals = {file: file.read_bytes() for file in (media, acq/"result.json", acq/"manifest.json", acq/"signature.json")}
            result=tm.build_ocr_index("fixture")
            self.assertEqual(result["status"], "ok", result)
            self.assertEqual(result["items"],2)
            self.assertEqual(result["acquisitions"][0]["errors"],1)
            sidecar=acq/"derived/ocr_index.json"
            derived=json.loads(sidecar.read_text(encoding="utf-8"))
            self.assertEqual(derived["engine_source"],"bundled")
            self.assertIn("Invoice",derived["items"][0]["text"])
            self.assertEqual(derived["items"][1]["error"],"media file missing")
            self.assertTrue((acq/"derived/OCR_INDEX.sha256").read_text().startswith(hashlib.sha256(sidecar.read_bytes()).hexdigest()))
            self.assertEqual(tm.acquisition_search("fixture","Invoice")["total"],1)
            for file,content in originals.items(): self.assertEqual(file.read_bytes(),content)
            cached=tm.build_ocr_index("fixture")["acquisitions"][0]
            self.assertEqual(cached["status"],"exists")
            self.assertEqual(cached["errors"],1)

    def test_revoke_account_only_removes_session(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            account = {
                "name": "suspect",
                "account_id": "acct123",
                "case_id": "caseA",
                "source": "authkey",
                "verified": True,
                "created_at": "2026-08-13T00:00:00+0000",
                "updated_at": "2026-08-13T00:00:00+0000",
                "acquisitions": [],
            }
            self._write_json(tm._REGISTRY_PATH, {"suspect": account})
            session = tm._account_paths(account)["session"]
            Path(session).parent.mkdir(parents=True, exist_ok=True)
            Path(session).write_bytes(b"session")
            evidence = os.path.join(tm._account_paths(account)["root"], "acquisitions", "acq1", "result.json")
            self._write_json(evidence, {"acquisition_id": "acq1", "status": "done", "created_at": "2026-08-13T01:00:00+0000", "stats": {"dialogs": 0, "messages": 0, "media": 0}})

            out = tm.revoke_account("suspect")
            self.assertTrue(out["deleted"])
            self.assertFalse(os.path.exists(session))
            self.assertTrue(os.path.exists(evidence))

    def test_account_summary_exposes_latest_acquisition(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            account = {
                "name": "suspect",
                "account_id": "acct123",
                "case_id": "caseA",
                "source": "authkey",
                "verified": True,
                "created_at": "2026-08-13T00:00:00+0000",
                "updated_at": "2026-08-13T00:00:00+0000",
                "acquisitions": [],
            }
            self._write_json(tm._REGISTRY_PATH, {"suspect": account})
            root = tm._account_paths(account)["root"]
            self._write_json(os.path.join(root, "acquisitions", "a1", "result.json"), {
                "acquisition_id": "a1",
                "status": "done",
                "created_at": "2026-08-13T01:00:00+0000",
                "finished_at": "2026-08-13T01:05:00+0000",
                "stats": {"dialogs": 1, "messages": 1, "media": 0},
            })
            self._write_json(os.path.join(root, "acquisitions", "a2", "result.json"), {
                "acquisition_id": "a2",
                "status": "done",
                "created_at": "2026-08-13T02:00:00+0000",
                "finished_at": "2026-08-13T02:05:00+0000",
                "stats": {"dialogs": 2, "messages": 2, "media": 1},
            })
            summary = tm.list_accounts()[0]
            self.assertEqual(summary["latest_acquisition"]["acquisition_id"], "a2")
            self.assertEqual(len(summary["acquisitions"]), 2)

    def test_cases_group_multiple_accounts_and_custom_root(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            custom = os.path.join(td, "custom_case_root")
            case = tm.create_case("caseB", title="案件B", save_path=custom)
            self.assertEqual(case["case_id"], "caseB")
            self.assertEqual(case["root"], os.path.abspath(custom))

            a1 = tm._account_entry_or_create("suspect_a", dc_id=2, case_id="caseB")
            a2 = tm._account_entry_or_create("suspect_b", dc_id=4, case_id="caseB")
            self.assertTrue(tm._account_paths(a1)["root"].startswith(os.path.abspath(custom) + os.sep))
            self.assertTrue(tm._account_paths(a2)["root"].startswith(os.path.abspath(custom) + os.sep))

            cases = {c["case_id"]: c for c in tm.list_cases()}
            self.assertIn("caseB", cases)
            self.assertEqual(cases["caseB"]["account_count"], 2)
            self.assertEqual(sorted(a["display_name"] for a in cases["caseB"]["accounts"]), ["suspect_a", "suspect_b"])

    def test_case_default_root_uses_case_title_and_avoids_collision(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            case1 = tm.create_case("case_001", title="测试案件")
            case2 = tm.create_case("case_002", title="测试案件")

            self.assertTrue(case1["root"].endswith(os.path.join("cases", "测试案件")))
            self.assertTrue(case2["root"].endswith(os.path.join("cases", "测试案件_case_002")))
            self.assertNotEqual(case1["root"], case2["root"])

    def test_legacy_session_is_copied_into_account_private_space(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            legacy = os.path.join(tm.ACCOUNTS_DIR, "suspect.session")
            Path(legacy).write_bytes(b"legacy-session")
            account = {
                "name": "suspect",
                "session": legacy,
                "source": "phone",
                "created_at": "2026-08-13T00:00:00+0000",
                "updated_at": "2026-08-13T00:00:00+0000",
                "acquisitions": [],
            }
            self._write_json(tm._REGISTRY_PATH, {"suspect": account})

            entry = tm._account_entry("suspect")
            canonical = tm._account_paths(entry)["session"]
            self.assertTrue(os.path.exists(canonical))
            self.assertEqual(Path(canonical).read_bytes(), b"legacy-session")
            self.assertTrue(os.path.exists(legacy))

    def test_legacy_dump_is_visible_as_acquisition_and_merged(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            account = {
                "name": "suspect",
                "account_id": "acct123",
                "case_id": "caseA",
                "source": "phone",
                "verified": True,
                "created_at": "2026-08-13T00:00:00+0000",
                "updated_at": "2026-08-13T00:00:00+0000",
                "acquisitions": [],
            }
            self._write_json(tm._REGISTRY_PATH, {"suspect": account})
            legacy_json = os.path.join(tm.ACCOUNTS_DIR, "dumps", "suspect", "dump_20260813_010203.json")
            self._write_json(legacy_json, {
                "created_at": "2026-08-13T01:02:03+0000",
                "finished_at": "2026-08-13T01:03:03+0000",
                "me": {"id": 7, "name": "n"},
                "contacts": [],
                "dialogs": [{"id": 10, "name": "legacy", "messages": [
                    {"id": 1, "date": "2026-08-13T01:02:30+0000", "out": False, "sender_id": 8, "text": "old"}
                ]}],
            })
            rows = tm.list_acquisitions("suspect")
            self.assertEqual(rows[0]["acquisition_id"], "legacy_20260813_010203")
            data = tm.acquisition_data("suspect")
            self.assertEqual(data["stats"]["messages"], 1)
            self.assertEqual(data["dialogs"][0]["messages"][0]["sources"][0]["acquisition_id"], "legacy_20260813_010203")

    def test_acquisition_list_is_not_job_list(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            account = {
                "name": "suspect",
                "account_id": "acct123",
                "case_id": "caseA",
                "source": "authkey",
                "verified": True,
                "created_at": "2026-08-13T00:00:00+0000",
                "updated_at": "2026-08-13T00:00:00+0000",
                "acquisitions": [],
            }
            self._write_json(tm._REGISTRY_PATH, {"suspect": account})
            root = tm._account_paths(account)["root"]
            self._write_json(os.path.join(root, "acquisitions", "a1", "result.json"), {
                "acquisition_id": "a1",
                "status": "done",
                "created_at": "2026-08-13T01:00:00+0000",
                "finished_at": "2026-08-13T01:05:00+0000",
                "stats": {"dialogs": 1, "messages": 1, "media": 0},
            })
            job = tm._new_job("suspect", {})
            self.assertEqual(tm.acquisition_list("suspect")[0]["acquisition_id"], "a1")
            self.assertEqual(tm.job_list("suspect")[0]["job_id"], job["job_id"])

    def test_intake_source_is_copied_into_account_space(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            entry = tm._account_entry_or_create("suspect", case_id="caseA")
            src = os.path.join(td, "tgnet.dat")
            Path(src).write_bytes(b"tgnet-evidence")
            rec = tm._preserve_intake(entry, src, "tgnet", auth_key=b"a" * 256)
            preserved = os.path.join(tm.ACCOUNTS_DIR, rec["preserved"])
            self.assertTrue(os.path.exists(preserved))
            self.assertEqual(Path(preserved).read_bytes(), b"tgnet-evidence")
            self.assertEqual(rec["sha256"], tm._sha256_file(preserved))
            self.assertEqual(rec["auth_key_sha256"], __import__("hashlib").sha256(b"a" * 256).hexdigest())

    def test_partial_seal_writes_result_manifest_and_signature(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            entry = tm._account_entry_or_create("suspect", case_id="caseA")
            root = os.path.join(tm._account_paths(entry)["acquisitions"], "partial1")
            paths = {
                "acq_root": root,
                "media_dir": os.path.join(root, "media"),
                "progress": os.path.join(root, "progress.json"),
                "request": os.path.join(root, "request.json"),
                "result": os.path.join(root, "result.json"),
                "view_md": os.path.join(root, "view.md"),
                "view_html": os.path.join(root, "view.html"),
                "manifest": os.path.join(root, "manifest.json"),
            }
            request = {"name": "suspect", "selection": {"include_messages": True}}
            out = {
                "account": {"name": "suspect", "account_id": entry["account_id"], "case_id": "caseA"},
                "selection": request["selection"],
                "status": "cancelled",
                "acquisition_id": "partial1",
                "created_at": "2026-08-13T01:00:00+0000",
                "finished_at": "2026-08-13T01:01:00+0000",
                "me": {},
                "contacts": [],
                "dialogs": [],
                "progress": {"phase": "cancelled", "done": 0, "total": 1, "percent": 0, "label": "cancel"},
                "errors": [{"stage": "cancelled", "error": "stop"}],
            }
            result = tm._seal_acquisition(entry, request, out, paths, "20260813_010000")
            self.assertEqual(result["status"], "cancelled")
            for rel in ("result.json", "manifest.json", "signature.json", "MANIFEST.sha256"):
                self.assertTrue(os.path.exists(os.path.join(root, rel)), rel)

    def test_raw_tl_recorder_preserves_binary_and_manifest_includes_it(self):
        class FakeTL:
            CONSTRUCTOR_ID = 0x1234ABCD

            def __bytes__(self):
                return b"telegram-tl-binary"

            def to_dict(self):
                return {"_": "FakeTL", "payload": b"evidence"}

        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            entry = tm._account_entry_or_create("suspect", case_id="caseA")
            root = os.path.join(tm._account_paths(entry)["acquisitions"], "raw1")
            recorder = tm._RawTLRecorder(root, "raw1")
            ref = recorder.record("message", FakeTL(), dialog_id=-1001, message_id=7)
            recorder.close()

            self.assertEqual(ref["constructor_id"], "1234abcd")
            self.assertEqual(ref["record"], 1)
            raw_path = os.path.join(root, "raw", "tl_objects.jsonl")
            with open(raw_path, encoding="utf-8") as fh:
                raw = json.loads(fh.readline())
            self.assertEqual(raw["payload_encoding"], "tl-binary-base64")
            self.assertEqual(raw["payload_origin"], "telethon_object_reserialization")
            self.assertFalse(raw["network_transport_captured"])
            self.assertEqual(raw["payload_sha256"], __import__("hashlib").sha256(b"telegram-tl-binary").hexdigest())
            self.assertEqual(raw["tl_dict"]["payload"]["size"], 8)

            paths = {
                "acq_root": root,
                "media_dir": os.path.join(root, "media"),
                "raw_dir": os.path.join(root, "raw"),
                "progress": os.path.join(root, "progress.json"),
                "request": os.path.join(root, "request.json"),
                "result": os.path.join(root, "result.json"),
                "view_md": os.path.join(root, "view.md"),
                "view_html": os.path.join(root, "view.html"),
                "manifest": os.path.join(root, "manifest.json"),
            }
            request = {"name": "suspect", "selection": {"include_messages": True}}
            out = {
                "account": {"name": "suspect", "account_id": entry["account_id"], "case_id": "caseA"},
                "selection": request["selection"],
                "status": "done",
                "acquisition_id": "raw1",
                "created_at": "2026-08-14T01:00:00+0000",
                "finished_at": "2026-08-14T01:01:00+0000",
                "me": {},
                "contacts": [],
                "dialogs": [],
                "raw_capture": recorder.summary(),
                "progress": {"phase": "done", "done": 0, "total": 0, "percent": 100, "label": "done"},
                "errors": [],
            }
            tm._seal_acquisition(entry, request, out, paths, "20260814_010000")
            manifest = json.loads(Path(paths["manifest"]).read_text(encoding="utf-8"))
            self.assertIn("raw/tl_objects.jsonl", manifest["files"])
            self.assertEqual(manifest["raw_capture"]["records"], 1)
            self.assertFalse(manifest["raw_capture"]["network_transport_captured"])
            listed = tm.list_acquisitions("suspect")[0]
            self.assertEqual(listed["raw_records"], 1)

    def test_profile_photo_file_is_counted_and_sealed_in_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            entry = tm._account_entry_or_create("suspect", case_id="caseA")
            root = os.path.join(tm._account_paths(entry)["acquisitions"], "avatar1")
            media_dir = os.path.join(root, "media")
            avatar = os.path.join(media_dir, "profile_photos", "user_42_99.jpg")
            Path(avatar).parent.mkdir(parents=True, exist_ok=True)
            Path(avatar).write_bytes(b"telegram-avatar-evidence")
            avatar_sha256 = tm._sha256_file(avatar)
            paths = {
                "acq_root": root,
                "media_dir": media_dir,
                "raw_dir": os.path.join(root, "raw"),
                "progress": os.path.join(root, "progress.json"),
                "request": os.path.join(root, "request.json"),
                "result": os.path.join(root, "result.json"),
                "view_md": os.path.join(root, "view.md"),
                "view_html": os.path.join(root, "view.html"),
                "manifest": os.path.join(root, "manifest.json"),
            }
            request = {"name": "suspect", "selection": {"include_profile_photos": True}}
            out = {
                "account": {"name": "suspect", "account_id": entry["account_id"], "case_id": "caseA"},
                "selection": request["selection"],
                "status": "done",
                "acquisition_id": "avatar1",
                "created_at": "2026-08-14T02:00:00+0000",
                "finished_at": "2026-08-14T02:01:00+0000",
                "me": {"id": 42, "name": "Me"},
                "me_full": {
                    "status": "collected",
                    "entity_type": "user",
                    "entity": {"id": 42, "name": "Me"},
                    "profile_photos": [{
                        "entity_type": "user",
                        "entity_id": 42,
                        "photo_id": 99,
                        "media_file": os.path.relpath(avatar, tm.ACCOUNTS_DIR),
                        "media_sha256": avatar_sha256,
                        "media_size": os.path.getsize(avatar),
                    }],
                },
                "dialogs": [],
                "contacts": [],
                "progress": {"phase": "done", "done": 0, "total": 0, "percent": 100, "label": "done"},
                "errors": [],
            }
            tm._seal_acquisition(entry, request, out, paths, "20260814_020000")
            result = json.loads(Path(paths["result"]).read_text(encoding="utf-8"))
            manifest = json.loads(Path(paths["manifest"]).read_text(encoding="utf-8"))
            rel_avatar = "media/profile_photos/user_42_99.jpg"
            self.assertEqual(result["stats"]["profile_photo_files"], 1)
            self.assertEqual(result["stats"]["profile_photo_metadata"], 1)
            self.assertEqual(manifest["files"][rel_avatar], avatar_sha256)

    def test_media_resolver_only_allows_sealed_media_directories(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            acquisition_media = os.path.join(
                tm.ACCOUNTS_DIR, "cases", "caseA", "accounts", "acct1",
                "acquisitions", "acq1", "media", "photo.jpg",
            )
            legacy_media = os.path.join(tm.ACCOUNTS_DIR, "dumps", "old", "media_20260814", "voice.ogg")
            private_session = os.path.join(
                tm.ACCOUNTS_DIR, "cases", "caseA", "accounts", "acct1", "private", "account.session",
            )
            raw_tl = os.path.join(
                tm.ACCOUNTS_DIR, "cases", "caseA", "accounts", "acct1",
                "acquisitions", "acq1", "raw", "tl_objects.jsonl",
            )
            for path in (acquisition_media, legacy_media, private_session, raw_tl):
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                Path(path).write_bytes(b"evidence")

            rel = lambda path: os.path.relpath(path, tm.ACCOUNTS_DIR)
            self.assertEqual(tm.resolve_archive_media_path(rel(acquisition_media)), os.path.realpath(acquisition_media))
            self.assertEqual(tm.resolve_archive_media_path(rel(legacy_media)), os.path.realpath(legacy_media))
            self.assertEqual(tm.resolve_archive_media_path(rel(private_session)), "")
            self.assertEqual(tm.resolve_archive_media_path(rel(raw_tl)), "")
            self.assertEqual(tm.resolve_archive_media_path("../../etc/passwd"), "")

    def test_rich_message_projection_keeps_service_reactions_and_media(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            reaction = SimpleNamespace(emoticon="🔥")
            reactions = SimpleNamespace(
                results=[SimpleNamespace(reaction=reaction, count=3, chosen_order=0)],
                to_dict=lambda: {"_": "MessageReactions", "results": [{"count": 3}]},
            )
            action = SimpleNamespace(
                users=[101, 102],
                to_dict=lambda: {"_": "MessageActionChatAddUser", "users": [101, 102]},
            )
            media = SimpleNamespace(
                geo=SimpleNamespace(lat=30.1, long=120.2),
                to_dict=lambda: {"_": "MessageMediaGeo", "geo": {"lat": 30.1, "long": 120.2}},
            )
            message = SimpleNamespace(
                id=9,
                date=__import__("datetime").datetime(2026, 8, 14, tzinfo=__import__("datetime").timezone.utc),
                out=False,
                sender_id=101,
                message="",
                media=media,
                action=action,
                reply_to=None,
                fwd_from=None,
                reactions=reactions,
                replies=SimpleNamespace(replies=4, to_dict=lambda: {"_": "MessageReplies", "replies": 4}),
                edit_date=None,
                views=12,
                forwards=2,
                grouped_id=88,
                pinned=True,
                mentioned=False,
                media_unread=False,
                silent=False,
                post=False,
                from_scheduled=False,
                noforwards=False,
                invert_media=False,
                offline=False,
            )
            rec = tm._message_to_evidence(message, raw_ref={"record": 7, "payload_sha256": "a" * 64})
            self.assertEqual(rec["service_action_type"], "SimpleNamespace")
            self.assertEqual(rec["reaction_summary"], [{"type": "simplenamespace", "value": "🔥", "count": 3, "chosen": True}])
            self.assertEqual(rec["reply_count"], 4)
            self.assertEqual(rec["views"], 12)
            self.assertEqual(rec["forwards"], 2)
            self.assertEqual(rec["grouped_id"], 88)
            self.assertTrue(rec["flags"]["pinned"])
            self.assertEqual(rec["media_metadata"]["_"], "MessageMediaGeo")
            self.assertEqual(rec["raw_ref"]["record"], 7)

    def test_selection_accepts_dialog_type_tree_and_rejects_unknown(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            sel = tm._selection_defaults({"dialog_types": ["bot", "group_forum"], "media_types": []})
            self.assertEqual(sel["dialog_types"], ["bot", "group_forum"])
            with self.assertRaises(ValueError):
                tm._selection_defaults({"dialog_types": ["not_a_tg_dialog_type"]})

    def test_selection_accepts_bounded_async_concurrency(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            sel = tm._selection_defaults({"dialog_workers": 4, "media_workers": 8, "media_types": []})
            self.assertEqual(sel["dialog_workers"], 4)
            self.assertEqual(sel["media_workers"], 8)
            with self.assertRaises(ValueError):
                tm._selection_defaults({"dialog_workers": 0})
            with self.assertRaises(ValueError):
                tm._selection_defaults({"media_workers": 17})

    def test_selection_defaults_do_not_impose_quantity_caps(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            sel = tm._selection_defaults({"media_types": []})
            self.assertEqual(sel["dialog_limit"], 0)
            self.assertEqual(sel["msg_limit"], 0)
            self.assertEqual(sel["media_cap"], 0)
            self.assertEqual(sel["profile_photo_limit"], 0)
            self.assertTrue(sel["include_entity_details"])
            self.assertTrue(sel["include_profile_photos"])
            self.assertIsNone(tm._telethon_limit(sel["dialog_limit"]))
            self.assertIsNone(tm._telethon_limit(sel["msg_limit"]))
            self.assertEqual(tm._telethon_limit(25), 25)

    def test_extended_selection_is_explicit_and_quantity_limits_are_unbounded_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            sel = tm._selection_defaults({"media_types": []})
            self.assertTrue(sel["include_forum_topics"])
            self.assertTrue(sel["include_referenced_messages"])
            self.assertTrue(sel["include_album_groups"])
            self.assertTrue(sel["include_media_details"])
            for field in (
                "include_admin_log", "include_join_requests", "include_invite_history",
                "include_group_member_management", "include_group_calls",
                "include_scheduled_messages", "include_drafts", "include_dialog_folders",
            ):
                self.assertFalse(sel[field], field)
            for field in (
                "forum_topic_limit", "forum_reply_limit", "reference_limit", "admin_log_limit",
                "join_request_limit", "invite_limit", "invite_importer_limit",
                "group_call_participant_limit",
            ):
                self.assertEqual(sel[field], 0, field)
            enabled = tm._selection_defaults({"include_admin_log": True, "admin_log_limit": 25, "media_types": []})
            self.assertTrue(enabled["include_admin_log"])
            self.assertEqual(enabled["admin_log_limit"], 25)

    def test_media_detail_projects_voice_video_and_sticker_attributes(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            Audio = type("DocumentAttributeAudio", (), {})
            Video = type("DocumentAttributeVideo", (), {})
            Sticker = type("DocumentAttributeSticker", (), {})
            Filename = type("DocumentAttributeFilename", (), {})
            audio = Audio(); audio.duration = 7.5; audio.voice = True; audio.title = None; audio.performer = None; audio.waveform = b"\x01\x02"
            video = Video(); video.duration = 8.0; video.w = 720; video.h = 1280; video.round_message = True; video.supports_streaming = True; video.nosound = False; video.preload_prefix_size = 100; video.video_start_ts = 0.5; video.video_codec = "h264"
            sticker = Sticker(); sticker.alt = "🙂"; sticker.stickerset = SimpleNamespace(to_dict=lambda: {"_": "InputStickerSetID", "id": 9}); sticker.mask = False; sticker.mask_coords = None
            filename = Filename(); filename.file_name = "evidence.webm"
            document = SimpleNamespace(id=88, mime_type="video/webm", size=1234, dc_id=4, attributes=[audio, video, sticker, filename])
            message = SimpleNamespace(media=SimpleNamespace(document=document), document=document, photo=None, voice=True, video=True, audio=None, sticker=True)
            detail = tm._message_media_detail(message)
            self.assertEqual(detail["document_id"], 88)
            self.assertTrue(detail["audio"]["voice"])
            self.assertEqual(detail["audio"]["waveform"]["sha256"], hashlib.sha256(b"\x01\x02").hexdigest())
            self.assertEqual(detail["video"]["width"], 720)
            self.assertTrue(detail["video"]["round_message"])
            self.assertEqual(detail["sticker"]["alt"], "🙂")
            self.assertEqual(detail["file_name"], "evidence.webm")

    def test_album_groups_preserve_observed_members_and_unknown_boundary(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            rows = tm._build_album_groups([
                {"id": 3, "date": "2026-08-14T01:00:03+00:00", "grouped_id": 99, "media": "photo", "media_file": "a.jpg"},
                {"id": 2, "date": "2026-08-14T01:00:02+00:00", "grouped_id": 99, "media": "video"},
                {"id": 1, "date": "2026-08-14T01:00:01+00:00", "media": "photo"},
            ])
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["message_ids"], [2, 3])
            self.assertEqual(rows[0]["observed_count"], 2)
            self.assertEqual(rows[0]["downloaded_count"], 1)
            self.assertEqual(rows[0]["boundary_complete"], "unknown")

    def test_collection_state_distinguishes_permission_denied_from_empty_collected(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            state = tm._collection_state(requested=True, rpc="channels.GetAdminLog")
            self.assertEqual(state["status"], "pending")
            state.update(status="collected", items=[], count=0)
            self.assertEqual(state["status"], "collected")
            PermissionErrorType = type("ChatAdminRequiredError", (Exception,), {})
            denied = tm._collection_state(requested=True, rpc="channels.GetAdminLog")
            tm._collection_failure(denied, PermissionErrorType("admin required"), stage="admin_log")
            self.assertEqual(denied["status"], "permission_denied")

    def test_normalized_full_entity_redacts_operational_peer_references(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            User = type("User", (), {})
            UserFull = type("UserFull", (), {})
            Response = type("UserFullResponse", (), {})
            entity = User()
            entity.id = 42
            entity.username = "evidence_user"
            entity.phone = "8613800000000"
            entity.first_name = "Evidence"
            entity.last_name = "User"
            entity.access_hash = 987654321
            entity.photo = SimpleNamespace(
                to_dict=lambda: {"_": "UserProfilePhoto", "photo_id": 55, "dc_id": 2},
            )
            full = UserFull()
            full.about = "账号简介"
            full.common_chats_count = 3
            full.birthday = SimpleNamespace(to_dict=lambda: {"_": "Birthday", "day": 14, "month": 8})
            full.to_dict = lambda: {
                "_": "UserFull",
                "id": 42,
                "about": "账号简介",
                "access_hash": 987654321,
                "photo": {"file_reference": b"secret-reference", "dc_id": 2},
            }
            response = Response()
            response.full_user = full
            response.full_chat = None
            response.users = [entity]
            response.chats = []

            detail = tm._full_entity_to_evidence(
                response,
                entity,
                rpc="users.GetFullUser",
                raw_ref={"record": 8, "payload_sha256": "a" * 64},
            )
            self.assertEqual(detail["status"], "collected")
            self.assertEqual(detail["summary"]["about"], "账号简介")
            self.assertEqual(detail["summary"]["common_chats_count"], 3)
            self.assertEqual(detail["related_user_ids"], [42])
            self.assertTrue(detail["full"]["access_hash"]["redacted_from_normalized"])
            self.assertTrue(detail["full"]["photo"]["file_reference"]["redacted_from_normalized"])
            self.assertEqual(detail["raw_ref"]["payload_sha256"], "a" * 64)

    def test_profile_photo_projection_keeps_metadata_and_redacts_file_reference(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            Photo = type("Photo", (), {})
            photo = Photo()
            photo.id = 99
            photo.date = __import__("datetime").datetime(2026, 8, 14, tzinfo=__import__("datetime").timezone.utc)
            photo.dc_id = 4
            photo.has_video = True
            photo.to_dict = lambda: {"_": "Photo", "id": 99, "file_reference": b"operational"}
            row = tm._profile_photo_to_evidence(
                photo,
                entity_type="user",
                entity_id=42,
                position=0,
                raw_ref={"record": 9, "payload_sha256": "b" * 64},
            )
            self.assertEqual(row["photo_id"], 99)
            self.assertEqual(row["dc_id"], 4)
            self.assertTrue(row["has_video"])
            self.assertTrue(row["metadata"]["file_reference"]["redacted_from_normalized"])
            self.assertEqual(row["raw_ref"]["payload_sha256"], "b" * 64)

    def test_merge_compacts_entity_detail_lists_but_dialog_endpoint_keeps_full(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            account = {
                "name": "suspect",
                "account_id": "acct123",
                "case_id": "caseA",
                "source": "authkey",
                "verified": True,
                "created_at": "2026-08-14T00:00:00+0000",
                "updated_at": "2026-08-14T00:00:00+0000",
                "acquisitions": [],
            }
            self._write_json(tm._REGISTRY_PATH, {"suspect": account})
            root = tm._account_paths(account)["root"]
            photo = {
                "entity_type": "channel",
                "entity_id": 100,
                "photo_id": 500,
                "media_file": "cases/caseA/accounts/acct123/acquisitions/acq2/media/profile_photos/channel_100_500.jpg",
                "media_sha256": "c" * 64,
            }
            detail = {
                "status": "collected",
                "rpc": "channels.GetFullChannel",
                "entity_type": "channel",
                "entity": {"id": 100, "title": "Evidence Channel"},
                "summary": {"about": "频道简介", "participants_count": 88},
                "full": {"_": "ChannelFull", "about": "频道简介"},
                "profile_photos": [photo],
                "errors": [],
            }
            self._write_json(os.path.join(root, "acquisitions", "acq2", "result.json"), {
                "acquisition_id": "acq2",
                "status": "done",
                "created_at": "2026-08-14T01:00:00+0000",
                "finished_at": "2026-08-14T01:01:00+0000",
                "stats": {"dialogs": 1, "messages": 0, "media": 0},
                "me": {"id": 42, "name": "Me"},
                "me_full": {**detail, "entity_type": "user", "entity": {"id": 42, "name": "Me"}, "profile_photos": []},
                "dialogs": [{
                    "id": -100100,
                    "name": "Evidence Channel",
                    "is_group": False,
                    "is_channel": True,
                    "entity_detail": detail,
                    "participants_count": 88,
                    "profile_photo": photo,
                    "messages": [],
                }],
            })

            summary = tm.acquisition_data("suspect", include_messages=False)
            self.assertNotIn("full", summary["dialogs"][0]["entity_detail"])
            self.assertEqual(summary["dialogs"][0]["entity_detail"]["profile_photos"][0]["media_sha256"], "c" * 64)
            self.assertIn("full", summary["me_full"])
            self.assertEqual(summary["stats"]["profile_photo_files"], 1)

            dialog = tm.acquisition_dialog_data("suspect", -100100)["dialog"]
            self.assertEqual(dialog["entity_detail"]["full"]["_"], "ChannelFull")
            self.assertEqual(dialog["participants_count"], 88)

    def test_merge_compacts_extended_dialog_items_but_detail_endpoint_keeps_them(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            account = {
                "name": "suspect", "account_id": "acct123", "case_id": "caseA",
                "source": "authkey", "verified": True,
                "created_at": "2026-08-14T00:00:00+0000", "updated_at": "2026-08-14T00:00:00+0000",
                "acquisitions": [],
            }
            self._write_json(tm._REGISTRY_PATH, {"suspect": account})
            root = tm._account_paths(account)["root"]
            self._write_json(os.path.join(root, "acquisitions", "extended1", "result.json"), {
                "acquisition_id": "extended1", "status": "done", "created_at": "2026-08-14T01:00:00+0000",
                "stats": {"dialogs": 1, "messages": 1, "media": 1},
                "drafts": {"status": "collected", "count": 1, "items": [{"peer_id": -1001, "draft": {"message": "未发送"}}]},
                "dialog_folders": {"status": "collected", "count": 1, "items": [{"kind": "pinned_folder", "folder_id": 1}]},
                "dialogs": [{
                    "id": -1001, "name": "forum", "is_group": True, "is_channel": True,
                    "messages": [{"id": 10, "date": "2026-08-14T01:00:00+00:00", "grouped_id": 77, "media": "photo"}],
                    "album_groups": [{"grouped_id": "77", "observed_count": 1, "message_ids": [10]}],
                    "forum_topics": {"status": "collected", "count": 1, "reply_count": 1, "items": [{"topic_id": 10, "title": "证据", "replies": [{"id": 11}]}]},
                    "admin_log": {"status": "permission_denied", "count": 0, "items": [], "errors": [{"error": "admin required"}]},
                }],
            })
            summary = tm.acquisition_data("suspect", include_messages=False)
            self.assertTrue(summary["dialogs"][0]["forum_topics"]["compacted"])
            self.assertEqual(summary["dialogs"][0]["forum_topics"]["items"], [])
            self.assertEqual(summary["dialogs"][0]["album_group_count"], 1)
            self.assertEqual(summary["stats"]["forum_topics"], 1)
            self.assertEqual(summary["stats"]["album_groups"], 1)
            self.assertEqual(summary["drafts"]["items"][0]["draft"]["message"], "未发送")
            detail = tm.acquisition_dialog_data("suspect", -1001)["dialog"]
            self.assertEqual(detail["forum_topics"]["items"][0]["title"], "证据")
            self.assertEqual(detail["album_groups"][0]["message_ids"], [10])
            self.assertEqual(detail["admin_log"]["status"], "permission_denied")

    def test_job_json_does_not_persist_cancel_event(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            job = tm._new_job("suspect", {"include_messages": True})
            tm._job_cancel_event(job["job_id"])

            updated = tm._update_job(job["job_id"], status="running", phase="connecting")
            self.assertNotIn("_cancel_event", updated)

            path = os.path.join(tm._JOB_DIR, f"{job['job_id']}.json")
            with open(path, "r", encoding="utf-8") as fh:
                on_disk = json.load(fh)
            self.assertEqual(on_disk["status"], "running")
            self.assertNotIn("_cancel_event", on_disk)

            cancelled = tm.cancel_acquisition(job["job_id"])
            self.assertTrue(cancelled["cancel_requested"])
            self.assertNotIn("_cancel_event", cancelled)

    def test_disk_only_active_job_is_marked_stale(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            path = os.path.join(tm._JOB_DIR, "orphan.json")
            self._write_json(path, {
                "job_id": "orphan",
                "name": "suspect",
                "status": "queued",
                "phase": "queued",
                "progress": {"done": 0, "total": 0, "percent": 0.0, "label": "等待启动"},
            })
            row = tm.get_job("orphan")
            self.assertEqual(row["status"], "error")
            self.assertEqual(row["phase"], "stale")
            self.assertIn("重新发起采集", row["error"])

    def test_live_job_list_is_not_marked_stale(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            job = tm._new_job("suspect", {"include_messages": True})
            tm._job_cancel_event(job["job_id"])
            tm._update_job(job["job_id"], status="running", phase="messages")
            rows = tm.list_jobs()
            self.assertEqual(rows[0]["job_id"], job["job_id"])
            self.assertEqual(rows[0]["status"], "running")
            self.assertEqual(rows[0]["phase"], "messages")
            self.assertNotIn("_cancel_event", rows[0])

    def test_start_acquisition_returns_existing_active_job_for_same_account(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            account = {
                "name": "suspect",
                "account_id": "acct123",
                "case_id": "caseA",
                "source": "authkey",
                "verified": True,
                "created_at": "2026-08-13T00:00:00+0000",
                "updated_at": "2026-08-13T00:00:00+0000",
                "acquisitions": [],
            }
            self._write_json(tm._REGISTRY_PATH, {"suspect": account})
            job = tm._new_job("suspect", {"include_messages": True})
            tm._update_job(job["job_id"], status="running", phase="messages")

            row = tm.start_acquisition("suspect", {"include_messages": True})
            self.assertEqual(row["job_id"], job["job_id"])
            self.assertEqual(row["duplicate_of"], job["job_id"])
            self.assertIn("已有采集任务", row["message"])
            self.assertEqual(len(tm.list_jobs("suspect")), 1)

    def test_selection_accepts_negative_tg_dialog_ids_and_cursor_options(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            sel = tm._selection_defaults({
                "dialog_ids": "-1001234567890,123456789",
                "resume_from_cursor": True,
                "update_cursors": False,
                "max_flood_wait_seconds": 60,
                "media_types": [],
            })
            self.assertEqual(sel["dialog_ids"], [-1001234567890, 123456789])
            self.assertTrue(sel["resume_from_cursor"])
            self.assertFalse(sel["update_cursors"])
            self.assertEqual(sel["max_flood_wait_seconds"], 60)
            with self.assertRaises(ValueError):
                tm._selection_defaults({"dialog_ids": "0"})

    def test_dialog_cursor_helpers_keep_highest_message_id(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            entry = tm._account_entry_or_create("suspect", case_id="caseA")
            cursors = tm._read_account_cursors(entry)
            tm._update_dialog_cursor(cursors, -1001, 10, "acq1")
            tm._update_dialog_cursor(cursors, -1001, 8, "acq0")
            self.assertEqual(tm._cursor_min_id(cursors, -1001, 0), 10)
            tm._write_account_cursors(entry, cursors)
            reloaded = tm._read_account_cursors(entry)
            self.assertEqual(tm._cursor_min_id(reloaded, -1001, 4), 10)

    def test_dialog_type_classifier_covers_tg_taxonomy(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)

            bot = SimpleNamespace(id=10, bot=True)
            self.assertIn("bot", tm._dialog_type_info(SimpleNamespace(id=10, entity=bot, is_user=True), me_id=1)["tags"])

            forum = SimpleNamespace(id=20, megagroup=True, forum=True)
            info = tm._dialog_type_info(SimpleNamespace(id=20, entity=forum, is_group=True, is_channel=True), me_id=1)
            self.assertEqual(info["type"], "group_forum")

            public_channel = SimpleNamespace(id=30, broadcast=True, username="pub")
            info = tm._dialog_type_info(SimpleNamespace(id=30, entity=public_channel, is_group=False, is_channel=True), me_id=1)
            self.assertEqual(info["type"], "channel_public")

            saved = SimpleNamespace(id=99, self=True)
            info = tm._dialog_type_info(SimpleNamespace(id=99, entity=saved, is_user=True), me_id=99)
            self.assertEqual(info["type"], "saved_messages")

            flagged = SimpleNamespace(id=40, deleted=True)
            info = tm._dialog_type_info(SimpleNamespace(id=40, entity=flagged, is_user=True), me_id=1)
            self.assertIn("private_flagged", info["tags"])

    def test_account_login_environment_is_isolated_per_account(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            a1 = tm._account_entry_or_create("suspect_a", case_id="caseA")
            a2 = tm._account_entry_or_create("suspect_b", case_id="caseA")

            e1 = tm._account_login_environment(a1)
            e2 = tm._account_login_environment(a2)

            self.assertNotEqual(e1["environment_id"], e2["environment_id"])
            self.assertNotEqual(e1["device_model"], e2["device_model"])
            self.assertIn("api_hash_sha256", e1)
            self.assertNotIn("api_hash", e1)

    def test_sensitive_findings_validate_and_preserve_message_provenance(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            account = {
                "name": "suspect",
                "account_id": "acct-sensitive",
                "case_id": "case-sensitive",
                "source": "authkey",
                "verified": True,
                "created_at": "2026-08-20T00:00:00+0000",
                "updated_at": "2026-08-20T00:00:00+0000",
                "acquisitions": [],
            }
            self._write_json(tm._REGISTRY_PATH, {"suspect": account})
            acq_root = os.path.join(tm._account_paths(account)["root"], "acquisitions", "acq-sensitive")
            self._write_json(os.path.join(acq_root, "result.json"), {
                "acquisition_id": "acq-sensitive",
                "status": "done",
                "created_at": "2026-08-20T01:00:00+0000",
                "finished_at": "2026-08-20T01:05:00+0000",
                "selection": {"include_messages": True},
                "me": {"id": 7, "name": "Examiner"},
                "contacts": [],
                "dialogs": [{
                    "id": 10,
                    "name": "Evidence chat",
                    "dialog_type": "private_non_contact",
                    "messages": [
                        {
                            "id": 1,
                            "date": "2026-08-20T01:01:00+0000",
                            "out": False,
                            "sender_id": 8,
                            "text": "身份证 11010519491231002X 手机 13800138000 银行卡 4532015112830366",
                        },
                        {
                            "id": 2,
                            "date": "2026-08-20T01:02:00+0000",
                            "out": True,
                            "sender_id": 7,
                            "text": "重复手机号 13800138000 / 13800138000；无效身份证 110105194912310021",
                            "media_ocr_text": "截图识别银行卡 4532015112830366；无效卡 1234567890123456",
                        },
                    ],
                }],
            })

            result = tm.sensitive_findings_for_account("suspect", limit=100)
            self.assertEqual(result["summary"]["messages_scanned"], 2)
            self.assertEqual(result["summary"]["ocr_messages_scanned"], 1)
            self.assertEqual(result["summary"]["matched_messages"], 2)
            self.assertEqual(result["summary"]["findings"], 5)
            self.assertEqual(result["summary"]["unique_values"], 3)
            self.assertEqual(result["summary"]["by_type"], {
                "id_card": 1,
                "mobile": 2,
                "bank_card": 2,
            })
            self.assertEqual(result["summary"]["by_source_field"]["media_ocr_text"], 1)
            self.assertTrue(all(len(row["finding_id"]) == 64 for row in result["findings"]))
            self.assertTrue(all(row["source_acquisition_ids"] == ["acq-sensitive"] for row in result["findings"]))
            repeated = next(row for row in result["findings"] if row["type"] == "mobile" and row["message_id"] == 2)
            self.assertEqual(repeated["occurrences_in_field"], 2)

            ids = tm.sensitive_findings_for_account("suspect", kind="id_card", limit=100)
            self.assertEqual(ids["total"], 1)
            self.assertEqual(ids["findings"][0]["value"], "11010519491231002X")
            self.assertNotIn("110105194912310021", json.dumps(ids, ensure_ascii=False))

            missing_scope = tm.sensitive_findings_for_account(
                "suspect", acquisition_id="not-this-acquisition", limit=100,
            )
            self.assertEqual(missing_scope["summary"]["messages_scanned"], 0)
            self.assertEqual(missing_scope["total"], 0)

            exported = json.loads(tm.sensitive_findings_json("suspect").decode("utf-8"))
            self.assertEqual(exported["total"], 5)
            self.assertEqual(len(exported["findings"]), 5)
            self.assertIn("exported_at", exported)

    def test_phone_login_guard_rate_limits_same_environment(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            old_disable = os.environ.get("TG_PHONE_LOGIN_DISABLE_RATE_LIMIT")
            old_interval = os.environ.get("TG_PHONE_LOGIN_MIN_INTERVAL_SECONDS")
            try:
                os.environ.pop("TG_PHONE_LOGIN_DISABLE_RATE_LIMIT", None)
                os.environ["TG_PHONE_LOGIN_MIN_INTERVAL_SECONDS"] = "120"
                a1 = tm._account_entry_or_create("suspect_a", case_id="caseA")
                a2 = tm._account_entry_or_create("suspect_b", case_id="caseA")
                self.assertIsNone(tm._phone_login_guard(a1, "+8613800000001"))
                tm._record_phone_login_event("suspect_a", "+8613800000001", "attempt")
                blocked = tm._phone_login_guard(a2, "+8613800000002")
                self.assertIsNotNone(blocked)
                self.assertEqual(blocked["code"], "environment_rate_limit")
                self.assertGreater(blocked["retry_after"], 0)
            finally:
                if old_disable is None:
                    os.environ.pop("TG_PHONE_LOGIN_DISABLE_RATE_LIMIT", None)
                else:
                    os.environ["TG_PHONE_LOGIN_DISABLE_RATE_LIMIT"] = old_disable
                if old_interval is None:
                    os.environ.pop("TG_PHONE_LOGIN_MIN_INTERVAL_SECONDS", None)
                else:
                    os.environ["TG_PHONE_LOGIN_MIN_INTERVAL_SECONDS"] = old_interval

    def test_phone_login_guard_blocks_recent_account_failure(self):
        with tempfile.TemporaryDirectory() as td:
            tm = self._load_module(td)
            old_disable = os.environ.get("TG_PHONE_LOGIN_DISABLE_RATE_LIMIT")
            old_cooldown = os.environ.get("TG_PHONE_LOGIN_ACCOUNT_COOLDOWN_SECONDS")
            try:
                os.environ.pop("TG_PHONE_LOGIN_DISABLE_RATE_LIMIT", None)
                os.environ["TG_PHONE_LOGIN_ACCOUNT_COOLDOWN_SECONDS"] = "600"
                acc = tm._account_entry_or_create("suspect", case_id="caseA")
                acc["last_error"] = {"code": "send_code_unavailable", "at": tm._now(), "message": "limited"}
                blocked = tm._phone_login_guard(acc, "+8613800000001")
                self.assertIsNotNone(blocked)
                self.assertEqual(blocked["code"], "account_cooldown")
                self.assertGreater(blocked["retry_after"], 0)
            finally:
                if old_disable is None:
                    os.environ.pop("TG_PHONE_LOGIN_DISABLE_RATE_LIMIT", None)
                else:
                    os.environ["TG_PHONE_LOGIN_DISABLE_RATE_LIMIT"] = old_disable
                if old_cooldown is None:
                    os.environ.pop("TG_PHONE_LOGIN_ACCOUNT_COOLDOWN_SECONDS", None)
                else:
                    os.environ["TG_PHONE_LOGIN_ACCOUNT_COOLDOWN_SECONDS"] = old_cooldown


if __name__ == "__main__":
    unittest.main()
