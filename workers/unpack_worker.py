import os
import re
import shutil
import struct
import subprocess
import hashlib
import json
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.constants import CREATE_NO_WINDOW, SYSTEM_ENCODING, COMMAND_TIMEOUT_SECONDS
from core.utils import (
    compact_output, unique_path, format_bytes, safe_file_size,
    collect_output_inventory, compare_output_inventory, folder_size,
    create_task_temp_dir, cleanup_task_temp_dir, paths_overlap
)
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

    def __init__(self, winrar_path, file_queue, output_dir, passwords, delete_source, keep_temp, sz_path="", tool_environment_warnings=None, image_key_path=""):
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
        self.password_failure_files = set()
        self.interactive_cancel_files = set()
        self.failure_reason_notes = []
        self.result_status = "failed"
        self.result_message = "解包失败：任务未完成"
        self.result_reason = ""

    def log(self, message):
        self.log_msg.emit(message)

    def report_progress(self, value, message):
        try:
            value = max(0, min(100, int(value)))
        except Exception:
            value = 0
        self.progress_msg.emit(value, str(message or ""))

    def mark_failure_reason(self, detail):
        """记录可明确归因的问题，最终写入任务结果。"""
        detail = str(detail or "").strip()
        if detail and detail not in self.failure_reason_notes:
            self.failure_reason_notes.append(detail)

    def mark_password_failure(self, file_name, detail=""):
        """记录密码相关失败，用于任务汇总给出明确结论。"""
        name = str(file_name or "未知文件")
        self.password_failure_files.add(name)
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
        name = str(file_name or "未知文件")
        self.interactive_cancel_files.add(name)
        if detail:
            note = f"{name}：{detail}"
            if note not in self.failure_reason_notes:
                self.failure_reason_notes.append(note)

    def mark_image_key_failure(self, file_name, detail=""):
        name = str(file_name or "未知文件")
        note = f"{name}：{detail or '图片密钥缺失或未通过'}"
        if note not in self.failure_reason_notes:
            self.failure_reason_notes.append(note)

    @staticmethod
    def onion_key_mode_label(mode):
        labels = {
            "password": "密码",
            "builtin": "无用户密码",
            "image": "图片密钥",
            "image+password": "图片密钥 + 密码",
        }
        return labels.get(str(mode or ""), str(mode or "未知"))

    def clear_transient_extraction_failure(self, file_name):
        """撤销同一文件后续已成功修复提取时留下的前置失败记录。"""
        name = str(file_name or "").strip()
        if not name:
            return
        self.password_failure_files.discard(name)
        self.interactive_cancel_files.discard(name)
        self.failure_reason_notes = [
            note for note in self.failure_reason_notes
            if not str(note).startswith(f"{name}：")
        ]

    def snapshot_failure_state(self):
        return (
            set(self.password_failure_files),
            set(self.interactive_cancel_files),
            list(self.failure_reason_notes),
        )

    def restore_failure_state(self, state):
        try:
            password_files, cancel_files, notes = state
        except Exception:
            return
        self.password_failure_files = set(password_files)
        self.interactive_cancel_files = set(cancel_files)
        self.failure_reason_notes = list(notes)

    def summarize_failure_reasons(self):
        reasons = []
        if self.password_failure_files:
            shown = sorted(self.password_failure_files)[:5]
            suffix = " 等" if len(self.password_failure_files) > 5 else ""
            reasons.append("密码错误或密码候选均未通过：" + "、".join(shown) + suffix)
        if self.interactive_cancel_files:
            shown = sorted(self.interactive_cancel_files)[:5]
            suffix = " 等" if len(self.interactive_cancel_files) > 5 else ""
            reasons.append("用户取消或未完成 WinRAR 密码输入：" + "、".join(shown) + suffix)
        for note in self.failure_reason_notes[:5]:
            if note and not any(note in reason for reason in reasons):
                reasons.append(note)
        return reasons

    def with_environment_hint(self, detail):
        """失败或部分完成时追加压缩工具版本风险提示。"""
        detail = str(detail or "").strip()
        if not self.tool_environment_warnings:
            return detail
        hint = "；".join(self.tool_environment_warnings[:3])
        if not hint:
            return detail
        if hint in detail:
            return detail
        return f"{detail}；环境提示：{hint}" if detail else f"环境提示：{hint}"

    def classify_result_message(self, status, reason_text=""):
        """给主界面按钮使用的短结果文本。

        注意优先级：
        - WinRAR 返回码 3、密码不正确、解密失败、CRC/校验失败，都应显示“密码错误”；
        - 只有没有明确密码错误信号时，才把交互式无输出归为“密码输入取消/未完成”。
        """
        if status == "success":
            return "解包完成：已检测到输出"
        if status == "partial":
            return "部分完成：请查看日志"

        text = str(reason_text or "")
        password_error_keywords = (
            "密码错误",
            "密码不正确",
            "不正确",
            "解密失败",
            "未完成解密",
            "CRC",
            "校验失败",
            "返回码 3",
            "返回码3",
            "Wrong password",
            "Data Error",
        )
        if any(keyword in text for keyword in password_error_keywords):
            return "解包失败：密码错误"
        if "取消" in text or "未完成" in text or "交互式" in text:
            return "解包未完成：密码输入取消"
        if "密码" in text:
            return "解包失败：密码错误"
        if "Onion" in text:
            return "解包失败：Onion 包无法解封"
        if "分卷" in text or "首卷" in text or "不连续" in text:
            return "解包失败：分卷不完整"
        if "源文件不存在" in text:
            return "解包失败：源文件不存在"
        if "超时" in text:
            return "解包失败：命令超时"
        if "异常" in text:
            return "解包失败：任务异常"
        if "输出" in text or "新增" in text:
            return "解包失败：无有效输出"
        return "解包失败：请查看日志"

    def run_command_capture(self, cmd_list, timeout=COMMAND_TIMEOUT_SECONDS):
        """执行外部命令并返回返回码和合并输出。

        说明：解包时如果用户没有提供密码本，命令不会附加 -p-，WinRAR 在遇到加密压缩包时
        可以自行弹出密码输入窗口。这里仍然使用 WinRAR.exe 本身，CREATE_NO_WINDOW 只隐藏控制台，
        不会阻止 WinRAR 的图形密码窗口。
        """
        try:
            result = subprocess.run(
                cmd_list,
                capture_output=True,
                text=True,
                encoding=SYSTEM_ENCODING,
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=timeout
            )
            if result.returncode not in (0, 1):
                output = compact_output(result.stderr or result.stdout)
                if output:
                    self.log(f"  [命令] 返回码 {result.returncode}：{output}")
            return result.returncode, (result.stderr or "") + "\n" + (result.stdout or "")
        except subprocess.TimeoutExpired:
            tool_name = Path(cmd_list[0]).name if cmd_list else "外部命令"
            self.log(f"  [错误] 外部命令超时，已终止当前步骤：{tool_name}")
            self.mark_failure_reason(f"外部命令超时：{tool_name}")
            return -9, "命令超时"
        except Exception as e:
            tool_name = Path(cmd_list[0]).name if cmd_list else "外部命令"
            self.log(f"  [错误] 外部命令执行异常：{e}")
            self.mark_failure_reason(f"外部命令执行异常：{tool_name} | {e}")
            return -1, str(e)

    def run_command(self, cmd_list, timeout=COMMAND_TIMEOUT_SECONDS):
        code, _output = self.run_command_capture(cmd_list, timeout=timeout)
        return code

    def command_output_has_password_error(self, output):
        text = str(output or "")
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
        return any(keyword.lower() in text.lower() for keyword in password_error_keywords)

    def extraction_delta_has_files(self, delta):
        """Password validation needs real file output; directory entries alone are not enough."""
        try:
            return int(delta.get("file_count", 0) or 0) > 0
        except Exception:
            return False

    def try_extract_with_passwords(self, file_path, out_dir):
        file_name = Path(file_path).name
        success_codes = (0, 1)
        password_related_codes = {3, 11}
        can_use_winrar = bool(self.winrar_path)
        base_cmd = [self.winrar_path, "x", "-y", "-kb"] if can_use_winrar else []

        if not self.passwords:
            # 关键行为：不提供密码本时，不添加 -p-，让 WinRAR 在需要密码时弹出输入窗口。
            if can_use_winrar:
                self.log(f"  [密码] 未提供密码本；如 {file_name} 需要密码，将由 WinRAR 弹出密码输入窗口。")
                before_inventory = collect_output_inventory(Path(out_dir))
                cmd = base_cmd + [str(file_path), str(out_dir) + os.sep]
                code = self.run_command(cmd)
                after_inventory = collect_output_inventory(Path(out_dir))
                delta = compare_output_inventory(before_inventory, after_inventory)

                if code in success_codes:
                    if delta.get("has_output"):
                        self.log(f"  [验证] WinRAR 交互式流程已结束，并检测到新增输出：{file_name}。")
                        return True, None

                    self.log(f"  [验证] WinRAR 交互式流程已结束，但未检测到新增输出：{file_name}。")
                    self.log("  [兜底] 尝试使用 7-Zip 再提取一次。")
                    if self.try_extract_with_7z_verified(file_path, out_dir):
                        return True, None
                    self.log("  [取消] 可能关闭了密码输入窗口、点击取消、未完成输入，或 WinRAR 交互式解包被中断。")
                    self.mark_interactive_password_cancel(
                        file_name,
                        "WinRAR 交互式密码输入未完成或被取消，未生成有效输出"
                    )
                    return False, None

                if code in password_related_codes:
                    self.log(f"  [密码] WinRAR 未完成解密或密码不正确：{file_name}（返回码 {code}）。")
                    # 交互式密码窗口中，如果用户输入了错误密码，WinRAR 常见返回码为 3。
                    # 这类情况已经有明确密码错误信号，应归类为“密码错误”，不要归为“用户取消”。
                    if code == 3:
                        self.mark_password_failure(
                            file_name,
                            "WinRAR 交互式密码输入不正确或加密数据校验失败（返回码 3）"
                        )
                    else:
                        self.mark_interactive_password_cancel(
                            file_name,
                            f"WinRAR 返回码 {code}，可能是取消输入、未完成输入或加密流程被中断"
                        )
                else:
                    self.log(f"  [提取] WinRAR 未能提取：{file_name}（返回码 {code}）。")
            else:
                self.log(f"  [兜底] 未检测到 WinRAR，改用 7-Zip 尝试提取：{file_name}。")
            if self.try_extract_with_7z_verified(file_path, out_dir):
                return True, None
            if not can_use_winrar and self.sz_path:
                self.mark_failure_reason(f"7-Zip 未能提取：{file_name}")
            return False, None

        for index, pwd in enumerate(self.passwords, 1):
            should_try_7z = bool(self.sz_path)
            if can_use_winrar:
                cmd = list(base_cmd)
                cmd.append(f"-p{pwd}")
                cmd.extend([str(file_path), str(out_dir) + os.sep])
                before_inventory = collect_output_inventory(Path(out_dir))
                code, output = self.run_command_capture(cmd)
                after_inventory = collect_output_inventory(Path(out_dir))
                delta = compare_output_inventory(before_inventory, after_inventory)
                if code in success_codes and self.extraction_delta_has_files(delta) and not self.command_output_has_password_error(output):
                    self.log(f"  [密码] 密码候选 #{index} 验证通过：{file_name}。")
                    return True, pwd
                if code in success_codes and self.command_output_has_password_error(output):
                    self.log(f"  [密码] 密码候选 #{index} 产生了目录项但文件解密失败：{file_name}（返回码 {code}）。")
                    should_try_7z = False
                elif code in success_codes and not self.extraction_delta_has_files(delta):
                    self.log(f"  [密码] 密码候选 #{index} 未生成有效输出：{file_name}（返回码 {code}）。")
                elif code in password_related_codes:
                    self.log(f"  [密码] 密码候选 #{index} 不正确或 CRC 校验失败：{file_name}（返回码 {code}）。")
                    should_try_7z = False
                else:
                    self.log(f"  [密码] 密码候选 #{index} 未能提取：{file_name}（返回码 {code}）。")
            else:
                self.log(f"  [密码] 未检测到 WinRAR，使用 7-Zip 验证密码候选 #{index}：{file_name}。")
            if should_try_7z and self.try_extract_with_7z_verified(file_path, out_dir, password=pwd):
                self.log(f"  [密码] 7-Zip 密码候选 #{index} 验证通过：{file_name}。")
                return True, pwd
        self.log(f"  [密码] 所有密码候选均未通过：{file_name}。")
        self.mark_password_failure(file_name, f"已尝试 {len(self.passwords)} 个密码候选")
        return False, None

    def find_rebuilt_file(self, dir_path, original_name):
        rebuilt = dir_path / f"rebuilt.{original_name}"
        fixed = dir_path / f"fixed.{original_name}"
        if rebuilt.exists(): return rebuilt
        if fixed.exists(): return fixed
        return None


    def split_volume_info(self, file_path):
        """识别常见分卷压缩包。

        返回 None 表示普通文件；返回字典表示该文件属于一个分卷组。
        重点修复 .7z.001/.7z.002 这类 7-Zip 分卷，避免把附属分卷当作独立任务处理。
        """
        path = Path(file_path)
        name = path.name
        lower_name = name.lower()

        match = re.match(r"^(?P<base>.+\.7z)\.(?P<num>\d{3})$", name, re.IGNORECASE)
        if match:
            base_name = match.group("base")
            num_text = match.group("num")
            return {
                "type": "7z",
                "label": "7-Zip 分卷",
                "base_name": base_name,
                "num": int(num_text),
                "num_text": num_text,
                "first_name": f"{base_name}.001",
                "entry_is_first": int(num_text) == 1,
            }

        match = re.match(r"^(?P<base>.+)\.part(?P<num>\d+)\.rar$", name, re.IGNORECASE)
        if match:
            base_name = match.group("base")
            num_text = match.group("num")
            return {
                "type": "rar_part",
                "label": "RAR 分卷",
                "base_name": base_name,
                "num": int(num_text),
                "num_text": num_text,
                "first_name": f"{base_name}.part1.rar",
                "entry_is_first": int(num_text) == 1,
            }

        match = re.match(r"^(?P<base>.+)\.r(?P<num>\d{2,3})$", name, re.IGNORECASE)
        if match:
            base_name = match.group("base")
            num_text = match.group("num")
            return {
                "type": "rar_old",
                "label": "RAR 老式分卷",
                "base_name": base_name,
                "num": int(num_text) + 2,
                "num_text": num_text,
                "first_name": f"{base_name}.rar",
                "entry_is_first": False,
            }

        match = re.match(r"^(?P<base>.+)\.z(?P<num>\d{2,3})$", name, re.IGNORECASE)
        if match:
            base_name = match.group("base")
            num_text = match.group("num")
            return {
                "type": "zip_split",
                "label": "ZIP 分卷",
                "base_name": base_name,
                "num": int(num_text),
                "num_text": num_text,
                "first_name": f"{base_name}.zip",
                "entry_is_first": False,
            }

        # xxx.rar 如果同目录存在 xxx.r00，视为老式 RAR 分卷首卷。
        if lower_name.endswith(".rar"):
            base_name = name[:-4]
            try:
                if any(re.fullmatch(re.escape(base_name) + r"\.r\d{2,3}", item.name, re.IGNORECASE) for item in path.parent.iterdir()):
                    return {
                        "type": "rar_old",
                        "label": "RAR 老式分卷",
                        "base_name": base_name,
                        "num": 1,
                        "num_text": "rar",
                        "first_name": name,
                        "entry_is_first": True,
                    }
            except Exception:
                pass

        # xxx.zip 如果同目录存在 xxx.z01，视为 ZIP 分卷入口。
        if lower_name.endswith(".zip"):
            base_name = name[:-4]
            try:
                if any(re.fullmatch(re.escape(base_name) + r"\.z\d{2,3}", item.name, re.IGNORECASE) for item in path.parent.iterdir()):
                    return {
                        "type": "zip_split",
                        "label": "ZIP 分卷",
                        "base_name": base_name,
                        "num": 999999,
                        "num_text": "zip",
                        "first_name": name,
                        "entry_is_first": True,
                    }
            except Exception:
                pass
        return None

    def split_group_key(self, path, info):
        return (str(Path(path).parent.resolve(strict=False)).lower(), info["type"], info["base_name"].lower())

    def discover_split_parts(self, first_path, info):
        """发现首卷同目录下的分卷，并检查是否存在明显断号。"""
        first_path = Path(first_path)
        parts = {}
        try:
            siblings = list(first_path.parent.iterdir())
        except Exception as e:
            return [], [f"无法读取分卷所在目录：{e}"]

        for item in siblings:
            if not item.is_file():
                continue
            item_info = self.split_volume_info(item)
            if not item_info:
                continue
            if item_info["type"] != info["type"]:
                continue
            if item_info["base_name"].lower() != info["base_name"].lower():
                continue
            parts[item_info["num"]] = item

        if info["type"] == "zip_split":
            # ZIP 分卷的入口是 .zip，.z01/.z02 是前置分卷。这里不强制要求 z01 必须存在，
            # 只对已经出现的 zXX 检查断号。
            zip_entry = first_path
            if zip_entry.exists():
                parts[999999] = zip_entry
        else:
            parts.setdefault(1, first_path)

        errors = []
        numeric_parts = sorted(n for n in parts if n != 999999)
        if numeric_parts:
            start = 1 if info["type"] != "rar_old" or 1 in numeric_parts else min(numeric_parts)
            max_num = max(numeric_parts)
            missing = [n for n in range(start, max_num + 1) if n not in parts]
            if missing:
                missing_names = []
                for n in missing[:10]:
                    if info["type"] == "7z":
                        missing_names.append(f"{info['base_name']}.{n:03d}")
                    elif info["type"] == "rar_part":
                        missing_names.append(f"{info['base_name']}.part{n}.rar")
                    elif info["type"] == "rar_old":
                        missing_names.append(f"{info['base_name']}.r{n - 2:02d}" if n > 1 else f"{info['base_name']}.rar")
                    elif info["type"] == "zip_split":
                        missing_names.append(f"{info['base_name']}.z{n:02d}")
                errors.append("分卷不连续，缺少：" + "、".join(missing_names))

        return [parts[n] for n in sorted(parts)], errors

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
                self.log(f"[跳过] 源文件不存在：{file_path}")
                self.mark_failure_reason(f"源文件不存在或不可访问：{file_path}")
                continue
            if self.is_koi_zipmod_archive(file_path):
                skipped += 1
                self.log(f"[跳过] 检测到 KK/KKS Mod 包，解包任务不会拆开 zipmod：{file_path.name}")
                continue

            info = self.split_volume_info(file_path)
            if not info:
                key = str(file_path.resolve(strict=False)).lower()
                if key in seen_files:
                    self.log(f"[队列] 重复文件已忽略：{file_path.name}")
                    continue
                seen_files.add(key)
                tasks.append({"kind": "normal", "path": file_path})
                continue

            group_key = self.split_group_key(file_path, info)
            if group_key in seen_groups:
                self.log(f"[分卷] 附属分卷已归并，不单独处理：{file_path.name}")
                continue
            seen_groups.add(group_key)

            first_path = file_path.parent / info["first_name"]
            if not first_path.exists():
                skipped += 1
                self.log(f"[分卷] 检测到非首卷文件：{file_path.name}")
                self.log(f"[失败] 缺少首卷 {info['first_name']}，无法解包该分卷组。")
                self.mark_failure_reason(f"分卷缺少首卷：{info['first_name']}（由 {file_path.name} 触发）")
                continue

            first_info = self.split_volume_info(first_path) or dict(info)
            first_info["entry_is_first"] = True
            parts, errors = self.discover_split_parts(first_path, first_info)
            if errors:
                skipped += 1
                self.log(f"[分卷] 检测到 {first_info['label']}：{first_info['base_name']}")
                for error in errors:
                    self.log(f"[失败] {error}")
                    self.mark_failure_reason(f"{first_info['base_name']}：{error}")
                continue

            queued_non_first = file_path != first_path
            if queued_non_first:
                self.log(f"[分卷] 已从附属分卷定位到首卷：{file_path.name} -> {first_path.name}")
            self.log(f"[分卷] 检测到 {first_info['label']}：{first_info['base_name']}，入口：{first_path.name}，已发现分卷 {len(parts)} 个。")
            tasks.append({"kind": "volume", "path": first_path, "info": first_info, "parts": parts})

        if raw_count != len(tasks):
            self.log(f"[队列] 原始输入 {raw_count} 个，归并/校验后生成 {len(tasks)} 个实际任务，跳过 {skipped} 个。")
        return tasks, skipped

    def run_7z_extract(self, file_path, out_dir, password=None):
        if not self.sz_path:
            self.mark_failure_reason("未找到 7-Zip，无法使用 7-Zip 提取该分卷/ZIP 分卷")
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
        after_inventory = collect_output_inventory(Path(out_dir))
        delta = compare_output_inventory(before_inventory, after_inventory)
        if code in (0, 1) and self.extraction_delta_has_files(delta) and not self.command_output_has_password_error(output):
            self.log(f"  [兜底] 7-Zip 已成功提取：{file_name}。")
            return True
        if code in (0, 1) and self.command_output_has_password_error(output):
            self.log(f"  [兜底] 7-Zip 解密失败或密码不正确：{file_name}。")
        elif code in (0, 1):
            self.log(f"  [兜底] 7-Zip 未生成有效输出：{file_name}。")
        else:
            self.log(f"  [兜底] 7-Zip 未能提取：{file_name}（返回码 {code}）。")
        return False

    def try_extract_split_archive(self, file_path, out_dir, info):
        """对真实分卷压缩包执行直接提取，不走伪装壳复制 ZIP / 修复流程。"""
        file_name = Path(file_path).name

        # 没有密码本时优先使用 WinRAR，以保留 GUI 密码弹窗行为。
        if not self.passwords:
            self.log(f"  [密码] 未提供密码本；如 {file_name} 需要密码，将由 WinRAR 弹出密码输入窗口。")
            success, _ = self.try_extract_with_passwords(file_path, out_dir)
            if not success and file_name not in self.password_failure_files:
                self.mark_failure_reason(f"分卷压缩包未能提取：{file_name}")
            return success, None

        # 有密码本时，7-Zip 对 .7z.001 更稳；没有 7-Zip 则回退 WinRAR。
        if self.sz_path and info.get("type") in {"7z", "zip_split"}:
            for index, pwd in enumerate(self.passwords, 1):
                if self.run_7z_extract(file_path, out_dir, password=pwd):
                    self.log(f"  [密码] 密码候选 #{index} 验证通过：{file_name}。")
                    return True, pwd
                self.log(f"  [密码] 密码候选 #{index} 未能提取：{file_name}。")
            self.log(f"  [密码] 所有密码候选均未通过：{file_name}。")
            self.mark_password_failure(file_name, f"分卷压缩包已尝试 {len(self.passwords)} 个密码候选")
            return False, None

        return self.try_extract_with_passwords(file_path, out_dir)

    def iter_signature_offsets(self, file_path, signature, max_hits=20, chunk_size=4 * 1024 * 1024):
        signature = bytes(signature)
        if not signature:
            return
        overlap_size = max(0, len(signature) - 1)
        overlap = b""
        offset = 0
        hits = 0
        try:
            with open(file_path, "rb") as f:
                while hits < max_hits:
                    chunk = f.read(chunk_size)
                    if not chunk:
                        break
                    data = overlap + chunk
                    base_offset = offset - len(overlap)
                    start = 0
                    while hits < max_hits:
                        index = data.find(signature, start)
                        if index < 0:
                            break
                        absolute = base_offset + index
                        if absolute >= 0:
                            hits += 1
                            yield absolute
                        start = index + 1
                    overlap = data[-overlap_size:] if overlap_size else b""
                    offset += len(chunk)
        except Exception as e:
            self.log(f"  [剥离] 扫描内嵌压缩签名失败：{Path(file_path).name} | {e}")

    def decode_zip_name(self, raw_name, flags=0):
        encodings = ["utf-8"] if flags & 0x0800 else ["utf-8", "gbk", "cp936", SYSTEM_ENCODING, "cp437"]
        for encoding in encodings:
            try:
                return raw_name.decode(encoding)
            except Exception:
                continue
        return raw_name.decode("utf-8", errors="replace")

    def parse_zip64_sizes(self, extra, needs_uncompressed, needs_compressed):
        index = 0
        uncompressed_size = None
        compressed_size = None
        while index + 4 <= len(extra):
            header_id, data_size = struct.unpack_from("<HH", extra, index)
            index += 4
            data = extra[index:index + data_size]
            index += data_size
            if header_id != 0x0001:
                continue
            data_index = 0
            if needs_uncompressed and data_index + 8 <= len(data):
                uncompressed_size = struct.unpack_from("<Q", data, data_index)[0]
                data_index += 8
            if needs_compressed and data_index + 8 <= len(data):
                compressed_size = struct.unpack_from("<Q", data, data_index)[0]
            break
        return uncompressed_size, compressed_size

    def parse_zip_local_entry(self, file_path, offset, file_size):
        try:
            with open(file_path, "rb") as f:
                f.seek(offset)
                header = f.read(30)
                if len(header) != 30:
                    return None
                (
                    signature,
                    _version_needed,
                    flags,
                    compression_method,
                    _mod_time,
                    _mod_date,
                    _crc32,
                    compressed_size,
                    uncompressed_size,
                    file_name_length,
                    extra_length,
                ) = struct.unpack("<IHHHHHIIIHH", header)
                if signature != 0x04034B50:
                    return None
                raw_name = f.read(file_name_length)
                extra = f.read(extra_length)
                if len(raw_name) != file_name_length or len(extra) != extra_length:
                    return None
                needs_uncompressed = uncompressed_size == 0xFFFFFFFF
                needs_compressed = compressed_size == 0xFFFFFFFF
                if needs_uncompressed or needs_compressed:
                    zip64_uncompressed, zip64_compressed = self.parse_zip64_sizes(
                        extra,
                        needs_uncompressed,
                        needs_compressed,
                    )
                    if zip64_uncompressed is not None:
                        uncompressed_size = zip64_uncompressed
                    if zip64_compressed is not None:
                        compressed_size = zip64_compressed
                data_start = offset + 30 + file_name_length + extra_length
                if data_start < 0 or data_start > file_size:
                    return None
                if compressed_size in (None, 0, 0xFFFFFFFF):
                    compressed_size = self.infer_stored_zip_entry_size(file_path, offset, data_start, file_size)
                if compressed_size in (None, 0) or data_start + compressed_size > file_size:
                    return None
                name = Path(self.decode_zip_name(raw_name, flags)).name or "embedded_payload"
                return {
                    "offset": offset,
                    "data_start": data_start,
                    "compressed_size": int(compressed_size),
                    "uncompressed_size": int(uncompressed_size) if uncompressed_size != 0xFFFFFFFF else int(compressed_size),
                    "compression_method": compression_method,
                    "name": name,
                }
        except Exception as e:
            self.log(f"  [剥离] 解析 ZIP 本地文件头失败：偏移 {offset} | {e}")
            return None

    def infer_stored_zip_entry_size(self, file_path, zip_start, data_start, file_size):
        """兼容带 data descriptor 的 ZIP：本地头未写大小时，从后续中央目录推断。"""
        central_offset = self.find_zip_central_directory_offset(file_path, zip_start, file_size)
        if central_offset and central_offset > data_start:
            return central_offset - data_start
        return None

    def find_zip_central_directory_offset(self, file_path, zip_start, file_size):
        try:
            with open(file_path, "rb") as f:
                search_size = min(128 * 1024 * 1024, max(0, file_size - zip_start))
                f.seek(file_size - search_size)
                data = f.read(search_size)
            marker = b"PK\x01\x02"
            index = data.find(marker)
            while index >= 0:
                absolute = file_size - search_size + index
                if absolute > zip_start:
                    return absolute
                index = data.find(marker, index + 1)
        except Exception as e:
            self.log(f"  [剥离] 推断 ZIP 中央目录失败：偏移 {zip_start} | {e}")
        return None

    def embedded_payload_target_name(self, entry, payload_head):
        raw_name = Path(entry.get("name") or "embedded_payload").name
        cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", raw_name).strip(" .")
        if not cleaned:
            cleaned = "embedded_payload"
        lower_name = cleaned.lower()
        if self.is_supported_embedded_payload_name(cleaned):
            return cleaned
        if payload_head.startswith(b"7z\xbc\xaf\x27\x1c"):
            return f"{cleaned}.7z"
        if payload_head.startswith(b"Rar!\x1a\x07"):
            return f"{cleaned}.rar"
        if payload_head.startswith(b"PK\x03\x04"):
            return f"{cleaned}.zip"
        return cleaned

    def embedded_split_group_dir(self, source_path, out_dir):
        """Keep disguised split volumes from different source folders separated."""
        source_path = Path(source_path)
        out_dir = Path(out_dir)
        try:
            group_key = str(source_path.parent.resolve(strict=False)).lower()
        except Exception:
            group_key = str(source_path.parent).lower()
        digest = hashlib.sha1(group_key.encode("utf-8", errors="replace")).hexdigest()[:10]
        folder_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", source_path.parent.name or "source").strip(" .")
        if not folder_name:
            folder_name = "source"
        folder_name = folder_name[:48]
        return out_dir / "__embedded_split_groups" / f"{folder_name}_{digest}"

    def is_supported_embedded_payload_name(self, name):
        lower_name = str(name or "").lower()
        if lower_name.endswith((".7z", ".rar", ".zip")):
            return True
        if re.search(r"\.7z\.\d{3}$", lower_name):
            return True
        if re.search(r"\.part\d+\.rar$", lower_name):
            return True
        if re.search(r"\.r\d{2,3}$", lower_name):
            return True
        if re.search(r"\.z\d{2,3}$", lower_name):
            return True
        return False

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
                    self.report_progress(current, progress_label or f"正在切出内嵌压缩包：{target.name}")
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
            self.log(f"  [Onion] 写入分卷索引失败：{restored_path.name} | {e}")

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
            return False, f"Onion 分卷不完整：包 {package_id} 缺少第 {'、'.join(missing[:8])} 卷"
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
            f"  [Onion] 检测到 Onion 专属包：{file_name}"
            f"（包 {package_id}，分卷 {part_index}/{part_count}，密钥模式：{self.onion_key_mode_label(key_mode)}）。"
        )

        if key_mode == "password":
            if not self.passwords:
                self.log("  [Onion] 该包需要 Onion 密码；请在解包密码列表中填写打包时的密码。")
                self.mark_password_failure(file_name, "Onion 包需要密码")
                return False
            for index, pwd in enumerate(self.passwords, 1):
                try:
                    restored, manifest = open_onion_package(file_path, out_dir, password=pwd)
                    self.record_onion_part(restored, footer, manifest)
                    self.log(f"  [Onion] 密码候选 #{index} 验证通过，已还原临时分卷：{restored.name}。")
                    if manifest.get("payload_size") is not None:
                        self.log(f"  [Onion] 还原大小：{format_bytes(manifest.get('payload_size'))}")
                    return True
                except OnionPasswordRequired:
                    self.mark_password_failure(file_name, "Onion 包需要密码")
                    return False
                except OnionDecryptError:
                    self.log(f"  [Onion] 密码候选 #{index} 未通过或包体校验失败：{file_name}。")
                except OnionCryptoUnavailable as e:
                    self.log(f"  [Onion] {e}")
                    self.mark_failure_reason(str(e))
                    return False
                except OnionContainerError as e:
                    self.log(f"  [Onion] 解密失败：{file_name} | {e}")
                    self.mark_failure_reason(f"Onion 包解密失败：{file_name} | {e}")
                    return False
                except Exception as e:
                    self.log(f"  [Onion] 解密异常：{file_name} | {e}")
                    self.mark_failure_reason(f"Onion 包解密异常：{file_name} | {e}")
                    return False
            self.mark_password_failure(file_name, f"Onion 包已尝试 {len(self.passwords)} 个密码候选")
            return False

        if key_mode == "image":
            if not self.image_key_path or not Path(self.image_key_path).is_file():
                self.log("  [Onion] 该包需要图片密钥；请在解包密钥中选择打包时的原始图片文件。")
                self.mark_image_key_failure(file_name, "Onion 包需要图片密钥")
                return False
            try:
                restored, manifest = open_onion_package(file_path, out_dir, image_key_path=self.image_key_path)
                self.record_onion_part(restored, footer, manifest)
                self.log(f"  [Onion] 图片密钥验证通过，已还原临时分卷：{restored.name}。")
                if footer.get("key_fingerprint"):
                    self.log(f"  [Onion] 图片密钥指纹：{footer.get('key_fingerprint')}")
                if manifest.get("payload_size") is not None:
                    self.log(f"  [Onion] 还原大小：{format_bytes(manifest.get('payload_size'))}")
                return True
            except OnionImageKeyRequired:
                self.mark_image_key_failure(file_name, "Onion 包需要图片密钥")
                return False
            except OnionDecryptError:
                self.log(f"  [Onion] 图片密钥未通过或包体校验失败：{file_name}。")
                self.mark_image_key_failure(file_name, "图片密钥未通过或包体校验失败")
                return False
            except OnionCryptoUnavailable as e:
                self.log(f"  [Onion] {e}")
                self.mark_failure_reason(str(e))
                return False
            except OnionContainerError as e:
                self.log(f"  [Onion] 图片密钥解密失败：{file_name} | {e}")
                self.mark_failure_reason(f"Onion 图片密钥解密失败：{file_name} | {e}")
                return False
            except Exception as e:
                self.log(f"  [Onion] 图片密钥解密异常：{file_name} | {e}")
                self.mark_failure_reason(f"Onion 图片密钥解密异常：{file_name} | {e}")
                return False

        if key_mode == "image+password":
            if not self.image_key_path or not Path(self.image_key_path).is_file():
                self.log("  [Onion] 该包需要图片密钥和 Onion 密码；请先选择打包时的原始图片文件。")
                self.mark_image_key_failure(file_name, "Onion 包需要图片密钥")
                return False
            if not self.passwords:
                self.log("  [Onion] 该包需要图片密钥和 Onion 密码；请在密码列表中填写密码。")
                self.mark_password_failure(file_name, "Onion 包需要图片密钥和密码")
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
                    self.log(f"  [Onion] 图片密钥 + 密码候选 #{index} 验证通过，已还原临时分卷：{restored.name}。")
                    if footer.get("key_fingerprint"):
                        self.log(f"  [Onion] 图片密钥指纹：{footer.get('key_fingerprint')}")
                    if manifest.get("payload_size") is not None:
                        self.log(f"  [Onion] 还原大小：{format_bytes(manifest.get('payload_size'))}")
                    return True
                except OnionImageKeyRequired:
                    self.mark_image_key_failure(file_name, "Onion 包需要图片密钥")
                    return False
                except OnionPasswordRequired:
                    self.mark_password_failure(file_name, "Onion 包需要密码")
                    return False
                except OnionDecryptError:
                    self.log(f"  [Onion] 图片密钥 + 密码候选 #{index} 未通过或包体校验失败：{file_name}。")
                except OnionCryptoUnavailable as e:
                    self.log(f"  [Onion] {e}")
                    self.mark_failure_reason(str(e))
                    return False
                except OnionContainerError as e:
                    self.log(f"  [Onion] 图片密钥 + 密码解密失败：{file_name} | {e}")
                    self.mark_failure_reason(f"Onion 图片密钥 + 密码解密失败：{file_name} | {e}")
                    return False
                except Exception as e:
                    self.log(f"  [Onion] 图片密钥 + 密码解密异常：{file_name} | {e}")
                    self.mark_failure_reason(f"Onion 图片密钥 + 密码解密异常：{file_name} | {e}")
                    return False
            self.mark_password_failure(file_name, f"Onion 图片密钥 + 密码已尝试 {len(self.passwords)} 个密码候选")
            return False

        try:
            restored, manifest = open_onion_package(file_path, out_dir, password="")
            self.record_onion_part(restored, footer, manifest)
            self.log(f"  [Onion] 专属封装已打开，已还原临时分卷：{restored.name}。")
            if manifest.get("payload_size") is not None:
                self.log(f"  [Onion] 还原大小：{format_bytes(manifest.get('payload_size'))}")
            return True
        except OnionCryptoUnavailable as e:
            self.log(f"  [Onion] {e}")
            self.mark_failure_reason(str(e))
        except OnionContainerError as e:
            self.log(f"  [Onion] 专属封装打开失败：{file_name} | {e}")
            self.mark_failure_reason(f"Onion 专属封装打开失败：{file_name} | {e}")
        except Exception as e:
            self.log(f"  [Onion] 专属封装处理异常：{file_name} | {e}")
            self.mark_failure_reason(f"Onion 专属封装处理异常：{file_name} | {e}")
        return False

    def try_extract_embedded_zip_payload(self, file_path, out_dir, source_failure_name=""):
        file_path = Path(file_path)
        out_dir = Path(out_dir)
        try:
            file_size = file_path.stat().st_size
        except Exception as e:
            self.log(f"  [剥离] 无法读取源文件大小，跳过伪装壳剥离：{file_path.name} | {e}")
            return False

        self.log("  [剥离] 尝试定位媒体伪装壳内的 ZIP 本地文件头。")
        checked_entries = 0
        for offset in self.iter_signature_offsets(file_path, b"PK\x03\x04", max_hits=40):
            entry = self.parse_zip_local_entry(file_path, offset, file_size)
            if not entry:
                continue
            checked_entries += 1
            if entry["compression_method"] != 0:
                self.log(f"  [剥离] 跳过非存储 ZIP 条目：{entry['name']}（method={entry['compression_method']}）")
                continue
            try:
                with file_path.open("rb") as f:
                    f.seek(entry["data_start"])
                    payload_head = f.read(8)
            except Exception as e:
                self.log(f"  [剥离] 读取内嵌条目头失败：{entry['name']} | {e}")
                continue
            supported_name = self.is_supported_embedded_payload_name(entry["name"])
            if not (
                payload_head.startswith(b"7z\xbc\xaf\x27\x1c")
                or payload_head.startswith(b"Rar!\x1a\x07")
                or payload_head.startswith(b"PK\x03\x04")
                or supported_name
            ):
                self.log(f"  [剥离] 跳过非压缩数据条目：{entry['name']}")
                continue

            target_name = self.embedded_payload_target_name(entry, payload_head)
            target_dir = out_dir
            if self.split_volume_info(Path(target_name)):
                target_dir = self.embedded_split_group_dir(file_path, out_dir)
            candidate = unique_path(target_dir / target_name)
            self.log(
                f"  [剥离] 发现内嵌压缩数据：{entry['name']} | "
                f"偏移 {entry['data_start']} | 大小 {format_bytes(entry['compressed_size'])}"
            )
            try:
                if not self.copy_file_range(
                    file_path,
                    candidate,
                    entry["data_start"],
                    entry["compressed_size"],
                    progress_start=15,
                    progress_end=48,
                    progress_label=f"正在切出内嵌压缩包：{candidate.name}",
                ):
                    self.log(f"  [剥离] 候选包切出不完整，跳过：{candidate.name}")
                    continue
                self.log(f"  [剥离] 已切出候选压缩包：{candidate.name}")
                if self.split_volume_info(candidate):
                    self.clear_transient_extraction_failure(source_failure_name)
                    self.log(f"  [剥离] 已切出分卷片段，稍后由深度扫描统一处理：{candidate.name}")
                    return True
                if self.extract_embedded_payload_candidate(candidate, out_dir):
                    self.clear_transient_extraction_failure(source_failure_name)
                    self.clear_transient_extraction_failure(candidate.name)
                    try:
                        candidate.unlink(missing_ok=True)
                    except Exception as e:
                        self.log(f"  [警告] 清理剥离候选包失败：{candidate.name} | {e}")
                    self.log("  [成功] 媒体伪装壳剥离提取成功，后续进入深度扫描。")
                    return True
                self.clear_transient_extraction_failure(candidate.name)
                self.log(f"  [剥离] 候选压缩包未能提取：{candidate.name}")
                try:
                    candidate.unlink(missing_ok=True)
                except Exception as e:
                    self.log(f"  [警告] 清理失败的剥离候选包失败：{candidate.name} | {e}")
            except Exception as e:
                self.log(f"  [剥离] 候选压缩包处理异常：{candidate.name} | {e}")
                self.clear_transient_extraction_failure(candidate.name)
                try:
                    candidate.unlink(missing_ok=True)
                except Exception:
                    pass

        if checked_entries == 0:
            self.log("  [剥离] 未找到可解析的 ZIP 本地文件头。")
        else:
            self.log(f"  [剥离] 已检查 {checked_entries} 个 ZIP 本地条目，未提取成功。")
        return False

    def should_try_embedded_payload_first(self, file_path):
        media_exts = {'.jpg', '.jpeg', '.png', '.gif', '.mp4', '.mp3', '.wav', '.bmp', '.avi'}
        return Path(file_path).suffix.lower() in media_exts

    def might_be_archive(self, filepath):
        try:
            if filepath.stat().st_size < 100:
                return False
            with open(filepath, 'rb') as f:
                head = f.read(1024 * 512)
                if b'PK\x03\x04' in head or b'Rar!\x1a\x07' in head or b'7z\xbc\xaf\x27\x1c' in head:
                    return True

                f.seek(0, 2)
                size = f.tell()
                if size > 1024 * 512:
                    f.seek(size - 1024 * 512)
                    tail = f.read()
                    if b'PK\x03\x04' in tail or b'PK\x05\x06' in tail or b'Rar!\x1a\x07' in tail or b'7z\xbc\xaf\x27\x1c' in tail:
                        return True
        except Exception as e:
            self.log(f"  [警告] 文件探测失败，已跳过：{filepath.name} | {e}")
        return False

    def archive_signature_extension(self, filepath):
        try:
            with open(filepath, "rb") as handle:
                head = handle.read(8)
        except Exception as e:
            self.log(f"  [警告] 文件头识别失败，已跳过：{Path(filepath).name} | {e}")
            return ""
        if head.startswith(b"PK\x03\x04"):
            return ".zip"
        if head.startswith(b"Rar!\x1a\x07"):
            return ".rar"
        if head.startswith(b"7z\xbc\xaf\x27\x1c"):
            return ".7z"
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
            self.log(f"    [无后缀] 暂存输出已归并：{dest.name}")
        return moved_count

    def finish_successful_extensionless_extraction(self, file_path, staging_dir, out_dir):
        file_path = Path(file_path)
        try:
            file_path.unlink(missing_ok=True)
        except Exception as e:
            self.log(f"    [警告] 删除无后缀压缩壳失败：{file_path.name} | {e}")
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
                raise RuntimeError(f"复制校验失败：{source.name}")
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
                self.log(f"    [无后缀] 已创建带后缀探测入口：{probe_path.name}")
            except Exception as e:
                self.log(f"    [无后缀] 无法创建带后缀探测入口，已跳过扩展名回退：{file_path.name} | {e}")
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
                                self.log(f"    [无后缀] 7-Zip 密码候选 #{index} 验证通过：{file_path.name}。")
                                return True, pwd
                            self.log(f"    [无后缀] 7-Zip 密码候选 #{index} 未能提取：{file_path.name}。")
                    elif self.run_7z_extract(probe_path, staging_dir):
                        self.finish_successful_extensionless_extraction(file_path, staging_dir, out_dir)
                        self.log(f"    [无后缀] 7-Zip 已提取：{file_path.name}。")
                        return True, None

                return False, None
            finally:
                try:
                    probe_path.unlink(missing_ok=True)
                except Exception as e:
                    self.log(f"    [警告] 清理无后缀探测入口失败：{probe_path.name} | {e}")
        finally:
            try:
                shutil.rmtree(staging_dir, ignore_errors=True)
            except Exception as e:
                self.log(f"    [警告] 清理无后缀暂存目录失败：{staging_dir.name} | {e}")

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
            self.log(f"  [分卷] 归拢分卷前扫描失败：{e}")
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
                    self.log(f"  [分卷] 检测到多个同名首卷，保持隔离：{base_name}")
                continue

            first_path, _first_info = first_entries[0]
            target_dir = first_path.parent
            for path, info in sorted(entries, key=lambda item: int(item[1].get("num", 0) or 0)):
                if path.parent == target_dir:
                    continue
                target = target_dir / path.name
                if target.exists():
                    self.log(f"  [分卷] 归拢跳过，目标已存在：{target.name}")
                    continue
                try:
                    shutil.move(str(path), str(target))
                    moved_count += 1
                    self.log(f"  [分卷] 已归拢附属分卷：{path.name} -> {target_dir}")
                except Exception as e:
                    self.log(f"  [分卷] 归拢附属分卷失败：{path.name} | {e}")
        return moved_count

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
        self.report_progress(82, "正在扫描内层压缩结构")
        self.log("[阶段] 深度扫描内层压缩结构")
        self.log(f"  扫描目录：{temp_dir}")
        self.log("  支持目标：Onion 专属包 / .001 / .7z / .rar / .zip / 媒体伪装壳")
        moved_split_parts = self.consolidate_split_groups(temp_dir)
        if moved_split_parts:
            self.log(f"  [分卷] 深扫前已归拢散落分卷 {moved_split_parts} 个。")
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
            self.log(f"  [扫描] 第 {loop_count}/15 轮开始。")

            for file_path in sorted(temp_dir.rglob("*")):
                if not file_path.is_file():
                    continue
                filepath_str = str(file_path)
                if filepath_str in scanned_shells:
                    continue
                onion_result = self.try_extract_onion_package(file_path, temp_dir)
                if onion_result is None:
                    continue
                if onion_result:
                    archive_hits += 1
                    round_hits += 1
                    self.log(f"    [成功] Onion 专属包已解封：{file_path.name}")
                    try:
                        file_path.unlink(missing_ok=True)
                    except Exception as e:
                        self.log(f"    [警告] 删除已解封 Onion 壳失败：{file_path.name} | {e}")
                    has_more_layers = True
                else:
                    scanned_shells.add(filepath_str)
                    self.log(f"    [未提取] Onion 专属包无法解封：{file_path.name}")

            for ext in ['.001', '.7z', '.rar', '.zip']:
                for file_path in sorted(temp_dir.rglob(f"*{ext}")):
                    if not file_path.exists():
                        continue
                    filepath_str = str(file_path)
                    if filepath_str in scanned_shells:
                        continue

                    if ext == ".zip" and self.is_koi_zipmod_archive(file_path):
                        scanned_shells.add(filepath_str)
                        self.log(f"    [跳过] 检测到 KK/KKS Mod zip，作为成品保留：{file_path.name}")
                        continue

                    complete, incomplete_note = self.onion_payload_group_complete(file_path)
                    if not complete:
                        scanned_shells.add(filepath_str)
                        self.log(f"    [等待] {incomplete_note}，暂不尝试提取：{file_path.name}")
                        self.mark_failure_reason(incomplete_note)
                        continue

                    self.log(f"    发现候选压缩壳：{file_path.name}")
                    split_info = self.split_volume_info(file_path)
                    failure_state = self.snapshot_failure_state()
                    if split_info:
                        success, _ = self.try_extract_split_archive(file_path, temp_dir, split_info)
                    else:
                        success, _ = self.try_extract_with_passwords(file_path, temp_dir)
                    if not success:
                        self.restore_failure_state(failure_state)
                    if success:
                        archive_hits += 1
                        round_hits += 1
                        self.log(f"    [成功] 内层压缩包已提取：{file_path.name}")
                        try:
                            file_path.unlink(missing_ok=True)
                        except Exception as e:
                            self.log(f"    [警告] 删除已提取壳失败：{file_path.name} | {e}")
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
                                        self.log(f"    [警告] 删除 .001 附属分卷失败：{part.name} | {e}")
                            if removed_parts:
                                self.log(f"    [清理] 已移除 .001 附属分卷 {removed_parts} 个。")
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
                                        self.log(f"    [警告] 删除 RAR 附属分卷失败：{part.name} | {e}")
                                if removed_parts:
                                    self.log(f"    [清理] 已移除 RAR 附属分卷 {removed_parts} 个。")
                    else:
                        scanned_shells.add(filepath_str)
                        self.log(f"    [未提取] 候选压缩壳无法提取或密码不匹配：{file_path.name}")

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
                    self.log(f"    [跳过] 检测到无后缀 KK/KKS Mod 包，作为成品保留：{file_path.name}")
                    continue

                self.log(
                    f"    发现无后缀压缩壳：{file_path.name}"
                    f"（识别为 {probe_extension.lstrip('.').upper()}）"
                )
                failure_state = self.snapshot_failure_state()
                success, _ = self.try_extract_extensionless_archive(file_path, temp_dir, probe_extension)
                if not success:
                    self.restore_failure_state(failure_state)
                if success:
                    archive_hits += 1
                    round_hits += 1
                    self.log(f"    [成功] 无后缀压缩壳已提取：{file_path.name}")
                    try:
                        if file_path.is_file():
                            file_path.unlink(missing_ok=True)
                    except Exception as e:
                        self.log(f"    [警告] 删除无后缀压缩壳失败：{file_path.name} | {e}")
                    has_more_layers = True
                else:
                    scanned_shells.add(filepath_str)
                    self.mark_failure_reason(f"无后缀内层压缩包未能提取：{file_path.name}")
                    self.log(f"    [未提取] 无后缀压缩壳无法提取或密码不匹配：{file_path.name}")

            for file_path in sorted(temp_dir.rglob("*")):
                if not file_path.is_file():
                    continue
                filepath_str = str(file_path)
                if filepath_str in scanned_shells:
                    continue
                ext = file_path.suffix.lower()
                if ext not in media_exts or not self.might_be_archive(file_path):
                    scanned_shells.add(filepath_str)
                    continue

                self.log(f"    发现疑似媒体伪装壳：{file_path.name}")
                test_zip = file_path.with_name(file_path.name + "_test.zip")
                try:
                    shutil.copy2(file_path, test_zip)
                    failure_state = self.snapshot_failure_state()
                    success, _ = self.try_extract_with_passwords(test_zip, temp_dir)
                    if not success:
                        self.restore_failure_state(failure_state)
                    test_zip.unlink(missing_ok=True)
                    if success:
                        hidden_media_hits += 1
                        round_hits += 1
                        self.log(f"    [成功] 媒体伪装壳已提取：{file_path.name}")
                        try:
                            file_path.unlink(missing_ok=True)
                        except Exception as e:
                            self.log(f"    [警告] 删除媒体壳失败：{file_path.name} | {e}")
                        has_more_layers = True
                    else:
                        scanned_shells.add(filepath_str)
                        self.log(f"    [未提取] 媒体壳测试未通过：{file_path.name}")
                except Exception as e:
                    scanned_shells.add(filepath_str)
                    self.log(f"    [警告] 媒体壳测试失败，已跳过：{file_path.name} | {e}")

            if round_hits == 0:
                self.log(f"  [扫描] 第 {loop_count} 轮未发现可继续提取的内层结构。")

        if loop_count >= 15 and has_more_layers:
            self.log("  [警告] 已达到 15 轮扫描上限，可能仍存在更深层结构。")

        for index_file in sorted(temp_dir.rglob("__onion_package_index.json")):
            try:
                index_file.unlink(missing_ok=True)
            except Exception:
                pass

        for dir_path in sorted((p for p in temp_dir.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
            try:
                if dir_path != temp_dir and not any(dir_path.iterdir()):
                    dir_path.rmdir()
            except Exception:
                pass

        self.log("[阶段] 整理输出文件")
        self.report_progress(92, "正在整理输出文件")
        for item in temp_dir.iterdir():
            dest = unique_path(final_dir / item.name)
            try:
                self.move_output_item(item, dest)
                moved_count += 1
                self.log(f"  输出：{dest.name}")
            except Exception as e:
                self.log(f"  [警告] 移动结果失败：{item.name} -> {dest} | {e}")
                self.mark_failure_reason(f"整理输出失败：{item.name} | {e}")
        self.log(f"[统计] 深度扫描：普通压缩壳 {archive_hits} 个，媒体伪装壳 {hidden_media_hits} 个，整理输出项目 {moved_count} 个。")

    def run(self):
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

        try:
            self.report_progress(0, "正在准备解包任务")
            temp_task_dir = create_task_temp_dir("unpack")
            temp_dir = temp_task_dir / "temp_extract"
            temp_repair_dir = temp_task_dir / "repaired_temp"
            final_dir = Path(self.output_dir)
            if paths_overlap(temp_task_dir, final_dir):
                raise RuntimeError("输出目录不能与临时目录重叠，请选择普通输出目录。")
            raw_total_files = len(self.file_queue)
            password_mode = f"自动密码本（{len(self.passwords)} 个候选）" if self.passwords else "WinRAR 交互输入（未提供密码本）"

            final_dir.mkdir(parents=True, exist_ok=True)
            output_before = collect_output_inventory(final_dir)

            self.log("\n========== 解包任务开始 ==========")
            self.log(f"任务类型：自动解包 / 自动提取")
            self.log(f"解包引擎：WinRAR")
            self.log(f"任务队列：{raw_total_files} 个原始输入")
            self.log(f"密码模式：{password_mode}")
            self.log(f"输出目录：{final_dir}")
            self.log(f"任务临时目录：{temp_task_dir}")
            self.log(f"临时目录：{temp_dir}")
            self.log(f"修复目录：{temp_repair_dir}")
            self.log(f"源文件策略：{'成功后删除源文件' if self.delete_source else '保留源文件'}")
            self.log(f"临时文件策略：{'保留' if self.keep_temp else '任务结束后清理'}")

            for d in [temp_dir, temp_repair_dir]:
                d.mkdir(parents=True, exist_ok=True)
            self.log("[准备] 工作目录已就绪。")

            tasks, pre_skipped = self.prepare_file_tasks()
            skipped_count += pre_skipped
            total_files = len(tasks)

            for index, task in enumerate(tasks, 1):
                file_path = Path(task["path"])
                file_progress_base = 5 + int(((index - 1) / max(1, total_files)) * 75)
                file_progress_done = 5 + int((index / max(1, total_files)) * 75)
                self.report_progress(file_progress_base, f"正在处理 [{index}/{total_files}] {file_path.name}")

                processed_count += 1
                if task.get("kind") == "volume":
                    info = task.get("info", {})
                    parts = task.get("parts", [])
                    self.log(f"\n[分卷] [{index}/{total_files}] {file_path.name}")
                    self.log(f"  类型：{info.get('label', '分卷压缩包')}")
                    self.log(f"  入口文件：{file_path}")
                    self.log(f"  已发现分卷：{len(parts)} 个")
                    if parts:
                        self.log("  分卷列表：" + "、".join(part.name for part in parts[:8]) + (" ..." if len(parts) > 8 else ""))
                    self.log("  [提取] 分卷压缩包将直接从首卷提取，不进入 ZIP 伪装修复流程。")
                    self.report_progress(file_progress_base + 5, f"正在提取分卷 [{index}/{total_files}] {file_path.name}")
                    success, _ = self.try_extract_split_archive(file_path, temp_dir, info)
                    if success:
                        volume_success_count += 1
                        self.log("  [成功] 分卷压缩包已提取，后续进入深度扫描。")
                        if self.delete_source:
                            removed_parts = 0
                            for part in parts:
                                try:
                                    part.unlink(missing_ok=True)
                                    removed_parts += 1
                                except Exception as e:
                                    self.log(f"  [警告] 删除分卷失败：{part.name} | {e}")
                            self.log(f"  [清理] 已删除源分卷 {removed_parts} 个。")
                        else:
                            self.log("  [保留] 源分卷未删除。")
                    else:
                        fallback_count += 1
                        self.log("  [失败] 分卷压缩包未能提取。未复制失败分卷到输出目录。")
                    continue

                self.log(f"\n[文件] [{index}/{total_files}] {file_path.name}")
                self.log(f"  原始大小：{format_bytes(safe_file_size(file_path))}")
                self.log(f"  原始路径：{file_path}")

                onion_result = self.try_extract_onion_package(file_path, temp_dir)
                if onion_result is not None:
                    if onion_result:
                        onion_success_count += 1
                        self.log("  [成功] Onion 专属包已解封，后续进入深度扫描。")
                        if self.delete_source:
                            try:
                                file_path.unlink(missing_ok=True)
                                self.log("  [清理] 源文件已删除。")
                            except Exception as e:
                                self.log(f"  [警告] 删除源文件失败：{e}")
                        else:
                            self.log("  [保留] 源文件未删除。")
                        self.report_progress(file_progress_done, f"已完成 [{index}/{total_files}] {file_path.name}")
                    else:
                        fallback_count += 1
                        self.log("  [失败] Onion 专属包未能解封。")
                        self.report_progress(file_progress_done, f"已处理 [{index}/{total_files}] {file_path.name}")
                    continue

                if self.should_try_embedded_payload_first(file_path):
                    self.log("  [剥离] 媒体伪装格式优先尝试直切内嵌压缩数据。")
                    self.report_progress(file_progress_base + 4, f"正在剥离媒体伪装壳 [{index}/{total_files}] {file_path.name}")
                    if self.try_extract_embedded_zip_payload(file_path, temp_dir):
                        embedded_success_count += 1
                        if self.delete_source:
                            try:
                                file_path.unlink(missing_ok=True)
                                self.log("  [清理] 源文件已删除。")
                            except Exception as e:
                                self.log(f"  [警告] 删除源文件失败：{e}")
                        else:
                            self.log("  [保留] 源文件未删除。")
                        self.report_progress(file_progress_done, f"已完成 [{index}/{total_files}] {file_path.name}")
                        continue
                    self.log("  [剥离] 直切未成功，回退到标准解包流程。")

                temp_zip_path = temp_dir / (file_path.stem + ".zip")

                try:
                    shutil.copy2(file_path, temp_zip_path)
                    self.log(f"  [准备] 已创建临时 ZIP 副本：{temp_zip_path.name}")
                except Exception as e:
                    fallback_count += 1
                    self.log(f"  [失败] 无法复制到临时目录，已跳过：{e}")
                    self.mark_failure_reason(f"无法复制源文件到临时目录：{file_path.name} | {e}")
                    continue

                self.log("  [提取] 尝试标准提取。")
                self.report_progress(file_progress_base + 8, f"正在标准提取 [{index}/{total_files}] {file_path.name}")
                success, _ = self.try_extract_with_passwords(temp_zip_path, temp_dir)
                if success:
                    standard_success_count += 1
                    self.log("  [成功] 外层结构已提取，后续进入深度扫描。")
                    try:
                        temp_zip_path.unlink(missing_ok=True)
                    except Exception as e:
                        self.log(f"  [警告] 清理临时 ZIP 副本失败：{e}")
                    if self.delete_source:
                        try:
                            file_path.unlink(missing_ok=True)
                            self.log("  [清理] 源文件已删除。")
                        except Exception as e:
                            self.log(f"  [警告] 删除源文件失败：{e}")
                    else:
                        self.log("  [保留] 源文件未删除。")
                    self.report_progress(file_progress_done, f"已完成 [{index}/{total_files}] {file_path.name}")
                else:
                    self.log("  [警告] 标准提取失败，尝试媒体伪装壳剥离。")
                    self.report_progress(file_progress_base + 18, f"正在剥离媒体伪装壳 [{index}/{total_files}] {file_path.name}")
                    if self.try_extract_embedded_zip_payload(file_path, temp_dir, temp_zip_path.name):
                        embedded_success_count += 1
                        try:
                            temp_zip_path.unlink(missing_ok=True)
                        except Exception as e:
                            self.log(f"  [警告] 清理失败的临时 ZIP 副本失败：{e}")
                        if self.delete_source:
                            try:
                                file_path.unlink(missing_ok=True)
                                self.log("  [清理] 源文件已删除。")
                            except Exception as e:
                                self.log(f"  [警告] 删除源文件失败：{e}")
                        else:
                            self.log("  [保留] 源文件未删除。")
                        self.report_progress(file_progress_done, f"已完成 [{index}/{total_files}] {file_path.name}")
                        continue

                    self.log("  [警告] 媒体伪装壳剥离未成功，进入 WinRAR 修复流程。")
                    self.report_progress(file_progress_base + 28, f"正在修复提取 [{index}/{total_files}] {file_path.name}")
                    try:
                        temp_zip_path.unlink(missing_ok=True)
                    except Exception as e:
                        self.log(f"  [警告] 清理失败的临时 ZIP 副本失败：{e}")

                    temp_target_zip = temp_repair_dir / (file_path.stem + "_temp.zip")
                    try:
                        shutil.copy2(file_path, temp_target_zip)
                        self.log(f"  [修复] 尝试按 ZIP 修复：{temp_target_zip.name}")
                    except Exception as e:
                        fallback_count += 1
                        self.log(f"  [失败] 无法创建 ZIP 修复副本，已跳过：{e}")
                        self.mark_failure_reason(f"无法创建 ZIP 修复副本：{file_path.name} | {e}")
                        continue

                    self.run_command([self.winrar_path, "r", str(temp_target_zip), str(temp_repair_dir) + os.sep])
                    repaired_target = self.find_rebuilt_file(temp_repair_dir, temp_target_zip.name)

                    if not repaired_target:
                        self.log("  [修复] ZIP 修复未生成可用产物，改按 RAR 修复。")
                        temp_target_rar = temp_repair_dir / (file_path.stem + "_temp.rar")
                        try:
                            shutil.copy2(file_path, temp_target_rar)
                            self.run_command([self.winrar_path, "r", str(temp_target_rar), str(temp_repair_dir) + os.sep])
                            repaired_target = self.find_rebuilt_file(temp_repair_dir, temp_target_rar.name)
                        except Exception as e:
                            self.log(f"  [警告] RAR 修复流程异常：{e}")
                            self.mark_failure_reason(f"RAR 修复流程异常：{file_path.name} | {e}")
                        finally:
                            try:
                                temp_target_rar.unlink(missing_ok=True)
                            except Exception as e:
                                self.log(f"  [警告] 清理 RAR 修复副本失败：{e}")

                    if repaired_target:
                        self.log(f"  [修复] 检测到修复产物：{repaired_target.name}")
                        success_repair, _ = self.try_extract_with_passwords(repaired_target, temp_dir)
                        if success_repair:
                            repaired_success_count += 1
                            self.clear_transient_extraction_failure(temp_zip_path.name)
                            self.log("  [成功] 修复产物已提取，后续进入深度扫描。")
                            if self.delete_source:
                                try:
                                    file_path.unlink(missing_ok=True)
                                    self.log("  [清理] 源文件已删除。")
                                except Exception as e:
                                    self.log(f"  [警告] 删除源文件失败：{e}")
                            else:
                                self.log("  [保留] 源文件未删除。")
                            self.report_progress(file_progress_done, f"已完成 [{index}/{total_files}] {file_path.name}")
                        else:
                            fallback_count += 1
                            fallback_target = unique_path(final_dir / repaired_target.name)
                            shutil.copy2(repaired_target, fallback_target)
                            self.log(f"  [保留] 修复产物仍无法提取，已复制到输出目录：{fallback_target.name}")
                            self.mark_failure_reason(f"修复产物仍无法提取：{file_path.name}")
                    else:
                        fallback_count += 1
                        fallback_target = unique_path(final_dir / file_path.name)
                        shutil.copy2(file_path, fallback_target)
                        self.log(f"  [保留] 修复未生成可用产物，原文件已复制到输出目录：{fallback_target.name}")
                        self.mark_failure_reason(f"标准提取失败且修复未生成可用产物：{file_path.name}")
                    self.report_progress(file_progress_done, f"已处理 [{index}/{total_files}] {file_path.name}")

                    try:
                        temp_target_zip.unlink(missing_ok=True)
                    except Exception as e:
                        self.log(f"  [警告] 清理 ZIP 修复副本失败：{e}")

            self.process_inner_layer(temp_dir, final_dir)

            if not self.keep_temp:
                self.log("[清理] 正在清理临时目录。")
                self.report_progress(96, "正在清理解包临时目录")
                cleanup_task_temp_dir(temp_task_dir)
                temp_task_dir = None
                self.log("[清理] 临时目录已清理。")
            else:
                self.log(f"[清理] 已按设置保留中间临时文件：{temp_task_dir}")

            output_after = collect_output_inventory(final_dir)
            output_delta = compare_output_inventory(output_before, output_after)
            self.report_progress(98, "正在验证解包输出")
        except Exception as e:
            fatal_error = e
            self.log(f"[致命错误] 解包任务异常终止：{e}")
        finally:
            if temp_task_dir is not None and not self.keep_temp:
                try:
                    cleanup_task_temp_dir(temp_task_dir)
                except Exception as e:
                    self.log(f"[警告] 兜底清理解包临时目录失败：{e}")
            self.log("\n========== 解包任务汇总 ==========")
            self.log(
                f"处理任务：{processed_count} 个；标准提取成功：{standard_success_count} 个；"
                f"修复提取成功：{repaired_success_count} 个；伪装剥离成功：{embedded_success_count} 个；"
                f"Onion 解封成功：{onion_success_count} 个；"
                f"分卷提取成功：{volume_success_count} 个；"
                f"失败/保留：{fallback_count} 个；跳过：{skipped_count} 个。"
            )
            self.log(
                f"输出验证：新增或变更文件 {output_delta['file_count']} 个，新增目录 {output_delta['dir_count']} 个，"
                f"新增/变更文件体积约 {format_bytes(output_delta['total_size'])}。"
            )
            valid_success_count = standard_success_count + repaired_success_count + embedded_success_count + onion_success_count + volume_success_count
            if valid_success_count > 0 and not output_delta.get("has_output"):
                self.mark_failure_reason("流程记录存在成功项，但输出目录验证未检测到新增或变更文件")
            if skipped_count > 0 and processed_count == 0:
                self.mark_failure_reason("所有输入均被跳过或未生成实际任务")

            failure_reasons = self.summarize_failure_reasons()
            reason_text = "；".join(failure_reasons[:5])
            if failure_reasons:
                self.log("失败原因：" + reason_text + "。")

            if fatal_error:
                detail = self.with_environment_hint(reason_text or f"任务异常终止：{fatal_error}")
                self.result_status = "failed"
                self.result_reason = detail
                self.result_message = self.classify_result_message("failed", detail)
                self.log(f"任务结果：失败。{detail}。")
            elif self.interactive_cancel_files and valid_success_count == 0:
                detail = self.with_environment_hint(reason_text or "用户取消或未完成 WinRAR 密码输入，未检测到有效解包内容")
                self.result_status = "failed"
                self.result_reason = detail
                self.result_message = self.classify_result_message("failed", detail)
                self.log(f"任务结果：已取消或未完成。{detail}。")
            elif valid_success_count > 0 and fallback_count > 0:
                detail = self.with_environment_hint(f"已检测到有效解包输出；已知问题：{reason_text}" if reason_text else "已检测到有效解包输出；存在失败/保留项目")
                self.result_status = "partial"
                self.result_reason = detail
                self.result_message = self.classify_result_message("partial", detail)
                self.log(f"任务结果：部分完成。{detail}。")
            elif valid_success_count > 0 and output_delta.get("has_output"):
                if failure_reasons:
                    detail = self.with_environment_hint(f"完成，但存在需要注意的问题：{reason_text}")
                    self.result_status = "partial"
                    self.result_reason = detail
                    self.result_message = self.classify_result_message("partial", detail)
                    self.log(f"任务结果：{detail}。")
                else:
                    self.result_status = "success"
                    self.result_reason = "已检测到有效解包输出"
                    self.result_message = self.classify_result_message("success")
                    self.log("任务结果：完成，已检测到有效解包输出。")
            elif fallback_count > 0 or output_delta.get("has_output") or skipped_count > 0:
                detail = self.with_environment_hint(reason_text or "未检测到有效解包内容；如有新增文件，仅为失败保留产物或原始分卷，不能视为解包成功")
                self.result_status = "failed"
                self.result_reason = detail
                self.result_message = self.classify_result_message("failed", detail)
                self.log(f"任务结果：失败。{detail}。")
            else:
                detail = self.with_environment_hint(reason_text or "未检测到新增输出，请检查密码、源文件格式、WinRAR 提示窗口或上方失败记录")
                self.result_status = "failed"
                self.result_reason = detail
                self.result_message = self.classify_result_message("failed", detail)
                self.log(f"任务结果：失败。{detail}。")
            self.log("=" * 40)
            self.report_progress(100, self.result_message)
            self.finished_job.emit()
