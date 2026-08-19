import os
import re
import shutil
import subprocess
import json
import threading
import time
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.constants import CREATE_NO_WINDOW, SYSTEM_ENCODING, COMMAND_TIMEOUT_SECONDS
from app.i18n import tr
from core.utils import (
    compact_output, unique_path, format_bytes, safe_file_size,
    collect_output_inventory, compare_output_inventory, folder_size,
    create_task_temp_dir, cleanup_task_temp_dir, paths_overlap
)
from core import embedded_payload, split_archives
from core.task_result import classify_unpack_result_message, with_environment_hint
from core.onion_container import (
    OnionContainerError,
    OnionCryptoUnavailable,
    OnionDecryptError,
    OnionImageKeyRequired,
    OnionPasswordRequired,
    open_onion_package,
    read_footer,
)

try:
    from core.koi_loader.zipmod_reader import read_zipmod_manifest
except Exception:
    read_zipmod_manifest = None

class UnpackWorker(QThread):
    log_msg = Signal(str)
    progress_msg = Signal(int, str)
    finished_job = Signal()

    def __init__(
        self,
        winrar_path,
        file_queue,
        output_dir,
        passwords,
        delete_source,
        keep_temp,
        sz_path="",
        tool_environment_warnings=None,
        image_key_path="",
        output_to_source=False,
        relative_output_paths=None,
    ):
        super().__init__()
        self.winrar_path = winrar_path
        self.sz_path = sz_path or ""
        self.file_queue = file_queue
        self.output_dir = output_dir
        self.passwords = passwords or []
        self.delete_source = delete_source
        self.keep_temp = keep_temp
        self.tool_environment_warnings = list(tool_environment_warnings or [])
        self.image_key_path = str(image_key_path or "")
        self.output_to_source = bool(output_to_source)
        self.relative_output_paths = {
            os.path.normcase(os.path.normpath(str(path))): str(relative_parent or ".")
            for path, relative_parent in dict(relative_output_paths or {}).items()
            if str(path or "").strip()
        }
        self.embedded_split_group_sources = {}
        self.koi_card_detection_cache = {}
        self.cancel_event = threading.Event()
        self.active_process = None
        self.active_child_worker = None
        self.last_progress_value = 0
        self.password_failure_files = set()
        self.interactive_cancel_files = set()
        self.failure_reason_notes = []
        self.failure_reason_codes = set()
        self.result_status = "failed"
        self.result_message = tr("task.result.unpack_not_finished")
        self.result_reason = ""

    def log(self, message):
        self.log_msg.emit(message)

    def request_cancel(self):
        """请求取消当前任务，并尽快终止正在等待的外部解包工具。"""
        if self.cancel_event.is_set():
            return
        self.cancel_event.set()
        self.failure_reason_codes.add("cancelled")
        self.log(tr("worker.request_cancel.text_0f6d2b7e91"))
        child = self.active_child_worker
        if child is not None and child is not self:
            child.request_cancel()
        process = self.active_process
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass

    def is_cancel_requested(self):
        return self.cancel_event.is_set()

    def report_progress(self, value, message):
        try:
            value = max(0, min(100, int(value)))
        except Exception:
            value = 0
        self.last_progress_value = value
        self.progress_msg.emit(value, str(message or ""))

    def mark_failure_reason(self, detail, code=""):
        """记录可明确归因的问题，最终写入任务结果。"""
        detail = str(detail or "").strip()
        if detail and detail not in self.failure_reason_notes:
            self.failure_reason_notes.append(detail)
        code = str(code or "").strip().lower()
        if code:
            self.failure_reason_codes.add(code)

    def mark_password_failure(self, file_name, detail=""):
        """记录密码相关失败，用于任务汇总给出明确结论。"""
        name = str(file_name or tr("worker.mark_password_failure.text_9aba7b5e82"))
        self.password_failure_files.add(name)
        self.failure_reason_codes.add("password")
        if detail:
            note = f"{name}：{detail}"
            if note not in self.failure_reason_notes:
                self.failure_reason_notes.append(note)

    def mark_interactive_password_cancel(self, file_name, detail=""):
        """记录 WinRAR 交互式密码输入未完成/用户取消。

        这个场景不同于“密码本全部错误”：用户没有提供密码本，WinRAR 弹出密码窗口，
        但最终没有生成有效输出。常见原因是用户关闭密码窗口、点击取消、未完成输入，
        也可能是 WinRAR 交互流程被中断。最终汇总应明确提示“已取消或未完成”。
        """
        name = str(file_name or tr("worker.mark_password_failure.text_9aba7b5e82"))
        self.interactive_cancel_files.add(name)
        self.failure_reason_codes.add("cancelled")
        if detail:
            note = f"{name}：{detail}"
            if note not in self.failure_reason_notes:
                self.failure_reason_notes.append(note)

    def mark_image_key_failure(self, file_name, detail=""):
        self.failure_reason_codes.add("onion")
        name = str(file_name or tr("worker.mark_password_failure.text_9aba7b5e82"))
        note = f"{name}：{detail or tr("worker.mark_image_key_failure.text_0a038f6012")}"
        if note not in self.failure_reason_notes:
            self.failure_reason_notes.append(note)

    @staticmethod
    def onion_key_mode_label(mode):
        labels = {
            "password": tr("key_mode.password"),
            "builtin": tr("key_mode.builtin"),
            "image": tr("key_mode.image"),
            "image+password": tr("key_mode.image_password"),
        }
        return labels.get(str(mode or ""), str(mode or tr("key_mode.unknown")))

    def clear_transient_extraction_failure(self, file_name):
        """撤销同一文件后续已成功修复提取时留下的前置失败记录。"""
        name = str(file_name or "").strip()
        if not name:
            return
        self.password_failure_files.discard(name)
        self.interactive_cancel_files.discard(name)
        if not self.password_failure_files:
            self.failure_reason_codes.discard("password")
        if not self.interactive_cancel_files:
            self.failure_reason_codes.discard("cancelled")
        self.failure_reason_notes = [
            note for note in self.failure_reason_notes
            if not str(note).startswith(f"{name}：")
        ]

    def snapshot_failure_state(self):
        return (
            set(self.password_failure_files),
            set(self.interactive_cancel_files),
            list(self.failure_reason_notes),
            set(self.failure_reason_codes),
        )

    def restore_failure_state(self, state):
        try:
            password_files, cancel_files, notes, *rest = state
        except Exception:
            return
        self.password_failure_files = set(password_files)
        self.interactive_cancel_files = set(cancel_files)
        self.failure_reason_notes = list(notes)
        self.failure_reason_codes = set(rest[0]) if rest else set()

    def summarize_failure_reasons(self):
        reasons = []
        if self.password_failure_files:
            shown = sorted(self.password_failure_files)[:5]
            suffix = tr("worker.summarize_failure_reasons.text_93ac7be2bc") if len(self.password_failure_files) > 5 else ""
            reasons.append(tr("worker.summarize_failure_reasons.text_4a84e3daff") + "、".join(shown) + suffix)
        if self.interactive_cancel_files:
            shown = sorted(self.interactive_cancel_files)[:5]
            suffix = tr("worker.summarize_failure_reasons.text_93ac7be2bc") if len(self.interactive_cancel_files) > 5 else ""
            reasons.append(tr("worker.summarize_failure_reasons.text_4558e137ab") + "、".join(shown) + suffix)
        for note in self.failure_reason_notes[:5]:
            if note and not any(note in reason for reason in reasons):
                reasons.append(note)
        return reasons

    def with_environment_hint(self, detail):
        return with_environment_hint(detail, self.tool_environment_warnings)

    def classify_result_message(self, status, reason_text=""):
        priority = (
            "cancelled", "password", "onion", "volumes", "source_missing",
            "timeout", "exception", "no_output",
        )
        reason_code = next(
            (code for code in priority if code in self.failure_reason_codes), ""
        )
        return classify_unpack_result_message(status, reason_code)

    def source_output_groups(self):
        """按源文件父目录分组，保持队列中的首次出现顺序。"""
        groups = {}
        for raw_path in self.file_queue:
            path = Path(raw_path)
            parent = path.parent.resolve(strict=False)
            key = os.path.normcase(str(parent))
            if key not in groups:
                groups[key] = {"output_dir": parent, "files": []}
            groups[key]["files"].append(str(path))
        return list(groups.values())

    def relative_output_groups(self):
        """按文件夹拖入时记录的相对父目录组织输出批次。"""
        base_output = Path(self.output_dir)
        groups = {}
        for raw_path in self.file_queue:
            path = Path(raw_path)
            path_key = os.path.normcase(os.path.normpath(str(path)))
            relative_text = self.relative_output_paths.get(path_key, ".")
            relative_parent = Path(relative_text)
            if relative_parent.is_absolute() or ".." in relative_parent.parts:
                relative_parent = Path(".")
            output_dir = (base_output / relative_parent).resolve(strict=False)
            key = os.path.normcase(str(output_dir))
            if key not in groups:
                groups[key] = {"output_dir": output_dir, "files": []}
            groups[key]["files"].append(str(path))
        return list(groups.values())

    def create_source_batch_worker(self, files, output_dir):
        return UnpackWorker(
            self.winrar_path,
            files,
            str(output_dir),
            self.passwords,
            self.delete_source,
            self.keep_temp,
            self.sz_path,
            self.tool_environment_warnings,
            self.image_key_path,
            False,
        )

    def run_grouped_output_batches(self, groups, text_keys):
        if not groups:
            self.result_status = "failed"
            self.result_reason = tr(text_keys["empty"])
            self.result_message = self.classify_result_message("failed", self.result_reason)
            self.report_progress(100, self.result_message)
            self.finished_job.emit()
            return

        self.log(tr(text_keys["start"]))
        self.log(tr(text_keys["count"], value1=len(groups)))
        statuses = []
        reasons = []
        for index, group in enumerate(groups, 1):
            if self.is_cancel_requested():
                break
            output_dir = group["output_dir"]
            files = group["files"]
            self.log(tr(text_keys["batch"], value1=index, value2=len(groups), value3=output_dir, value4=len(files)))
            child = self.create_source_batch_worker(files, output_dir)
            self.active_child_worker = child
            child.log_msg.connect(lambda message: self.log(message))
            child.progress_msg.connect(
                lambda value, message, batch_index=index: self.report_progress(
                    int(((batch_index - 1) + (value / 100.0)) / len(groups) * 100),
                    tr(text_keys["progress"], value1=batch_index, value2=len(groups), value3=message),
                )
            )
            child.run()
            self.active_child_worker = None
            statuses.append(child.result_status)
            if child.result_reason and child.result_reason not in reasons:
                reasons.append(child.result_reason)
            self.password_failure_files.update(child.password_failure_files)
            self.interactive_cancel_files.update(child.interactive_cancel_files)
            for note in child.failure_reason_notes:
                if note not in self.failure_reason_notes:
                    self.failure_reason_notes.append(note)

            if self.is_cancel_requested():
                break

        success_count = sum(status == "success" for status in statuses)
        partial_count = sum(status == "partial" for status in statuses)
        failed_count = sum(status == "failed" for status in statuses)
        reason_text = "；".join(reasons[:5])
        if self.is_cancel_requested():
            self.result_status = "failed"
            self.result_reason = tr("worker.run.text_cancelled")
            self.result_message = self.classify_result_message("failed", "cancelled")
        elif failed_count == 0 and partial_count == 0:
            self.result_status = "success"
            self.result_reason = tr(text_keys["success"], value1=success_count)
            self.result_message = self.classify_result_message("success")
        elif success_count > 0 or partial_count > 0:
            self.result_status = "partial"
            self.result_reason = reason_text or tr(
                text_keys["partial"],
                value1=success_count,
                value2=partial_count,
                value3=failed_count,
            )
            self.result_message = self.classify_result_message("partial", self.result_reason)
        else:
            self.result_status = "failed"
            self.result_reason = reason_text or tr(text_keys["failed"])
            self.result_message = self.classify_result_message("failed", self.result_reason)

        self.log(tr(text_keys["summary"]))
        self.log(tr("worker.run_source_output_batches.text_9177de4a98", value1=success_count, value2=partial_count, value3=failed_count))
        self.log(tr("worker.run_source_output_batches.text_41c189641e", value1=self.result_message))
        self.report_progress(100, self.result_message)
        self.finished_job.emit()

    def run_source_output_batches(self):
        groups = self.source_output_groups()
        self.run_grouped_output_batches(groups, {
            "empty": "worker.run_source_output_batches.text_ae417d3592",
            "start": "worker.run_source_output_batches.text_6cade84219",
            "count": "worker.run_source_output_batches.text_e824792376",
            "batch": "worker.run_source_output_batches.text_e5ca7c6ca8",
            "progress": "worker.run_source_output_batches.text_b0ec9930df",
            "success": "worker.run_source_output_batches.text_fd0e8daf37",
            "partial": "worker.run_source_output_batches.text_9794eb6669",
            "failed": "worker.run_source_output_batches.text_2904e5ef55",
            "summary": "worker.run_source_output_batches.text_1deeeb7b0f",
        })

    def run_relative_output_batches(self):
        self.run_grouped_output_batches(self.relative_output_groups(), {
            "empty": "worker.run_relative_output_batches.empty",
            "start": "worker.run_relative_output_batches.start",
            "count": "worker.run_relative_output_batches.count",
            "batch": "worker.run_relative_output_batches.batch",
            "progress": "worker.run_relative_output_batches.progress",
            "success": "worker.run_relative_output_batches.success",
            "partial": "worker.run_relative_output_batches.partial",
            "failed": "worker.run_relative_output_batches.failed",
            "summary": "worker.run_relative_output_batches.summary",
        })

    def run_command_capture(self, cmd_list, timeout=COMMAND_TIMEOUT_SECONDS):
        """执行外部命令并返回返回码和合并输出。

        说明：解包时如果用户没有提供密码本，命令不会附加 -p-，WinRAR 在遇到加密压缩包时
        可以自行弹出密码输入窗口。这里仍然使用 WinRAR.exe 本身，CREATE_NO_WINDOW 只隐藏控制台，
        不会阻止 WinRAR 的图形密码窗口。
        """
        tool_name = Path(cmd_list[0]).name if cmd_list else tr("worker.run_command_capture.text_28ad0b958c")
        if self.is_cancel_requested():
            return -15, tr("worker.run_command_capture.text_cancelled", value1=tool_name)
        self.log(tr("worker.run_command_capture.text_waiting", value1=tool_name))
        self.report_progress(self.last_progress_value, tr("worker.run_command_capture.progress_waiting", value1=tool_name))
        process = None
        started_at = time.monotonic()
        try:
            process = subprocess.Popen(
                cmd_list,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding=SYSTEM_ENCODING,
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
            )
            self.active_process = process
            while True:
                if self.is_cancel_requested():
                    try:
                        process.terminate()
                    except Exception:
                        pass
                    try:
                        stdout, stderr = process.communicate(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        stdout, stderr = process.communicate()
                    self.log(tr("worker.run_command_capture.text_cancelled", value1=tool_name))
                    return -15, (stderr or "") + "\n" + (stdout or "")
                if time.monotonic() - started_at >= timeout:
                    try:
                        process.terminate()
                    except Exception:
                        pass
                    try:
                        stdout, stderr = process.communicate(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        stdout, stderr = process.communicate()
                    self.log(tr("worker.run_command_capture.text_9bdfd8d8a1", value1=tool_name))
                    self.mark_failure_reason(tr("worker.run_command_capture.text_11c90f88d9", value1=tool_name), "timeout")
                    return -9, tr("worker.run_command_capture.text_f9af3dc34d")
                try:
                    stdout, stderr = process.communicate(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    continue
            output = (stderr or "") + "\n" + (stdout or "")
            if self.is_cancel_requested():
                self.log(tr("worker.run_command_capture.text_cancelled", value1=tool_name))
                return -15, output
            if process.returncode not in (0, 1):
                compact = compact_output(stderr or stdout)
                if compact:
                    self.log(tr("worker.run_command_capture.text_82742959fc", value1=process.returncode, value2=compact))
            return process.returncode, output
        except Exception as e:
            self.log(tr("worker.run_command_capture.text_1733e8fa30", value1=e))
            self.mark_failure_reason(tr("worker.run_command_capture.text_e0fcea1e0e", value1=tool_name, value2=e), "exception")
            return -1, str(e)
        finally:
            if self.active_process is process:
                self.active_process = None

    def run_command(self, cmd_list, timeout=COMMAND_TIMEOUT_SECONDS):
        code, _output = self.run_command_capture(cmd_list, timeout=timeout)
        return code

    def command_output_has_password_error(self, output):
        text = str(output or "")
        # i18n: exclude-start - raw external WinRAR/7-Zip password error signatures
        password_error_keywords = (
            "Wrong password",
            "password is incorrect",
            "incorrect password",
            "CRC failed",
            "checksum error",
            "Data Error",
            "Cannot decrypt",
            "密码错误",
            "密码不正确",
            "不正确",
            "CRC",
            "校验失败",
            "解密失败",
        )
        # i18n: exclude-end
        return any(keyword.lower() in text.lower() for keyword in password_error_keywords)

    def extraction_delta_has_files(self, delta):
        """Password validation needs real file output; directory entries alone are not enough."""
        try:
            return int(delta.get("file_count", 0) or 0) > 0
        except Exception:
            return False

    def try_extract_with_passwords(self, file_path, out_dir):
        if self.is_cancel_requested():
            return False, None
        file_name = Path(file_path).name
        success_codes = (0, 1)
        password_related_codes = {3, 11}
        can_use_winrar = bool(self.winrar_path)
        base_cmd = [self.winrar_path, "x", "-y", "-kb"] if can_use_winrar else []

        if not self.passwords:
            # 关键行为：不提供密码本时，不添加 -p-，让 WinRAR 在需要密码时弹出输入窗口。
            if can_use_winrar:
                self.log(tr("worker.try_extract_split_archive.text_e1ab470ba4", value1=file_name))
                before_inventory = collect_output_inventory(Path(out_dir))
                cmd = base_cmd + [str(file_path), str(out_dir) + os.sep]
                code = self.run_command(cmd)
                if self.is_cancel_requested():
                    return False, None
                after_inventory = collect_output_inventory(Path(out_dir))
                delta = compare_output_inventory(before_inventory, after_inventory)

                if code in success_codes:
                    if delta.get("has_output"):
                        self.log(tr("worker.try_extract_with_passwords.text_263fd4e426", value1=file_name))
                        return True, None

                    self.log(tr("worker.try_extract_with_passwords.text_298150e632", value1=file_name))
                    self.log(tr("worker.try_extract_with_passwords.text_8b15fdd051"))
                    if self.try_extract_with_7z_verified(file_path, out_dir):
                        return True, None
                    self.log(tr("worker.try_extract_with_passwords.text_c84f84059c"))
                    self.mark_interactive_password_cancel(
                        file_name,
                        tr("worker.try_extract_with_passwords.text_9c6f1906c7")
                    )
                    return False, None

                if code in password_related_codes:
                    self.log(tr("worker.try_extract_with_passwords.text_a707f530c6", value1=file_name, value2=code))
                    # 交互式密码窗口中，如果用户输入了错误密码，WinRAR 常见返回码为 3。
                    # 这类情况已经有明确密码错误信号，应归类为“密码错误”，不要归为“用户取消”。
                    if code == 3:
                        self.mark_password_failure(
                            file_name,
                            tr("worker.try_extract_with_passwords.text_620c824c85")
                        )
                    else:
                        self.mark_interactive_password_cancel(
                            file_name,
                            tr("worker.try_extract_with_passwords.text_b29b75d607", value1=code)
                        )
                else:
                    self.log(tr("worker.try_extract_with_passwords.text_054fe24297", value1=file_name, value2=code))
            else:
                self.log(tr("worker.try_extract_with_passwords.text_e8556bb1e2", value1=file_name))
            if self.try_extract_with_7z_verified(file_path, out_dir):
                return True, None
            if self.is_cancel_requested():
                return False, None
            if not can_use_winrar and self.sz_path:
                self.mark_failure_reason(tr("worker.try_extract_with_passwords.text_da3ca29b00", value1=file_name))
            return False, None

        for index, pwd in enumerate(self.passwords, 1):
            should_try_7z = bool(self.sz_path)
            if can_use_winrar:
                cmd = list(base_cmd)
                cmd.append(f"-p{pwd}")
                cmd.extend([str(file_path), str(out_dir) + os.sep])
                before_inventory = collect_output_inventory(Path(out_dir))
                code, output = self.run_command_capture(cmd)
                if self.is_cancel_requested():
                    return False, None
                after_inventory = collect_output_inventory(Path(out_dir))
                delta = compare_output_inventory(before_inventory, after_inventory)
                if code in success_codes and self.extraction_delta_has_files(delta) and not self.command_output_has_password_error(output):
                    self.log(tr("worker.try_extract_with_passwords.text_50dbe701a3", value1=index, value2=file_name))
                    return True, pwd
                if code in success_codes and self.command_output_has_password_error(output):
                    self.log(tr("worker.try_extract_with_passwords.text_de95a6968e", value1=index, value2=file_name, value3=code))
                    should_try_7z = False
                elif code in success_codes and not self.extraction_delta_has_files(delta):
                    self.log(tr("worker.try_extract_with_passwords.text_d0115b3930", value1=index, value2=file_name, value3=code))
                elif code in password_related_codes:
                    self.log(tr("worker.try_extract_with_passwords.text_11a02eee66", value1=index, value2=file_name, value3=code))
                    should_try_7z = False
                else:
                    self.log(tr("worker.try_extract_with_passwords.text_0dc99e7afb", value1=index, value2=file_name, value3=code))
            else:
                self.log(tr("worker.try_extract_with_passwords.text_e0bbc46fd3", value1=index, value2=file_name))
            if should_try_7z and self.try_extract_with_7z_verified(file_path, out_dir, password=pwd):
                self.log(tr("worker.try_extract_with_passwords.text_975d2d13db", value1=index, value2=file_name))
                return True, pwd
            if self.is_cancel_requested():
                return False, None
        self.log(tr("worker.try_extract_with_passwords.text_c7479b0266", value1=file_name))
        self.mark_password_failure(file_name, tr("worker.try_extract_with_passwords.text_42627625ce", value1=len(self.passwords)))
        return False, None

    def find_rebuilt_file(self, dir_path, original_name):
        rebuilt = dir_path / f"rebuilt.{original_name}"
        fixed = dir_path / f"fixed.{original_name}"
        if rebuilt.exists(): return rebuilt
        if fixed.exists(): return fixed
        return None

    def koi_card_type(self, file_path):
        """识别恋活 PNG 卡片，避免把卡片尾部数据误判成伪装压缩包。"""
        path = Path(file_path)
        if path.suffix.lower() != ".png":
            return ""
        key = os.path.normcase(str(path.resolve(strict=False)))
        if key in self.koi_card_detection_cache:
            return self.koi_card_detection_cache[key]
        card_type = ""
        try:
            # 只读取 PNG 结构和卡片标记，不计算哈希、不提取依赖，保持解包队列轻量。
            from core.koi_loader.card_detector import detect_card

            info = detect_card(
                path,
                use_optional_kkloader=False,
                compute_sha256=False,
                extract_dependencies=False,
            )
            if bool(getattr(info, "is_card", False)):
                card_type = str(getattr(info, "card_type", "") or "card").strip().lower()
        except Exception as exc:
            # 卡片识别失败时继续原有伪装包流程，不能阻断普通 PNG 解包。
            self.log(f"[卡片识别] {path.name} 检测失败，继续按普通文件处理：{exc}")
        self.koi_card_detection_cache[key] = card_type
        return card_type


    def split_volume_info(self, file_path):
        return split_archives.split_volume_info(file_path)

    def split_group_key(self, path, info):
        return split_archives.split_group_key(path, info)

    def discover_split_parts(self, first_path, info):
        return split_archives.discover_split_parts(first_path, info)

    def prepare_file_tasks(self):
        """把用户队列整理成真实任务列表。

        同一组分卷只保留首卷作为任务入口；附属分卷不再单独处理。
        """
        raw_paths = [Path(p) for p in self.file_queue]
        tasks = []
        skipped = 0
        seen_files = set()
        seen_groups = set()
        raw_count = len(raw_paths)

        for raw_path in raw_paths:
            file_path = Path(raw_path)
            if not file_path.is_file():
                skipped += 1
                self.log(tr("worker.prepare_file_tasks.text_98d86c7499", value1=file_path))
                self.mark_failure_reason(tr("worker.prepare_file_tasks.text_6341452f07", value1=file_path), "source_missing")
                continue
            if self.is_koi_zipmod_archive(file_path):
                skipped += 1
                self.log(tr("worker.prepare_file_tasks.text_12fd421d14", value1=file_path.name))
                continue
            card_type = self.koi_card_type(file_path)
            if card_type:
                skipped += 1
                self.log(tr("worker.prepare_file_tasks.text_0f6d2b7e91", value1=file_path.name, value2=card_type))
                continue

            info = self.split_volume_info(file_path)
            if not info:
                key = str(file_path.resolve(strict=False)).lower()
                if key in seen_files:
                    self.log(tr("worker.prepare_file_tasks.text_d1e17d74a4", value1=file_path.name))
                    continue
                seen_files.add(key)
                tasks.append({"kind": "normal", "path": file_path})
                continue

            group_key = self.split_group_key(file_path, info)
            if group_key in seen_groups:
                self.log(tr("worker.prepare_file_tasks.text_62f8ae819f", value1=file_path.name))
                continue
            seen_groups.add(group_key)

            first_path = file_path.parent / info["first_name"]
            if not first_path.exists():
                skipped += 1
                self.log(tr("worker.prepare_file_tasks.text_7da1247356", value1=file_path.name))
                self.log(tr("worker.prepare_file_tasks.text_bb8754448f", value1=info['first_name']))
                self.mark_failure_reason(tr("worker.prepare_file_tasks.text_347b1954e0", value1=info['first_name'], value2=file_path.name), "volumes")
                continue

            first_info = self.split_volume_info(first_path) or dict(info)
            first_info["entry_is_first"] = True
            parts, errors = self.discover_split_parts(first_path, first_info)
            if errors:
                skipped += 1
                self.log(tr("worker.prepare_file_tasks.text_85a1bcaa55", value1=first_info['label'], value2=first_info['base_name']))
                for error in errors:
                    self.log(tr("worker.prepare_file_tasks.text_0bc294ca63", value1=error))
                    self.mark_failure_reason(f"{first_info['base_name']}：{error}", "volumes")
                continue

            queued_non_first = file_path != first_path
            if queued_non_first:
                self.log(tr("worker.prepare_file_tasks.text_ac14f1a830", value1=file_path.name, value2=first_path.name))
            self.log(tr("worker.prepare_file_tasks.text_9c6647e4af", value1=first_info['label'], value2=first_info['base_name'], value3=first_path.name, value4=len(parts)))
            tasks.append({"kind": "volume", "path": first_path, "info": first_info, "parts": parts})

        if raw_count != len(tasks):
            self.log(tr("worker.prepare_file_tasks.text_816ee75911", value1=raw_count, value2=len(tasks), value3=skipped))
        return tasks, skipped

    def run_7z_extract(self, file_path, out_dir, password=None):
        if not self.sz_path:
            self.mark_failure_reason(tr("worker.run_7z_extract.text_830be61764"))
            return False
        cmd = [self.sz_path, "x", "-y", f"-o{str(out_dir)}"]
        if password:
            cmd.append(f"-p{password}")
        cmd.append(str(file_path))
        code = self.run_command(cmd)
        return code in (0, 1)

    def try_extract_with_7z_verified(self, file_path, out_dir, password=None):
        """用 7-Zip 提取并校验是否真的产生了文件输出。"""
        if not self.sz_path:
            return False
        file_name = Path(file_path).name
        cmd = [self.sz_path, "x", "-y", f"-o{str(out_dir)}"]
        if password:
            cmd.append(f"-p{password}")
        cmd.append(str(file_path))
        before_inventory = collect_output_inventory(Path(out_dir))
        code, output = self.run_command_capture(cmd)
        if self.is_cancel_requested():
            return False
        after_inventory = collect_output_inventory(Path(out_dir))
        delta = compare_output_inventory(before_inventory, after_inventory)
        if code in (0, 1) and self.extraction_delta_has_files(delta) and not self.command_output_has_password_error(output):
            self.log(tr("worker.try_extract_with_7z_verified.text_fb10ceefd5", value1=file_name))
            return True
        if code in (0, 1) and self.command_output_has_password_error(output):
            self.log(tr("worker.try_extract_with_7z_verified.text_4175033268", value1=file_name))
        elif code in (0, 1):
            self.log(tr("worker.try_extract_with_7z_verified.text_3b1e02a589", value1=file_name))
        else:
            self.log(tr("worker.try_extract_with_7z_verified.text_ddc7938365", value1=file_name, value2=code))
        return False

    def try_extract_split_archive(self, file_path, out_dir, info):
        """对真实分卷压缩包执行直接提取，不走伪装壳复制 ZIP / 修复流程。"""
        file_name = Path(file_path).name

        # 没有密码本时优先使用 WinRAR，以保留 GUI 密码弹窗行为。
        if not self.passwords:
            self.log(tr("worker.try_extract_split_archive.text_e1ab470ba4", value1=file_name))
            success, _ = self.try_extract_with_passwords(file_path, out_dir)
            if not success and file_name not in self.password_failure_files:
                self.mark_failure_reason(tr("worker.try_extract_split_archive.text_efe2ffc7d6", value1=file_name))
            return success, None

        # 有密码本时，7-Zip 对 .7z.001 更稳；没有 7-Zip 则回退 WinRAR。
        if self.sz_path and info.get("type") in {"7z", "zip_split"}:
            for index, pwd in enumerate(self.passwords, 1):
                if self.is_cancel_requested():
                    return False, None
                if self.run_7z_extract(file_path, out_dir, password=pwd):
                    self.log(tr("worker.try_extract_with_passwords.text_50dbe701a3", value1=index, value2=file_name))
                    return True, pwd
                self.log(tr("worker.try_extract_split_archive.text_8d7c960673", value1=index, value2=file_name))
            self.log(tr("worker.try_extract_with_passwords.text_c7479b0266", value1=file_name))
            self.mark_password_failure(file_name, tr("worker.try_extract_split_archive.text_c715918cb4", value1=len(self.passwords)))
            return False, None

        return self.try_extract_with_passwords(file_path, out_dir)

    def iter_signature_offsets(self, file_path, signature, max_hits=20, chunk_size=4 * 1024 * 1024):
        try:
            yield from embedded_payload.iter_signature_offsets(file_path, signature, max_hits=max_hits, chunk_size=chunk_size)
        except Exception as e:
            self.log(tr("worker.iter_signature_offsets.text_c6dbc3a77c", value1=Path(file_path).name, value2=e))

    def decode_zip_name(self, raw_name, flags=0):
        return embedded_payload.decode_zip_name(raw_name, flags)

    def parse_zip64_sizes(self, extra, needs_uncompressed, needs_compressed):
        return embedded_payload.parse_zip64_sizes(extra, needs_uncompressed, needs_compressed)

    def parse_zip_local_entry(self, file_path, offset, file_size):
        try:
            return embedded_payload.parse_zip_local_entry(file_path, offset, file_size)
        except Exception as e:
            self.log(tr("worker.parse_zip_local_entry.text_10e44ea29a", value1=offset, value2=e))
            return None

    def infer_stored_zip_entry_size(self, file_path, zip_start, data_start, file_size):
        return embedded_payload.infer_stored_zip_entry_size(file_path, zip_start, data_start, file_size)

    def find_zip_central_directory_offset(self, file_path, zip_start, file_size):
        try:
            return embedded_payload.find_zip_central_directory_offset(file_path, zip_start, file_size)
        except Exception as e:
            self.log(tr("worker.find_zip_central_directory_offset.text_8231598b71", value1=zip_start, value2=e))
            return None

    def embedded_payload_target_name(self, entry, payload_head):
        return embedded_payload.embedded_payload_target_name(entry, payload_head)

    def embedded_split_group_dir(self, source_path, out_dir):
        group_dir = embedded_payload.embedded_split_group_dir(source_path, out_dir)
        try:
            key = os.path.normcase(str(group_dir.resolve(strict=False)))
            self.embedded_split_group_sources[key] = Path(source_path).parent.resolve(strict=False)
        except Exception:
            pass
        return group_dir

    def is_supported_embedded_payload_name(self, name):
        return embedded_payload.is_supported_embedded_payload_name(name)

    def copy_file_range(self, source, target, offset, size, buffer_size=4 * 1024 * 1024, progress_start=None, progress_end=None, progress_label=""):
        source = Path(source)
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        remaining = int(size)
        total_size = max(1, int(size))
        copied = 0
        with source.open("rb") as src, target.open("wb") as dst:
            src.seek(int(offset))
            while remaining > 0:
                chunk = src.read(min(buffer_size, remaining))
                if not chunk:
                    break
                dst.write(chunk)
                remaining -= len(chunk)
                copied += len(chunk)
                if progress_start is not None and progress_end is not None:
                    fraction = copied / total_size
                    current = int(progress_start + (progress_end - progress_start) * fraction)
                    self.report_progress(current, progress_label or tr("worker.copy_file_range.text_536180bb20", value1=target.name))
        return remaining == 0 and target.exists() and target.stat().st_size == int(size)

    def extract_embedded_payload_candidate(self, candidate, out_dir):
        info = self.split_volume_info(candidate)
        if info:
            return self.try_extract_split_archive(candidate, out_dir, info)[0]
        return self.try_extract_with_passwords(candidate, out_dir)[0]

    def onion_footer(self, file_path):
        return read_footer(file_path)

    def record_onion_part(self, restored_path, footer, manifest):
        """Persist decrypted Onion part metadata for clear missing-volume checks."""
        restored_path = Path(restored_path)
        index_path = restored_path.parent / "__onion_package_index.json"
        try:
            if index_path.exists():
                data = json.loads(index_path.read_text(encoding="utf-8"))
            else:
                data = {
                    "package_id": footer.get("package_id", ""),
                    "part_count": int(footer.get("part_count", 1) or 1),
                    "parts": {},
                }
            part_index = str(int(footer.get("part_index", 1) or 1))
            data["part_count"] = max(int(data.get("part_count", 1) or 1), int(footer.get("part_count", 1) or 1))
            data.setdefault("parts", {})[part_index] = {
                "payload": restored_path.name,
                "size": int(manifest.get("payload_size", 0) or 0),
            }
            index_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            self.log(tr("worker.record_onion_part.text_286350b7b1", value1=restored_path.name, value2=e))

    def onion_payload_group_complete(self, payload_path):
        path = Path(payload_path)
        index_path = path.parent / "__onion_package_index.json"
        if not index_path.exists():
            return True, ""
        try:
            data = json.loads(index_path.read_text(encoding="utf-8"))
            part_count = int(data.get("part_count", 1) or 1)
            parts = data.get("parts") or {}
            if part_count <= 1 or len(parts) >= part_count:
                return True, ""
            missing = [str(i) for i in range(1, part_count + 1) if str(i) not in parts]
            package_id = str(data.get("package_id") or path.parent.name)
            return False, tr("worker.onion_payload_group_complete.text_949632b9a3", value1=package_id, value2='、'.join(missing[:8]))
        except Exception:
            return True, ""

    def try_extract_onion_package(self, file_path, out_dir):
        """Decrypt an OnionProtocol package into temp output.

        Returns:
            None  -> not an Onion package
            True  -> decrypted payload restored
            False -> Onion package was detected but could not be decrypted
        """
        footer = self.onion_footer(file_path)
        if not footer:
            return None

        file_name = Path(file_path).name
        package_id = str(footer.get("package_id") or "")[:24]
        part_index = footer.get("part_index", "?")
        part_count = footer.get("part_count", "?")
        key_mode = footer.get("kdf", "")
        self.log(
            tr("worker.try_extract_onion_package.text_824d5b8b9a", value1=file_name, value2=package_id, value3=part_index, value4=part_count, value5=self.onion_key_mode_label(key_mode))
        )

        if key_mode == "password":
            if not self.passwords:
                self.log(tr("worker.try_extract_onion_package.text_fa3a0efc6f"))
                self.mark_password_failure(file_name, tr("worker.try_extract_onion_package.text_7cc782ce89"))
                return False
            for index, pwd in enumerate(self.passwords, 1):
                try:
                    restored, manifest = open_onion_package(file_path, out_dir, password=pwd)
                    self.record_onion_part(restored, footer, manifest)
                    self.log(tr("worker.try_extract_onion_package.text_b58d2b1173", value1=index, value2=restored.name))
                    if manifest.get("payload_size") is not None:
                        self.log(tr("worker.try_extract_onion_package.text_ba9661ab86", value1=format_bytes(manifest.get('payload_size'))))
                    return True
                except OnionPasswordRequired:
                    self.mark_password_failure(file_name, tr("worker.try_extract_onion_package.text_7cc782ce89"))
                    return False
                except OnionDecryptError:
                    self.log(tr("worker.try_extract_onion_package.text_7d7d469e9e", value1=index, value2=file_name))
                except OnionCryptoUnavailable as e:
                    self.log(f"  [Onion] {e}")
                    self.mark_failure_reason(str(e), "onion")
                    return False
                except OnionContainerError as e:
                    self.log(tr("worker.try_extract_onion_package.text_b951396b84", value1=file_name, value2=e))
                    self.mark_failure_reason(tr("worker.try_extract_onion_package.text_a427a93445", value1=file_name, value2=e), "onion")
                    return False
                except Exception as e:
                    self.log(tr("worker.try_extract_onion_package.text_5ab9707d5d", value1=file_name, value2=e))
                    self.mark_failure_reason(tr("worker.try_extract_onion_package.text_4b24114044", value1=file_name, value2=e), "onion")
                    return False
            self.mark_password_failure(file_name, tr("worker.try_extract_onion_package.text_496e063c55", value1=len(self.passwords)))
            return False

        if key_mode == "image":
            if not self.image_key_path or not Path(self.image_key_path).is_file():
                self.log(tr("worker.try_extract_onion_package.text_3bf7a2da2b"))
                self.mark_image_key_failure(file_name, tr("worker.try_extract_onion_package.text_696568c249"))
                return False
            try:
                restored, manifest = open_onion_package(file_path, out_dir, image_key_path=self.image_key_path)
                self.record_onion_part(restored, footer, manifest)
                self.log(tr("worker.try_extract_onion_package.text_358cbae03a", value1=restored.name))
                if footer.get("key_fingerprint"):
                    self.log(tr("worker.try_extract_onion_package.text_0ff053a338", value1=footer.get('key_fingerprint')))
                if manifest.get("payload_size") is not None:
                    self.log(tr("worker.try_extract_onion_package.text_ba9661ab86", value1=format_bytes(manifest.get('payload_size'))))
                return True
            except OnionImageKeyRequired:
                self.mark_image_key_failure(file_name, tr("worker.try_extract_onion_package.text_696568c249"))
                return False
            except OnionDecryptError:
                self.log(tr("worker.try_extract_onion_package.text_08d4a2516b", value1=file_name))
                self.mark_image_key_failure(file_name, tr("worker.try_extract_onion_package.text_ea0ec509c8"))
                return False
            except OnionCryptoUnavailable as e:
                self.log(f"  [Onion] {e}")
                self.mark_failure_reason(str(e), "onion")
                return False
            except OnionContainerError as e:
                self.log(tr("worker.try_extract_onion_package.text_ee45c171b9", value1=file_name, value2=e))
                self.mark_failure_reason(tr("worker.try_extract_onion_package.text_0e5c785bd4", value1=file_name, value2=e), "onion")
                return False
            except Exception as e:
                self.log(tr("worker.try_extract_onion_package.text_b7916a3321", value1=file_name, value2=e))
                self.mark_failure_reason(tr("worker.try_extract_onion_package.text_1512b79881", value1=file_name, value2=e), "onion")
                return False

        if key_mode == "image+password":
            if not self.image_key_path or not Path(self.image_key_path).is_file():
                self.log(tr("worker.try_extract_onion_package.text_19cd1531de"))
                self.mark_image_key_failure(file_name, tr("worker.try_extract_onion_package.text_696568c249"))
                return False
            if not self.passwords:
                self.log(tr("worker.try_extract_onion_package.text_008badbf54"))
                self.mark_password_failure(file_name, tr("worker.try_extract_onion_package.text_15d42c16e6"))
                return False
            for index, pwd in enumerate(self.passwords, 1):
                try:
                    restored, manifest = open_onion_package(
                        file_path,
                        out_dir,
                        password=pwd,
                        image_key_path=self.image_key_path,
                    )
                    self.record_onion_part(restored, footer, manifest)
                    self.log(tr("worker.try_extract_onion_package.text_380793aa6a", value1=index, value2=restored.name))
                    if footer.get("key_fingerprint"):
                        self.log(tr("worker.try_extract_onion_package.text_0ff053a338", value1=footer.get('key_fingerprint')))
                    if manifest.get("payload_size") is not None:
                        self.log(tr("worker.try_extract_onion_package.text_ba9661ab86", value1=format_bytes(manifest.get('payload_size'))))
                    return True
                except OnionImageKeyRequired:
                    self.mark_image_key_failure(file_name, tr("worker.try_extract_onion_package.text_696568c249"))
                    return False
                except OnionPasswordRequired:
                    self.mark_password_failure(file_name, tr("worker.try_extract_onion_package.text_7cc782ce89"))
                    return False
                except OnionDecryptError:
                    self.log(tr("worker.try_extract_onion_package.text_fcc7d45965", value1=index, value2=file_name))
                except OnionCryptoUnavailable as e:
                    self.log(f"  [Onion] {e}")
                    self.mark_failure_reason(str(e), "onion")
                    return False
                except OnionContainerError as e:
                    self.log(tr("worker.try_extract_onion_package.text_78b604064f", value1=file_name, value2=e))
                    self.mark_failure_reason(tr("worker.try_extract_onion_package.text_549f41b357", value1=file_name, value2=e), "onion")
                    return False
                except Exception as e:
                    self.log(tr("worker.try_extract_onion_package.text_48b22472b1", value1=file_name, value2=e))
                    self.mark_failure_reason(tr("worker.try_extract_onion_package.text_c22301f222", value1=file_name, value2=e), "onion")
                    return False
            self.mark_password_failure(file_name, tr("worker.try_extract_onion_package.text_e3e3b88c4e", value1=len(self.passwords)))
            return False

        try:
            restored, manifest = open_onion_package(file_path, out_dir, password="")
            self.record_onion_part(restored, footer, manifest)
            self.log(tr("worker.try_extract_onion_package.text_eb01058b46", value1=restored.name))
            if manifest.get("payload_size") is not None:
                self.log(tr("worker.try_extract_onion_package.text_ba9661ab86", value1=format_bytes(manifest.get('payload_size'))))
            return True
        except OnionCryptoUnavailable as e:
            self.log(f"  [Onion] {e}")
            self.mark_failure_reason(str(e), "onion")
        except OnionContainerError as e:
            self.log(tr("worker.try_extract_onion_package.text_806f2d1a82", value1=file_name, value2=e))
            self.mark_failure_reason(tr("worker.try_extract_onion_package.text_54cdbb6206", value1=file_name, value2=e), "onion")
        except Exception as e:
            self.log(tr("worker.try_extract_onion_package.text_7693c9fff4", value1=file_name, value2=e))
            self.mark_failure_reason(tr("worker.try_extract_onion_package.text_4583056d12", value1=file_name, value2=e), "onion")
        return False

    def try_extract_embedded_zip_payload(self, file_path, out_dir, source_failure_name=""):
        file_path = Path(file_path)
        out_dir = Path(out_dir)
        try:
            file_size = file_path.stat().st_size
        except Exception as e:
            self.log(tr("worker.try_extract_embedded_zip_payload.text_88f70cd3c7", value1=file_path.name, value2=e))
            return False

        self.log(tr("worker.try_extract_embedded_zip_payload.text_7eea95a957"))
        checked_entries = 0
        for offset in self.iter_signature_offsets(file_path, b"PK\x03\x04", max_hits=40):
            entry = self.parse_zip_local_entry(file_path, offset, file_size)
            if not entry:
                continue
            checked_entries += 1
            if entry["compression_method"] != 0:
                self.log(tr("worker.try_extract_embedded_zip_payload.text_c14a31819f", value1=entry['name'], value2=entry['compression_method']))
                continue
            try:
                with file_path.open("rb") as f:
                    f.seek(entry["data_start"])
                    payload_head = f.read(8)
            except Exception as e:
                self.log(tr("worker.try_extract_embedded_zip_payload.text_680f5a2f33", value1=entry['name'], value2=e))
                continue
            supported_name = self.is_supported_embedded_payload_name(entry["name"])
            if not (
                payload_head.startswith(b"7z\xbc\xaf\x27\x1c")
                or payload_head.startswith(b"Rar!\x1a\x07")
                or payload_head.startswith(b"PK\x03\x04")
                or supported_name
            ):
                self.log(tr("worker.try_extract_embedded_zip_payload.text_c8b2d81b67", value1=entry['name']))
                continue

            target_name = self.embedded_payload_target_name(entry, payload_head)
            target_dir = out_dir
            if self.split_volume_info(Path(target_name)):
                target_dir = self.embedded_split_group_dir(file_path, out_dir)
            candidate = unique_path(target_dir / target_name)
            self.log(
                tr("worker.try_extract_embedded_zip_payload.text_6cbcf0cd24", value1=entry['name'], value2=entry['data_start'], value3=format_bytes(entry['compressed_size']))
            )
            try:
                if not self.copy_file_range(
                    file_path,
                    candidate,
                    entry["data_start"],
                    entry["compressed_size"],
                    progress_start=15,
                    progress_end=48,
                    progress_label=tr("worker.copy_file_range.text_536180bb20", value1=candidate.name),
                ):
                    self.log(tr("worker.try_extract_embedded_zip_payload.text_b5d717ebfa", value1=candidate.name))
                    continue
                self.log(tr("worker.try_extract_embedded_zip_payload.text_a219234f09", value1=candidate.name))
                if self.split_volume_info(candidate):
                    self.clear_transient_extraction_failure(source_failure_name)
                    self.log(tr("worker.try_extract_embedded_zip_payload.text_696605fc94", value1=candidate.name))
                    return True
                if self.extract_embedded_payload_candidate(candidate, out_dir):
                    self.clear_transient_extraction_failure(source_failure_name)
                    self.clear_transient_extraction_failure(candidate.name)
                    try:
                        candidate.unlink(missing_ok=True)
                    except Exception as e:
                        self.log(tr("worker.try_extract_embedded_zip_payload.text_0a2b53f0bd", value1=candidate.name, value2=e))
                    self.log(tr("worker.try_extract_embedded_zip_payload.text_c62e4fdc98"))
                    return True
                self.clear_transient_extraction_failure(candidate.name)
                self.log(tr("worker.try_extract_embedded_zip_payload.text_672cb8492b", value1=candidate.name))
                try:
                    candidate.unlink(missing_ok=True)
                except Exception as e:
                    self.log(tr("worker.try_extract_embedded_zip_payload.text_9cfb893e2b", value1=candidate.name, value2=e))
            except Exception as e:
                self.log(tr("worker.try_extract_embedded_zip_payload.text_d2679f9f3f", value1=candidate.name, value2=e))
                self.clear_transient_extraction_failure(candidate.name)
                try:
                    candidate.unlink(missing_ok=True)
                except Exception:
                    pass

        if checked_entries == 0:
            self.log(tr("worker.try_extract_embedded_zip_payload.text_95ccfeae0b"))
        else:
            self.log(tr("worker.try_extract_embedded_zip_payload.text_e69d760bab", value1=checked_entries))
        return False

    def should_try_embedded_payload_first(self, file_path):
        return embedded_payload.should_try_embedded_payload_first(file_path)

    def might_be_archive(self, filepath):
        try:
            return embedded_payload.might_be_archive(filepath)
        except Exception as e:
            self.log(tr("worker.might_be_archive.text_e2738ac95d", value1=filepath.name, value2=e))
            return False

    def archive_signature_extension(self, filepath):
        try:
            return embedded_payload.archive_signature_extension(filepath)
        except Exception as e:
            self.log(tr("worker.archive_signature_extension.text_994b1913ec", value1=Path(filepath).name, value2=e))
            return ""

    def extensionless_archive_probe_extension(self, filepath):
        path = Path(filepath)
        if path.suffix:
            return ""
        return self.archive_signature_extension(path)

    def extensionless_extract_staging_dir(self, file_path, out_dir):
        file_path = Path(file_path)
        out_dir = Path(out_dir)
        safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", file_path.name).strip(" .") or "archive"
        base = out_dir / f"__extensionless_extract_{safe_name}"
        return unique_path(base)

    def move_staged_extraction_results(self, staging_dir, out_dir):
        staging_dir = Path(staging_dir)
        out_dir = Path(out_dir)
        moved_count = 0
        for item in sorted(staging_dir.iterdir(), key=lambda path: path.name.lower()):
            dest = unique_path(out_dir / item.name)
            shutil.move(str(item), str(dest))
            moved_count += 1
            self.log(tr("worker.move_staged_extraction_results.text_6c6e3e2bec", value1=dest.name))
        return moved_count

    def finish_successful_extensionless_extraction(self, file_path, staging_dir, out_dir):
        file_path = Path(file_path)
        try:
            file_path.unlink(missing_ok=True)
        except Exception as e:
            self.log(tr("worker.finish_successful_extensionless_extraction.text_5ed23e0738", value1=file_path.name, value2=e))
        self.move_staged_extraction_results(staging_dir, out_dir)

    def remove_tree_allow_readonly(self, path):
        path = Path(path)

        def onerror(func, raw_path, _exc_info):
            try:
                os.chmod(raw_path, 0o700)
                func(raw_path)
            except Exception:
                raise

        shutil.rmtree(path, onerror=onerror)

    def output_copy_complete(self, source, dest):
        source = Path(source)
        dest = Path(dest)
        if source.is_dir():
            return dest.is_dir() and folder_size(source) == folder_size(dest)
        if source.is_file():
            return dest.is_file() and safe_file_size(source) == safe_file_size(dest)
        return dest.exists()

    def move_output_item(self, source, dest):
        source = Path(source)
        dest = Path(dest)
        if source.is_dir():
            shutil.copytree(source, dest, copy_function=shutil.copy2)
            if not self.output_copy_complete(source, dest):
                raise RuntimeError(tr("worker.move_output_item.text_04c2023a12", value1=source.name))
            self.remove_tree_allow_readonly(source)
            return
        shutil.move(str(source), str(dest))

    def try_extract_extensionless_archive(self, file_path, out_dir, probe_extension):
        """Extract an inner archive that lost its file extension."""
        file_path = Path(file_path)
        out_dir = Path(out_dir)
        staging_dir = self.extensionless_extract_staging_dir(file_path, out_dir)
        staging_dir.mkdir(parents=True, exist_ok=True)
        direct_failure_state = self.snapshot_failure_state()
        try:
            success, password = self.try_extract_with_passwords(file_path, staging_dir)
            if success:
                self.finish_successful_extensionless_extraction(file_path, staging_dir, out_dir)
                return True, password
            self.restore_failure_state(direct_failure_state)

            probe_path = unique_path(file_path.with_name(f"{file_path.name}_as_archive{probe_extension}"))
            try:
                os.link(file_path, probe_path)
                self.log(tr("worker.try_extract_extensionless_archive.text_294bd6470d", value1=probe_path.name))
            except Exception as e:
                self.log(tr("worker.try_extract_extensionless_archive.text_05814f5725", value1=file_path.name, value2=e))
                return False, None

            try:
                probe_failure_state = self.snapshot_failure_state()
                success, password = self.try_extract_with_passwords(probe_path, staging_dir)
                if success:
                    self.finish_successful_extensionless_extraction(file_path, staging_dir, out_dir)
                    return True, password
                self.restore_failure_state(probe_failure_state)

                if self.sz_path and probe_extension.lower() in {".zip", ".7z"}:
                    if self.passwords:
                        for index, pwd in enumerate(self.passwords, 1):
                            if self.run_7z_extract(probe_path, staging_dir, password=pwd):
                                self.finish_successful_extensionless_extraction(file_path, staging_dir, out_dir)
                                self.log(tr("worker.try_extract_extensionless_archive.text_1a5c25f881", value1=index, value2=file_path.name))
                                return True, pwd
                            self.log(tr("worker.try_extract_extensionless_archive.text_7695f39fb4", value1=index, value2=file_path.name))
                    elif self.run_7z_extract(probe_path, staging_dir):
                        self.finish_successful_extensionless_extraction(file_path, staging_dir, out_dir)
                        self.log(tr("worker.try_extract_extensionless_archive.text_72b1c79456", value1=file_path.name))
                        return True, None

                return False, None
            finally:
                try:
                    probe_path.unlink(missing_ok=True)
                except Exception as e:
                    self.log(tr("worker.try_extract_extensionless_archive.text_f407d46e82", value1=probe_path.name, value2=e))
        finally:
            try:
                shutil.rmtree(staging_dir, ignore_errors=True)
            except Exception as e:
                self.log(tr("worker.try_extract_extensionless_archive.text_404e14436c", value1=staging_dir.name, value2=e))

    def consolidate_split_groups(self, root_dir):
        """Move scattered split volumes next to their single detected first volume.

        Some disguised files contain encrypted ZIP entries that must be extracted
        by the tool, while sibling volumes can be directly carved. That can leave
        ``name.7z.001`` in the temp root and ``name.7z.002`` in an isolated
        carved-volume folder. 7-Zip needs those parts side by side.
        """
        root_dir = Path(root_dir)
        groups = {}
        try:
            files = [p for p in root_dir.rglob("*") if p.is_file()]
        except Exception as e:
            self.log(tr("worker.consolidate_split_groups.text_7bbca136ed", value1=e))
            return 0

        for path in files:
            info = self.split_volume_info(path)
            if not info:
                continue
            key = (info.get("type", ""), str(info.get("base_name", "")))
            if not key[0] or not key[1]:
                continue
            groups.setdefault(key, []).append((path, info))

        moved_count = 0
        for (_group_type, base_name), entries in groups.items():
            first_entries = [(path, info) for path, info in entries if info.get("entry_is_first")]
            if len(first_entries) != 1:
                if len(first_entries) > 1:
                    self.log(tr("worker.consolidate_split_groups.text_c5de8f46cd", value1=base_name))
                continue

            first_path, _first_info = first_entries[0]
            target_dir = first_path.parent
            for path, info in sorted(entries, key=lambda item: int(item[1].get("num", 0) or 0)):
                if path.parent == target_dir:
                    continue
                target = target_dir / path.name
                if target.exists():
                    self.log(tr("worker.consolidate_split_groups.text_5bb6fdb58c", value1=target.name))
                    continue
                try:
                    shutil.move(str(path), str(target))
                    moved_count += 1
                    self.log(tr("worker.consolidate_split_groups.text_c843c8f861", value1=path.name, value2=target_dir))
                except Exception as e:
                    self.log(tr("worker.consolidate_split_groups.text_c5ca04c1d6", value1=path.name, value2=e))
        return moved_count

    def embedded_split_group_source_label(self, group_dir, item=None):
        group_dir = Path(group_dir)
        key = os.path.normcase(str(group_dir.resolve(strict=False)))
        source_dir = self.embedded_split_group_sources.get(key)
        label = ""
        if source_dir is not None:
            source_dir = Path(source_dir)
            label = source_dir.name
            if item is not None:
                item = Path(item)
                item_base = item.name if item.is_dir() else item.stem
                if label.casefold() == item_base.casefold() and source_dir.parent.name:
                    label = source_dir.parent.name
        if not label:
            label = re.sub(r"_[0-9a-f]{10}$", "", group_dir.name, flags=re.IGNORECASE)
        # i18n: ignore - canonical generated collision suffix, kept stable across locales
        label = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(label or "来源")).strip(" ._")
        return (label or "来源")[:48]  # i18n: ignore - canonical generated collision suffix

    def embedded_split_promotion_target(self, root_dir, group_dir, item):
        root_dir = Path(root_dir)
        item = Path(item)
        direct = root_dir / item.name
        if not direct.exists():
            return direct
        source_label = self.embedded_split_group_source_label(group_dir, item)
        if item.is_dir():
            sourced = root_dir / f"{item.name}_来自_{source_label}"  # i18n: ignore - canonical generated file name
        else:
            sourced = root_dir / f"{item.stem}_来自_{source_label}{item.suffix}"  # i18n: ignore - canonical generated file name
        return unique_path(sourced)

    def promote_embedded_split_group_outputs(self, root_dir):
        """Remove internal split-isolation prefixes before final output.

        Embedded split volumes are carved into
        ``__embedded_split_groups/<source>_<digest>`` to keep same-named
        batches isolated. Archives extracted inside those folders must retain
        their own relative layout, but the two technical prefix levels must
        never become part of the user-visible result.
        """
        root_dir = Path(root_dir)
        isolation_root = root_dir / "__embedded_split_groups"
        stats = {"groups": 0, "items": 0, "failures": 0}
        if not isolation_root.is_dir():
            return stats

        for group_dir in sorted(isolation_root.iterdir(), key=lambda path: path.name.lower()):
            if not group_dir.is_dir():
                target = unique_path(root_dir / group_dir.name)
                try:
                    shutil.move(str(group_dir), str(target))
                    stats["items"] += 1
                    self.log(tr("worker.promote_embedded_split_group_outputs.text_b1599a6d85", value1=target.name))
                except Exception as e:
                    stats["failures"] += 1
                    self.log(tr("worker.promote_embedded_split_group_outputs.text_b526cea8c7", value1=group_dir.name, value2=e))
                    self.mark_failure_reason(tr("worker.promote_embedded_split_group_outputs.text_896896ad75", value1=group_dir.name, value2=e))
                continue

            stats["groups"] += 1
            for item in sorted(group_dir.iterdir(), key=lambda path: path.name.lower()):
                target = self.embedded_split_promotion_target(root_dir, group_dir, item)
                try:
                    shutil.move(str(item), str(target))
                    stats["items"] += 1
                    self.log(tr("worker.promote_embedded_split_group_outputs.text_f04e79f523", value1=group_dir.name, value2=target.name))
                except Exception as e:
                    stats["failures"] += 1
                    self.log(tr("worker.promote_embedded_split_group_outputs.text_95e6698fb1", value1=item.name, value2=e))
                    self.mark_failure_reason(tr("worker.promote_embedded_split_group_outputs.text_eb0da7e61d", value1=item.name, value2=e))
            try:
                if not any(group_dir.iterdir()):
                    group_dir.rmdir()
            except Exception as e:
                stats["failures"] += 1
                self.log(tr("worker.promote_embedded_split_group_outputs.text_9250d48b89", value1=group_dir.name, value2=e))

        try:
            if not any(isolation_root.iterdir()):
                isolation_root.rmdir()
        except Exception as e:
            stats["failures"] += 1
            self.log(tr("worker.promote_embedded_split_group_outputs.text_d2c89c3acb", value1=e))
        return stats

    def is_koi_zipmod_archive(self, file_path):
        if read_zipmod_manifest is None:
            return False
        path = Path(file_path)
        suffix = path.suffix.lower()
        if suffix not in {".zip", ".zipmod"} and self.archive_signature_extension(path) != ".zip":
            return False
        try:
            manifest = read_zipmod_manifest(path)
        except Exception:
            return False
        if not manifest:
            return False
        manifest_path = str(manifest.get("manifest_path") or "").replace("\\", "/").strip("/")
        return bool(manifest_path) and "/" not in manifest_path

    def process_inner_layer(self, temp_dir, final_dir):
        self.report_progress(82, tr("worker.process_inner_layer.text_69d3617dad"))
        self.log(tr("worker.process_inner_layer.text_8bf6337c7b"))
        self.log(tr("worker.process_inner_layer.text_80c938ba6d", value1=temp_dir))
        self.log(tr("worker.process_inner_layer.text_cd4cf2c0d9"))
        moved_split_parts = self.consolidate_split_groups(temp_dir)
        if moved_split_parts:
            self.log(tr("worker.process_inner_layer.text_641ca373a6", value1=moved_split_parts))
        has_more_layers = True
        loop_count = 0
        scanned_shells = set()
        archive_hits = 0
        hidden_media_hits = 0
        moved_count = 0
        media_exts = {'.jpg', '.jpeg', '.png', '.gif', '.mp4', '.mp3', '.wav', '.bmp', '.avi'}

        while has_more_layers and loop_count < 15:
            has_more_layers = False
            loop_count += 1
            round_hits = 0
            self.log(tr("worker.process_inner_layer.text_de81b601c9", value1=loop_count))

            for file_path in sorted(temp_dir.rglob("*")):
                if not file_path.is_file():
                    continue
                filepath_str = str(file_path)
                if filepath_str in scanned_shells:
                    continue
                onion_result = self.try_extract_onion_package(file_path, file_path.parent)
                if onion_result is None:
                    continue
                if onion_result:
                    archive_hits += 1
                    round_hits += 1
                    self.log(tr("worker.process_inner_layer.text_413f427a2a", value1=file_path.name))
                    try:
                        file_path.unlink(missing_ok=True)
                    except Exception as e:
                        self.log(tr("worker.process_inner_layer.text_419be46f9d", value1=file_path.name, value2=e))
                    has_more_layers = True
                else:
                    scanned_shells.add(filepath_str)
                    self.log(tr("worker.process_inner_layer.text_93183382d7", value1=file_path.name))

            for ext in ['.001', '.7z', '.rar', '.zip']:
                for file_path in sorted(temp_dir.rglob(f"*{ext}")):
                    if not file_path.exists():
                        continue
                    filepath_str = str(file_path)
                    if filepath_str in scanned_shells:
                        continue

                    if ext == ".zip" and self.is_koi_zipmod_archive(file_path):
                        scanned_shells.add(filepath_str)
                        self.log(tr("worker.process_inner_layer.text_5254d67547", value1=file_path.name))
                        continue

                    complete, incomplete_note = self.onion_payload_group_complete(file_path)
                    if not complete:
                        scanned_shells.add(filepath_str)
                        self.log(tr("worker.process_inner_layer.text_5f1a641f72", value1=incomplete_note, value2=file_path.name))
                        self.mark_failure_reason(incomplete_note)
                        continue

                    self.log(tr("worker.process_inner_layer.text_43aa7f11ec", value1=file_path.name))
                    split_info = self.split_volume_info(file_path)
                    extract_dir = file_path.parent
                    failure_state = self.snapshot_failure_state()
                    if split_info:
                        success, _ = self.try_extract_split_archive(file_path, extract_dir, split_info)
                    else:
                        success, _ = self.try_extract_with_passwords(file_path, extract_dir)
                    if not success:
                        self.restore_failure_state(failure_state)
                    if success:
                        archive_hits += 1
                        round_hits += 1
                        self.log(tr("worker.process_inner_layer.text_2b0795388d", value1=file_path.name))
                        try:
                            file_path.unlink(missing_ok=True)
                        except Exception as e:
                            self.log(tr("worker.process_inner_layer.text_a7ccaf1159", value1=file_path.name, value2=e))
                        has_more_layers = True
                        if ext == '.001':
                            base = file_path.stem
                            removed_parts = 0
                            for part in file_path.parent.glob(f"{base}.*"):
                                if re.fullmatch(r"\.\d{3}", part.suffix.lower()) and part.suffix.lower() != ".001":
                                    scanned_shells.add(str(part))
                                    try:
                                        part.unlink(missing_ok=True)
                                        removed_parts += 1
                                    except Exception as e:
                                        self.log(tr("worker.process_inner_layer.text_fb70d34e94", value1=part.name, value2=e))
                            if removed_parts:
                                self.log(tr("worker.process_inner_layer.text_9fd590f63a", value1=removed_parts))
                        elif ext == '.rar':
                            match = re.search(r'\.part(\d+)\.rar$', file_path.name, re.IGNORECASE)
                            if match:
                                base = file_path.name[:match.start()]
                                removed_parts = 0
                                for part in file_path.parent.glob(f"{base}.part*.rar"):
                                    scanned_shells.add(str(part))
                                    try:
                                        part.unlink(missing_ok=True)
                                        removed_parts += 1
                                    except Exception as e:
                                        self.log(tr("worker.process_inner_layer.text_fbe44fd189", value1=part.name, value2=e))
                                if removed_parts:
                                    self.log(tr("worker.process_inner_layer.text_534d8d7fc6", value1=removed_parts))
                    else:
                        scanned_shells.add(filepath_str)
                        self.log(tr("worker.process_inner_layer.text_3ea3440e19", value1=file_path.name))

            for file_path in sorted(temp_dir.rglob("*")):
                if not file_path.is_file():
                    continue
                filepath_str = str(file_path)
                if filepath_str in scanned_shells:
                    continue
                probe_extension = self.extensionless_archive_probe_extension(file_path)
                if not probe_extension:
                    continue
                if probe_extension == ".zip" and self.is_koi_zipmod_archive(file_path):
                    scanned_shells.add(filepath_str)
                    self.log(tr("worker.process_inner_layer.text_8585394b1a", value1=file_path.name))
                    continue

                self.log(
                    tr("worker.process_inner_layer.text_5f6831d3b6", value1=file_path.name, value2=probe_extension.lstrip('.').upper())
                )
                failure_state = self.snapshot_failure_state()
                success, _ = self.try_extract_extensionless_archive(file_path, file_path.parent, probe_extension)
                if not success:
                    self.restore_failure_state(failure_state)
                if success:
                    archive_hits += 1
                    round_hits += 1
                    self.log(tr("worker.process_inner_layer.text_0223f92d9d", value1=file_path.name))
                    try:
                        if file_path.is_file():
                            file_path.unlink(missing_ok=True)
                    except Exception as e:
                        self.log(tr("worker.finish_successful_extensionless_extraction.text_5ed23e0738", value1=file_path.name, value2=e))
                    has_more_layers = True
                else:
                    scanned_shells.add(filepath_str)
                    self.mark_failure_reason(tr("worker.process_inner_layer.text_403515d5c3", value1=file_path.name))
                    self.log(tr("worker.process_inner_layer.text_94b24fd10b", value1=file_path.name))

            for file_path in sorted(temp_dir.rglob("*")):
                if not file_path.is_file():
                    continue
                filepath_str = str(file_path)
                if filepath_str in scanned_shells:
                    continue
                ext = file_path.suffix.lower()
                if ext not in media_exts:
                    # 本轮前面几个阶段可能刚解出新的内层压缩壳。不要把这些新文件
                    # 提前标成“已扫描”，否则下一轮无法继续处理连续嵌套结构。
                    if (
                        ext in {'.001', '.7z', '.rar', '.zip'}
                        or (not ext and self.extensionless_archive_probe_extension(file_path))
                        or read_footer(file_path) is not None
                    ):
                        continue
                    scanned_shells.add(filepath_str)
                    continue
                if read_footer(file_path) is not None:
                    continue
                card_type = self.koi_card_type(file_path)
                if card_type:
                    scanned_shells.add(filepath_str)
                    self.log(tr("worker.process_inner_layer.text_0f6d2b7e91", value1=file_path.name, value2=card_type))
                    continue
                if not self.might_be_archive(file_path):
                    scanned_shells.add(filepath_str)
                    continue

                self.log(tr("worker.process_inner_layer.text_6b3d52d80f", value1=file_path.name))
                test_zip = file_path.with_name(file_path.name + "_test.zip")
                try:
                    shutil.copy2(file_path, test_zip)
                    failure_state = self.snapshot_failure_state()
                    success, _ = self.try_extract_with_passwords(test_zip, file_path.parent)
                    if not success:
                        self.restore_failure_state(failure_state)
                    test_zip.unlink(missing_ok=True)
                    if success:
                        hidden_media_hits += 1
                        round_hits += 1
                        self.log(tr("worker.process_inner_layer.text_743b68a3b1", value1=file_path.name))
                        try:
                            file_path.unlink(missing_ok=True)
                        except Exception as e:
                            self.log(tr("worker.process_inner_layer.text_ca0a597309", value1=file_path.name, value2=e))
                        has_more_layers = True
                    else:
                        scanned_shells.add(filepath_str)
                        self.log(tr("worker.process_inner_layer.text_0000cddd42", value1=file_path.name))
                except Exception as e:
                    scanned_shells.add(filepath_str)
                    self.log(tr("worker.process_inner_layer.text_9264489a98", value1=file_path.name, value2=e))

            if round_hits == 0:
                self.log(tr("worker.process_inner_layer.text_5ea1f4b25d", value1=loop_count))

        if loop_count >= 15 and has_more_layers:
            self.log(tr("worker.process_inner_layer.text_bbbb899b8e"))

        for index_file in sorted(temp_dir.rglob("__onion_package_index.json")):
            try:
                index_file.unlink(missing_ok=True)
            except Exception:
                pass

        promoted_split_outputs = self.promote_embedded_split_group_outputs(temp_dir)
        if promoted_split_outputs["items"]:
            self.log(
                tr("worker.process_inner_layer.text_7efa3be5e4", value1=promoted_split_outputs['groups'], value2=promoted_split_outputs['items'])
            )

        for dir_path in sorted((p for p in temp_dir.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
            try:
                if dir_path != temp_dir and not any(dir_path.iterdir()):
                    dir_path.rmdir()
            except Exception:
                pass

        self.log(tr("worker.process_inner_layer.text_2260186fd8"))
        self.report_progress(92, tr("worker.process_inner_layer.text_8cd86fceb4"))
        for item in temp_dir.iterdir():
            dest = unique_path(final_dir / item.name)
            try:
                self.move_output_item(item, dest)
                moved_count += 1
                self.log(tr("worker.process_inner_layer.text_84e588c384", value1=dest.name))
            except Exception as e:
                self.log(tr("worker.process_inner_layer.text_1007564b90", value1=item.name, value2=dest, value3=e))
                self.mark_failure_reason(tr("worker.process_inner_layer.text_7be61fe988", value1=item.name, value2=e))
        self.log(tr("worker.process_inner_layer.text_106b89d519", value1=archive_hits, value2=hidden_media_hits, value3=moved_count))

    def run(self):
        if self.output_to_source:
            self.run_source_output_batches()
            return
        if self.relative_output_paths:
            self.run_relative_output_batches()
            return

        processed_count = 0
        standard_success_count = 0
        repaired_success_count = 0
        embedded_success_count = 0
        onion_success_count = 0
        volume_success_count = 0
        fallback_count = 0
        skipped_count = 0
        fatal_error = None
        output_delta = {"file_count": 0, "dir_count": 0, "total_size": 0, "has_output": False}
        temp_task_dir = None
        final_dir = Path(self.output_dir)

        try:
            self.report_progress(0, tr("unpack.progress.preparing"))
            temp_task_dir = create_task_temp_dir("unpack", final_dir)
            temp_dir = temp_task_dir / "temp_extract"
            temp_repair_dir = temp_task_dir / "repaired_temp"
            if paths_overlap(temp_task_dir, final_dir):
                raise RuntimeError(tr("worker.run.text_5c95edcca1"))
            raw_total_files = len(self.file_queue)
            password_mode = tr("worker.run.text_e13de5aa7f", value1=len(self.passwords)) if self.passwords else tr("worker.run.text_82211d148d")

            final_dir.mkdir(parents=True, exist_ok=True)
            output_before = collect_output_inventory(final_dir)

            self.log(tr("worker.run.text_f0b84748a3"))
            self.log(tr("worker.run.text_9bfef54d6c"))
            self.log(tr("worker.run.text_d0f2d11d84"))
            self.log(tr("worker.run.text_eb2d8bd0a6", value1=raw_total_files))
            self.log(tr("worker.run.text_278c935303", value1=password_mode))
            self.log(tr("worker.run.text_4f432b2f12", value1=final_dir))
            self.log(tr("worker.run.text_31b778b239", value1=temp_task_dir))
            self.log(tr("worker.run.text_0077af7b55", value1=temp_dir))
            self.log(tr("worker.run.text_14e6228bc2", value1=temp_repair_dir))
            self.log(tr("worker.run.text_9db5bb33c6", value1=tr("worker.run.text_40d923c8d1") if self.delete_source else tr("worker.run.text_7e433dac40")))
            self.log(tr("worker.run.text_edae073a7a", value1=tr("worker.run.text_d046ac70de") if self.keep_temp else tr("worker.run.text_d4dbe6ee3f")))

            for d in [temp_dir, temp_repair_dir]:
                d.mkdir(parents=True, exist_ok=True)
            self.log(tr("worker.run.text_2b7f230aa5"))

            tasks, pre_skipped = self.prepare_file_tasks()
            skipped_count += pre_skipped
            total_files = len(tasks)

            for index, task in enumerate(tasks, 1):
                if self.is_cancel_requested():
                    break
                file_path = Path(task["path"])
                file_progress_base = 5 + int(((index - 1) / max(1, total_files)) * 75)
                file_progress_done = 5 + int((index / max(1, total_files)) * 75)
                self.report_progress(file_progress_base, tr("worker.run.text_c95d6f6b8b", value1=index, value2=total_files, value3=file_path.name))

                processed_count += 1
                if task.get("kind") == "volume":
                    info = task.get("info", {})
                    parts = task.get("parts", [])
                    self.log(tr("worker.run.text_0bcb2af68b", value1=index, value2=total_files, value3=file_path.name))
                    self.log(tr("worker.run.text_36bf8addcf", value1=info.get('label', tr("worker.run.text_b0e6f6bcc4"))))
                    self.log(tr("worker.run.text_d4a380ba3f", value1=file_path))
                    self.log(tr("worker.run.text_f8424a4614", value1=len(parts)))
                    if parts:
                        self.log(tr("worker.run.text_1e944d9ae7") + "、".join(part.name for part in parts[:8]) + (" ..." if len(parts) > 8 else ""))
                    self.log(tr("worker.run.text_b2c5b13847"))
                    self.report_progress(file_progress_base + 5, tr("worker.run.text_8b19eb8ea9", value1=index, value2=total_files, value3=file_path.name))
                    success, _ = self.try_extract_split_archive(file_path, temp_dir, info)
                    if success:
                        volume_success_count += 1
                        self.log(tr("worker.run.text_63af68f7d1"))
                        if self.delete_source:
                            removed_parts = 0
                            for part in parts:
                                try:
                                    part.unlink(missing_ok=True)
                                    removed_parts += 1
                                except Exception as e:
                                    self.log(tr("worker.run.text_19ba8ebbe9", value1=part.name, value2=e))
                            self.log(tr("worker.run.text_73507f1fa9", value1=removed_parts))
                        else:
                            self.log(tr("worker.run.text_f3a8eb78b6"))
                    else:
                        fallback_count += 1
                        self.log(tr("worker.run.text_0d528256a0"))
                    continue

                self.log(tr("worker.run.text_a8c9fc62dc", value1=index, value2=total_files, value3=file_path.name))
                self.log(tr("worker.run.text_0e2c1f1721", value1=format_bytes(safe_file_size(file_path))))
                self.log(tr("worker.run.text_b945ea84ac", value1=file_path))

                onion_result = self.try_extract_onion_package(file_path, temp_dir)
                if onion_result is not None:
                    if onion_result:
                        onion_success_count += 1
                        self.log(tr("worker.run.text_96c20237da"))
                        if self.delete_source:
                            try:
                                file_path.unlink(missing_ok=True)
                                self.log(tr("worker.run.text_0e1013fb8d"))
                            except Exception as e:
                                self.log(tr("worker.run.text_3dcb341ec3", value1=e))
                        else:
                            self.log(tr("worker.run.text_ca421e7a1e"))
                        self.report_progress(file_progress_done, tr("worker.run.text_f9c7087677", value1=index, value2=total_files, value3=file_path.name))
                    else:
                        fallback_count += 1
                        self.log(tr("worker.run.text_372b05dfbe"))
                        self.report_progress(file_progress_done, tr("worker.run.text_776083d571", value1=index, value2=total_files, value3=file_path.name))
                    continue

                if self.should_try_embedded_payload_first(file_path):
                    self.log(tr("worker.run.text_c0aea30078"))
                    self.report_progress(file_progress_base + 4, tr("worker.run.text_950ade4c7c", value1=index, value2=total_files, value3=file_path.name))
                    if self.try_extract_embedded_zip_payload(file_path, temp_dir):
                        embedded_success_count += 1
                        if self.delete_source:
                            try:
                                file_path.unlink(missing_ok=True)
                                self.log(tr("worker.run.text_0e1013fb8d"))
                            except Exception as e:
                                self.log(tr("worker.run.text_3dcb341ec3", value1=e))
                        else:
                            self.log(tr("worker.run.text_ca421e7a1e"))
                        self.report_progress(file_progress_done, tr("worker.run.text_f9c7087677", value1=index, value2=total_files, value3=file_path.name))
                        continue
                    self.log(tr("worker.run.text_295f65705a"))

                temp_zip_path = temp_dir / (file_path.stem + ".zip")

                try:
                    shutil.copy2(file_path, temp_zip_path)
                    self.log(tr("worker.run.text_0511bbdda0", value1=temp_zip_path.name))
                except Exception as e:
                    fallback_count += 1
                    self.log(tr("worker.run.text_c922a9af49", value1=e))
                    self.mark_failure_reason(tr("worker.run.text_663b6cb2ed", value1=file_path.name, value2=e))
                    continue

                self.log(tr("worker.run.text_b308bcce96"))
                self.report_progress(file_progress_base + 8, tr("worker.run.text_ea71128f5b", value1=index, value2=total_files, value3=file_path.name))
                success, _ = self.try_extract_with_passwords(temp_zip_path, temp_dir)
                if success:
                    standard_success_count += 1
                    self.log(tr("worker.run.text_856c593fef"))
                    try:
                        temp_zip_path.unlink(missing_ok=True)
                    except Exception as e:
                        self.log(tr("worker.run.text_77ff0964de", value1=e))
                    if self.delete_source:
                        try:
                            file_path.unlink(missing_ok=True)
                            self.log(tr("worker.run.text_0e1013fb8d"))
                        except Exception as e:
                            self.log(tr("worker.run.text_3dcb341ec3", value1=e))
                    else:
                        self.log(tr("worker.run.text_ca421e7a1e"))
                    self.report_progress(file_progress_done, tr("worker.run.text_f9c7087677", value1=index, value2=total_files, value3=file_path.name))
                else:
                    self.log(tr("worker.run.text_d61b837f00"))
                    self.report_progress(file_progress_base + 18, tr("worker.run.text_950ade4c7c", value1=index, value2=total_files, value3=file_path.name))
                    if self.try_extract_embedded_zip_payload(file_path, temp_dir, temp_zip_path.name):
                        embedded_success_count += 1
                        try:
                            temp_zip_path.unlink(missing_ok=True)
                        except Exception as e:
                            self.log(tr("worker.run.text_d8f72d2e2f", value1=e))
                        if self.delete_source:
                            try:
                                file_path.unlink(missing_ok=True)
                                self.log(tr("worker.run.text_0e1013fb8d"))
                            except Exception as e:
                                self.log(tr("worker.run.text_3dcb341ec3", value1=e))
                        else:
                            self.log(tr("worker.run.text_ca421e7a1e"))
                        self.report_progress(file_progress_done, tr("worker.run.text_f9c7087677", value1=index, value2=total_files, value3=file_path.name))
                        continue

                    self.log(tr("worker.run.text_a23b941b7d"))
                    self.report_progress(file_progress_base + 28, tr("worker.run.text_54518cff59", value1=index, value2=total_files, value3=file_path.name))
                    try:
                        temp_zip_path.unlink(missing_ok=True)
                    except Exception as e:
                        self.log(tr("worker.run.text_d8f72d2e2f", value1=e))

                    temp_target_zip = temp_repair_dir / (file_path.stem + "_temp.zip")
                    try:
                        shutil.copy2(file_path, temp_target_zip)
                        self.log(tr("worker.run.text_e8232411b3", value1=temp_target_zip.name))
                    except Exception as e:
                        fallback_count += 1
                        self.log(tr("worker.run.text_99349c33ff", value1=e))
                        self.mark_failure_reason(tr("worker.run.text_8c3b2e12fb", value1=file_path.name, value2=e))
                        continue

                    self.run_command([self.winrar_path, "r", str(temp_target_zip), str(temp_repair_dir) + os.sep])
                    repaired_target = self.find_rebuilt_file(temp_repair_dir, temp_target_zip.name)

                    if not repaired_target:
                        self.log(tr("worker.run.text_bc3b2ecba9"))
                        temp_target_rar = temp_repair_dir / (file_path.stem + "_temp.rar")
                        try:
                            shutil.copy2(file_path, temp_target_rar)
                            self.run_command([self.winrar_path, "r", str(temp_target_rar), str(temp_repair_dir) + os.sep])
                            repaired_target = self.find_rebuilt_file(temp_repair_dir, temp_target_rar.name)
                        except Exception as e:
                            self.log(tr("worker.run.text_b7a82f0aad", value1=e))
                            self.mark_failure_reason(tr("worker.run.text_fd06cd5699", value1=file_path.name, value2=e))
                        finally:
                            try:
                                temp_target_rar.unlink(missing_ok=True)
                            except Exception as e:
                                self.log(tr("worker.run.text_18041ebbe1", value1=e))

                    if repaired_target:
                        self.log(tr("worker.run.text_431640b314", value1=repaired_target.name))
                        success_repair, _ = self.try_extract_with_passwords(repaired_target, temp_dir)
                        if success_repair:
                            repaired_success_count += 1
                            self.clear_transient_extraction_failure(temp_zip_path.name)
                            self.log(tr("worker.run.text_dae02b7dd0"))
                            if self.delete_source:
                                try:
                                    file_path.unlink(missing_ok=True)
                                    self.log(tr("worker.run.text_0e1013fb8d"))
                                except Exception as e:
                                    self.log(tr("worker.run.text_3dcb341ec3", value1=e))
                            else:
                                self.log(tr("worker.run.text_ca421e7a1e"))
                            self.report_progress(file_progress_done, tr("worker.run.text_f9c7087677", value1=index, value2=total_files, value3=file_path.name))
                        else:
                            fallback_count += 1
                            fallback_target = unique_path(final_dir / repaired_target.name)
                            shutil.copy2(repaired_target, fallback_target)
                            self.log(tr("worker.run.text_4cc84a7eea", value1=fallback_target.name))
                            self.mark_failure_reason(tr("worker.run.text_a36882afcf", value1=file_path.name))
                    else:
                        fallback_count += 1
                        if file_path.parent.resolve(strict=False) == final_dir.resolve(strict=False):
                            self.log(tr("worker.run.text_2b0e1e02dc", value1=file_path.name))
                        else:
                            fallback_target = unique_path(final_dir / file_path.name)
                            shutil.copy2(file_path, fallback_target)
                            self.log(tr("worker.run.text_f90033f07b", value1=fallback_target.name))
                        self.mark_failure_reason(tr("worker.run.text_86d4d3accf", value1=file_path.name))
                    self.report_progress(file_progress_done, tr("worker.run.text_776083d571", value1=index, value2=total_files, value3=file_path.name))

                    try:
                        temp_target_zip.unlink(missing_ok=True)
                    except Exception as e:
                        self.log(tr("worker.run.text_1a1a2235d2", value1=e))

            if not self.is_cancel_requested():
                self.process_inner_layer(temp_dir, final_dir)

            if not self.keep_temp:
                self.log(tr("worker.run.text_75c973e5e9"))
                self.report_progress(96, tr("worker.run.text_1ead0bced8"))
                cleanup_task_temp_dir(temp_task_dir, final_dir)
                temp_task_dir = None
                self.log(tr("worker.run.text_e0299ee1b4"))
            else:
                self.log(tr("worker.run.text_6e3c5ec483", value1=temp_task_dir))

            output_after = collect_output_inventory(final_dir)
            output_delta = compare_output_inventory(output_before, output_after)
            self.report_progress(98, tr("worker.run.text_fad9bfb113"))
        except Exception as e:
            fatal_error = e
            self.log(tr("worker.run.text_7b2381f23e", value1=e))
        finally:
            if temp_task_dir is not None and not self.keep_temp:
                try:
                    cleanup_task_temp_dir(temp_task_dir, final_dir)
                except Exception as e:
                    self.log(tr("worker.run.text_6db1ac01db", value1=e))
            self.log(tr("worker.run.text_ea560739bc"))
            self.log(
                tr("worker.run.text_59538549dc", value1=processed_count, value2=standard_success_count, value3=repaired_success_count, value4=embedded_success_count, value5=onion_success_count, value6=volume_success_count, value7=fallback_count, value8=skipped_count)
            )
            self.log(
                tr("worker.run.text_eb4077f1e8", value1=output_delta['file_count'], value2=output_delta['dir_count'], value3=format_bytes(output_delta['total_size']))
            )
            valid_success_count = standard_success_count + repaired_success_count + embedded_success_count + onion_success_count + volume_success_count
            if valid_success_count > 0 and not output_delta.get("has_output"):
                self.mark_failure_reason(tr("worker.run.text_d76925bcbe"), "no_output")
            if skipped_count > 0 and processed_count == 0:
                self.mark_failure_reason(tr("worker.run.text_c9cf223931"))

            failure_reasons = self.summarize_failure_reasons()
            reason_text = "；".join(failure_reasons[:5])
            if failure_reasons:
                self.log(tr("worker.run.text_6e6d7f075f") + reason_text + "。")

            if self.is_cancel_requested():
                detail = self.with_environment_hint(tr("worker.run.text_cancelled"))
                self.result_status = "failed"
                self.result_reason = detail
                self.result_message = self.classify_result_message("failed", "cancelled")
                self.log(tr("worker.run.text_cancelled_detail", value1=detail))
            elif fatal_error:
                detail = self.with_environment_hint(reason_text or tr("worker.run.text_d79943783c", value1=fatal_error))
                self.result_status = "failed"
                self.result_reason = detail
                self.result_message = self.classify_result_message("failed", detail)
                self.log(tr("worker.run.text_5b83797e9c", value1=detail))
            elif self.interactive_cancel_files and valid_success_count == 0:
                detail = self.with_environment_hint(reason_text or tr("worker.run.text_9d9b965b26"))
                self.result_status = "failed"
                self.result_reason = detail
                self.result_message = self.classify_result_message("failed", detail)
                self.log(tr("worker.run.text_36504e50c7", value1=detail))
            elif valid_success_count > 0 and fallback_count > 0:
                detail = self.with_environment_hint(tr("worker.run.text_1d7aebe904", value1=reason_text) if reason_text else tr("worker.run.text_7387560af5"))
                self.result_status = "partial"
                self.result_reason = detail
                self.result_message = self.classify_result_message("partial", detail)
                self.log(tr("worker.run.text_2901859b61", value1=detail))
            elif valid_success_count > 0 and output_delta.get("has_output"):
                if failure_reasons:
                    detail = self.with_environment_hint(tr("worker.run.text_d119156a9d", value1=reason_text))
                    self.result_status = "partial"
                    self.result_reason = detail
                    self.result_message = self.classify_result_message("partial", detail)
                    self.log(tr("worker.run.text_04e601c3ba", value1=detail))
                else:
                    self.result_status = "success"
                    self.result_reason = tr("worker.run.text_9bb5224ddb")
                    self.result_message = self.classify_result_message("success")
                    self.log(tr("worker.run.text_e22e6220c1"))
            elif fallback_count > 0 or output_delta.get("has_output") or skipped_count > 0:
                detail = self.with_environment_hint(reason_text or tr("worker.run.text_3d7b6e1ccd"))
                self.result_status = "failed"
                self.result_reason = detail
                self.result_message = self.classify_result_message("failed", detail)
                self.log(tr("worker.run.text_5b83797e9c", value1=detail))
            else:
                detail = self.with_environment_hint(reason_text or tr("worker.run.text_23f9494664"))
                self.result_status = "failed"
                self.result_reason = detail
                self.result_message = self.classify_result_message("failed", detail)
                self.log(tr("worker.run.text_5b83797e9c", value1=detail))
            self.log("=" * 40)
            self.report_progress(100, self.result_message)
            self.finished_job.emit()
