import hashlib
import subprocess
import random
import re
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.constants import CREATE_NO_WINDOW, SYSTEM_ENCODING, COMMAND_TIMEOUT_SECONDS
from core.utils import (
    compact_output, unique_path, parse_pack_layers,
    format_bytes, folder_size, collect_output_inventory, compare_output_inventory,
    normalize_pack_compression_level, normalize_pack_dictionary_size, normalize_pack_method,
    normalize_pack_word_size, normalize_pack_solid_block_size, normalize_pack_thread_count,
    pack_7z_option_switches,
    create_task_temp_dir, cleanup_task_temp_dir, paths_overlap,
)
from core.onion_container import (
    OnionContainerError,
    OnionCryptoUnavailable,
    new_package_id,
    seal_file_to_media,
)

class PackWorker(QThread):
    log_msg = Signal(str)
    progress_msg = Signal(int, str)
    finished_job = Signal()

    def __init__(
        self,
        sz_path,
        folder_queue,
        output_dir,
        media_pool_dir,
        password,
        volume_size,
        compression_level,
        dictionary_size,
        compression_method,
        word_size,
        solid_block_size,
        thread_count,
        pack_layers,
        onion_encrypt=False,
        tool_environment_warnings=None,
        use_media_name=False,
        export_plain_copy=False,
        onion_key_mode="password",
        image_key_path="",
        remove_used_media=False,
    ):
        super().__init__()
        self.sz_path = sz_path
        self.folder_queue = folder_queue
        self.output_dir = output_dir
        self.media_pool_dir = media_pool_dir
        self.password = password
        self.volume_size = volume_size
        self.compression_level = normalize_pack_compression_level(compression_level)
        self.dictionary_size = normalize_pack_dictionary_size(dictionary_size)
        self.compression_method = normalize_pack_method(compression_method)
        self.word_size = normalize_pack_word_size(word_size)
        self.solid_block_size = normalize_pack_solid_block_size(solid_block_size)
        self.thread_count = normalize_pack_thread_count(thread_count, self.compression_method)
        self.onion_encrypt = bool(onion_encrypt)
        self.pack_layers = 1 if self.onion_encrypt else parse_pack_layers(pack_layers)
        self.tool_environment_warnings = list(tool_environment_warnings or [])
        self.use_media_name = bool(use_media_name)
        self.export_plain_copy = bool(export_plain_copy)
        self.should_export_plain_copy = self.export_plain_copy and (self.onion_encrypt or bool(self.password))
        self.remove_used_media = bool(remove_used_media)
        self.onion_key_mode = self.normalize_onion_key_mode(onion_key_mode)
        if self.onion_key_mode == "password" and not self.password:
            self.onion_key_mode = "builtin"
        self.image_key_path = str(image_key_path or "")
        self.failure_reason_notes = []
        self.result_status = "failed"
        self.result_message = "伪装失败：任务未完成"
        self.result_reason = ""

    def choose_media_file(self, media_files, context_label=""):
        if not media_files:
            detail = "素材池可用媒体不足"
            if context_label:
                detail = f"{detail}：{context_label}"
            self.log(f"    [失败] {detail}。")
            self.mark_failure_reason(detail)
            return None
        media = random.choice(media_files)
        if self.remove_used_media:
            try:
                media_files.remove(media)
            except ValueError:
                pass
        return media

    def remove_used_media_file(self, media_path):
        if not self.remove_used_media:
            return
        media_path = Path(media_path)
        try:
            media_path.unlink(missing_ok=True)
            self.log(f"    [素材] 已移除用后素材：{media_path.name}")
        except Exception as e:
            self.log(f"    [警告] 移除用后素材失败：{media_path.name} | {e}")
            self.mark_failure_reason(f"移除用后素材失败：{media_path.name} | {e}")

    def minimum_media_uses_per_folder(self):
        if self.onion_encrypt:
            return 1
        plain_copy_uses = self.pack_layers if self.should_export_plain_copy and self.password else 0
        return self.pack_layers + plain_copy_uses

    def required_media_uses_for_folder(self, volume_count, plain_volume_count=0):
        primary_uses = max(0, int(volume_count)) * self.pack_layers
        if self.onion_encrypt:
            return primary_uses
        plain_uses = max(0, int(plain_volume_count)) * self.pack_layers
        return primary_uses + plain_uses

    def log(self, message):
        self.log_msg.emit(message)

    @staticmethod
    def normalize_onion_key_mode(mode):
        text = str(mode or "").strip().lower().replace(" ", "")
        aliases = {
            "": "password",
            "密码": "password",
            "password": "password",
            "图片": "image",
            "image": "image",
            "图片+密码": "image+password",
            "image+password": "image+password",
            "imagepassword": "image+password",
            "无密码": "builtin",
            "builtin": "builtin",
            "none": "builtin",
        }
        return aliases.get(text, "password")

    def onion_key_mode_label(self):
        labels = {
            "password": "密码",
            "image": "图片密钥",
            "image+password": "图片密钥 + 密码",
            "builtin": "无用户密码",
        }
        return labels.get(self.onion_key_mode, self.onion_key_mode)

    def report_progress(self, value, message):
        try:
            value = max(0, min(100, int(value)))
        except Exception:
            value = 0
        self.progress_msg.emit(value, str(message or ""))

    def mark_failure_reason(self, detail):
        detail = str(detail or "").strip()
        if detail and detail not in self.failure_reason_notes:
            self.failure_reason_notes.append(detail)

    def summarize_failure_reasons(self):
        return self.failure_reason_notes[:5]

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
        if status == "success":
            return "伪装完成：已生成输出"
        if status == "partial":
            return "部分完成：请查看日志"
        text = str(reason_text or "")
        if "素材池" in text:
            return "伪装失败：素材池异常"
        if "文件夹不存在" in text:
            return "伪装失败：文件夹不存在"
        if "核心压缩" in text or "压缩包生成" in text:
            return "伪装失败：压缩失败"
        if "ZIP" in text:
            return "伪装失败：ZIP包装失败"
        if "Onion" in text or "cryptography" in text:
            return "伪装失败：Onion封装失败"
        if "媒体注入" in text or "体积校验" in text:
            return "伪装失败：媒体注入失败"
        if "超时" in text:
            return "伪装失败：命令超时"
        if "异常" in text:
            return "伪装失败：任务异常"
        if "输出" in text or "新增" in text:
            return "伪装失败：无有效输出"
        return "伪装失败：请查看日志"

    def run_command(self, cmd_list, timeout=COMMAND_TIMEOUT_SECONDS):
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
            if result.returncode != 0:
                output = compact_output(result.stderr or result.stdout)
                tool_name = Path(cmd_list[0]).name if cmd_list else "外部命令"
                self.log(f"  [命令] 执行失败，返回码 {result.returncode}：{output or tool_name}")
                self.mark_failure_reason(f"外部命令返回码 {result.returncode}：{tool_name}")
                return False
            return True
        except subprocess.TimeoutExpired:
            tool_name = Path(cmd_list[0]).name if cmd_list else "外部命令"
            self.log(f"  [错误] 外部命令超时，已终止当前步骤：{tool_name}")
            self.mark_failure_reason(f"外部命令超时：{tool_name}")
            return False
        except Exception as e:
            tool_name = Path(cmd_list[0]).name if cmd_list else "外部命令"
            self.log(f"  [错误] 外部命令执行异常：{e}")
            self.mark_failure_reason(f"外部命令执行异常：{tool_name} | {e}")
            return False

    def binary_concat_with_progress(self, source_a, source_b, target, progress_start, progress_end, label, buffer_size=4 * 1024 * 1024):
        source_a = Path(source_a)
        source_b = Path(source_b)
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        total_size = max(1, source_a.stat().st_size + source_b.stat().st_size)
        copied = 0
        with source_a.open("rb") as f1, source_b.open("rb") as f2, target.open("wb") as out:
            for src in (f1, f2):
                while True:
                    chunk = src.read(buffer_size)
                    if not chunk:
                        break
                    out.write(chunk)
                    copied += len(chunk)
                    fraction = copied / total_size
                    current = progress_start + int((progress_end - progress_start) * fraction)
                    self.report_progress(current, label)
        return target.exists() and target.stat().st_size >= total_size

    def seal_onion_media_with_progress(
        self,
        source,
        media,
        target,
        package_id,
        part_index,
        part_count,
        progress_start,
        progress_end,
        label,
        compression,
    ):
        def progress(done, total):
            total = max(1, int(total or 1))
            fraction = max(0.0, min(1.0, float(done) / total))
            current = progress_start + int((progress_end - progress_start) * fraction)
            self.report_progress(current, label)

        try:
            return seal_file_to_media(
                source,
                media,
                target,
                password=self.password,
                key_mode=self.onion_key_mode,
                image_key_path=self.image_key_path,
                package_id=package_id,
                part_index=part_index,
                part_count=part_count,
                payload_name=Path(source).name,
                compression=compression,
                progress=progress,
            )
        except OnionCryptoUnavailable as e:
            self.mark_failure_reason(str(e))
            raise
        except OnionContainerError as e:
            self.mark_failure_reason(f"Onion 加密封装失败：{Path(source).name} | {e}")
            raise

    def final_disguise_name(self, folder_path, media_path, part_index, variant_label=""):
        part_index = int(part_index)
        base_name = Path(media_path).stem if self.use_media_name else Path(folder_path).name
        if self.use_media_name:
            base_name = re.sub(r"(?i)(?:[_\-\s]*part\s*\d+)+$", "", str(base_name or "")).strip(" _-")
        base_name = str(base_name or "disguised").strip(" .") or "disguised"
        if variant_label:
            base_name = f"{base_name}_{variant_label}"
        part_suffix = "" if self.use_media_name and part_index == 1 else f"_part{part_index}"
        return f"{base_name}{part_suffix}{Path(media_path).suffix}"

    def write_plain_media_shell(self, source, media, target, progress_start, progress_end, label, context_label):
        source = Path(source)
        media = Path(media)
        target = Path(target)
        zip_target = source.parent / f"{target.stem}_wrap.zip"
        self.report_progress(progress_start, f"正在包装未加密 ZIP：{label}")
        if not self.run_command([self.sz_path, "a", "-tzip", "-mx0", str(zip_target), str(source)]):
            self.log(f"    [失败] {context_label} 未加密 ZIP 包装失败。")
            self.mark_failure_reason(f"{context_label} 未加密 ZIP 包装失败：{label}")
            return False
        try:
            self.report_progress(progress_start + max(1, (progress_end - progress_start) // 2), f"正在输出未加密媒体壳：{label}")
            if not self.binary_concat_with_progress(
                media,
                zip_target,
                target,
                progress_start + max(1, (progress_end - progress_start) // 2),
                progress_end,
                f"正在输出未加密媒体壳：{label}",
            ):
                self.log(f"    [失败] {context_label} 未加密媒体注入后体积校验异常。")
                self.mark_failure_reason(f"{context_label} 未加密媒体注入体积校验异常：{label}")
                return False
            self.log(f"    [成功] {context_label} 未加密版输出：{target.name}")
            return True
        except Exception as e:
            self.log(f"    [失败] {context_label} 未加密媒体注入异常：{e}")
            self.mark_failure_reason(f"{context_label} 未加密媒体注入异常：{label} | {e}")
            return False
        finally:
            try:
                zip_target.unlink(missing_ok=True)
            except Exception:
                pass

    def build_plain_disguise_layers(self, source, final_out_dir, folder_temp, folder_path, media_files, part_index, part_count, progress_start, progress_end):
        current_file = Path(source)
        for layer in range(1, self.pack_layers + 1):
            layer_base = progress_start + int((layer - 1) / max(1, self.pack_layers) * max(1, progress_end - progress_start))
            layer_done = progress_start + int(layer / max(1, self.pack_layers) * max(1, progress_end - progress_start))
            if layer > 1:
                nested_target = Path(folder_temp) / f"plain_nested_L{layer}_{part_index}.7z"
                if not self.run_command([self.sz_path, "a", "-t7z", "-mx0", str(nested_target), str(current_file)]):
                    self.log(f"    [失败] 未加密版 L{layer} 内层壳构建失败。")
                    self.mark_failure_reason(f"未加密版 L{layer} 内层壳构建失败：{Path(source).name}")
                    return False
                try:
                    current_file.unlink(missing_ok=True)
                except Exception as e:
                    self.log(f"    [警告] 清理未加密版上层临时文件失败：{e}")
                current_file = nested_target

            media = self.choose_media_file(media_files, f"未加密版 {Path(source).name} [{part_index}/{part_count}]")
            if media is None:
                return False
            if layer == self.pack_layers:
                target_name = self.final_disguise_name(folder_path, media, part_index, "未加密")
                target = unique_path(Path(final_out_dir) / target_name)
            else:
                target = Path(folder_temp) / f"plain_shell_L{layer}_{part_index}{media.suffix}"

            if not self.write_plain_media_shell(
                current_file,
                media,
                target,
                layer_base,
                layer_done,
                f"{Path(source).name} [{part_index}/{part_count}]",
                f"未加密版 L{layer}",
            ):
                return False
            self.remove_used_media_file(media)
            try:
                current_file.unlink(missing_ok=True)
            except Exception as e:
                self.log(f"    [警告] 清理未加密版前置文件失败：{e}")
            current_file = target
        return True

    def run(self):
        processed_folders = 0
        skipped_folders = 0
        generated_count = 0
        failed_volumes = 0
        fatal_error = None
        output_delta = {"file_count": 0, "dir_count": 0, "total_size": 0, "has_output": False}
        temp_pack_dir = None

        try:
            self.report_progress(0, "正在准备伪装任务")
            temp_pack_dir = create_task_temp_dir("pack")
            final_out_dir = Path(self.output_dir)
            media_dir = Path(self.media_pool_dir)
            if paths_overlap(temp_pack_dir, final_out_dir):
                raise RuntimeError("输出目录不能与临时目录重叠，请选择普通输出目录。")
            final_out_dir.mkdir(parents=True, exist_ok=True)
            output_before = collect_output_inventory(final_out_dir)

            self.log("\n========== 伪装任务开始 ==========")
            self.log("任务类型：伪装打包 / 多层压缩")
            self.log(f"任务队列：{len(self.folder_queue)} 个文件夹")
            self.log(f"输出目录：{final_out_dir}")
            self.log(f"素材池目录：{media_dir}")
            self.log(f"临时目录：{temp_pack_dir}")
            self.log(f"分卷大小：{self.volume_size}")
            self.log(f"压缩格式：7z")
            self.log(f"压缩等级：{self.compression_level}")
            self.log(f"压缩方法：{self.compression_method}")
            self.log(f"压缩字典大小：{self.dictionary_size}")
            self.log(f"单词大小：{self.word_size}")
            self.log(f"固实数据大小：{self.solid_block_size}")
            self.log(f"CPU 线程数：{self.thread_count}")
            self.log(f"伪装层数：{self.pack_layers} 层")
            self.log(f"输出命名：{'使用伪装媒体文件名' if self.use_media_name else '使用待伪装文件夹名'}")
            self.log(f"未加密版输出：{'启用' if self.should_export_plain_copy else '关闭'}")
            self.log(f"用后移除伪装素材：{'启用' if self.remove_used_media else '关闭'}")

            valid_exts = ['.jpg', '.jpeg', '.png', '.gif', '.mp4', '.mp3']
            if not media_dir.is_dir():
                self.log("[失败] 素材池目录不存在，任务无法继续。")
                self.mark_failure_reason(f"素材池目录不存在：{media_dir}")
                return
            media_files = [f for f in media_dir.iterdir() if f.is_file() and f.suffix.lower() in valid_exts]
            if not media_files:
                self.log("[失败] 素材池中没有可用媒体文件，任务无法继续。")
                self.mark_failure_reason("素材池中没有可用媒体文件（支持 .jpg/.jpeg/.png/.gif/.mp4/.mp3）")
                return
            self.log(f"[准备] 可用媒体素材：{len(media_files)} 个。")
            if self.remove_used_media:
                valid_folder_count = sum(1 for item in self.folder_queue if Path(item).is_dir())
                minimum_required_media = valid_folder_count * self.minimum_media_uses_per_folder()
                if len(media_files) < minimum_required_media:
                    detail = f"素材池可用媒体不足：至少需要 {minimum_required_media} 个，当前只有 {len(media_files)} 个"
                    self.log(f"[失败] {detail}。")
                    self.mark_failure_reason(detail)
                    return
                self.log(f"[准备] 用后移除模式最低素材需求：{minimum_required_media} 个。")

            self.log("压缩引擎：7-Zip")
            if self.onion_encrypt:
                self.log(f"伪装模式：Onion 专属加密（{self.onion_key_mode_label()}）")
                if self.onion_key_mode in {"image", "image+password"}:
                    image_key = Path(self.image_key_path)
                    if not image_key.is_file():
                        self.log("[失败] 图片密钥文件不存在，任务无法继续。")
                        self.mark_failure_reason(f"图片密钥文件不存在：{image_key}")
                        return
                    self.log(f"图片密钥：{image_key}")
                if self.onion_key_mode == "image+password" and not self.password:
                    self.log("[失败] 图片 + 密码模式需要填写 Onion 密码。")
                    self.mark_failure_reason("图片 + 密码模式缺少 Onion 密码")
                    return
                self.log("安全策略：底层临时压缩包不再加密；压缩结构由 Onion 层隐藏。")
            else:
                self.log("伪装模式：普通伪装（兼容旧版流程）")

            for folder_index, folder_str in enumerate(self.folder_queue, 1):
                folder_path = Path(folder_str)
                folder_base = 5 + int(((folder_index - 1) / max(1, len(self.folder_queue))) * 85)
                folder_done = 5 + int((folder_index / max(1, len(self.folder_queue))) * 85)
                self.report_progress(folder_base, f"正在处理文件夹 [{folder_index}/{len(self.folder_queue)}] {folder_path.name}")
                if not folder_path.is_dir():
                    skipped_folders += 1
                    self.log(f"\n[跳过] [{folder_index}/{len(self.folder_queue)}] 文件夹不存在：{folder_path}")
                    self.mark_failure_reason(f"待伪装文件夹不存在：{folder_path}")
                    continue

                processed_folders += 1
                package_id = new_package_id() if self.onion_encrypt else ""
                self.log(f"\n[文件夹] [{folder_index}/{len(self.folder_queue)}] {folder_path.name}")
                self.log(f"  路径：{folder_path}")
                self.log(f"  估算大小：{format_bytes(folder_size(folder_path))}")
                if self.onion_encrypt:
                    self.log(f"  Onion 包 ID：{package_id}")

                folder_key = hashlib.sha1(str(folder_path.resolve(strict=False)).encode("utf-8", "replace")).hexdigest()[:10]
                folder_temp = temp_pack_dir / f"{folder_index:03d}_{folder_path.name[:80]}_{folder_key}"
                folder_temp.mkdir(parents=True, exist_ok=True)

                self.log("  [阶段] 生成底层核心压缩包。")
                self.report_progress(folder_base + 2, f"正在生成核心压缩包：{folder_path.name}")
                sz_archive = folder_temp / f"{folder_path.name}.7z"
                cmd_7z = [
                    self.sz_path,
                    "a",
                    "-t7z",
                    *pack_7z_option_switches(
                        self.compression_level,
                        self.compression_method,
                        self.dictionary_size,
                        self.word_size,
                        self.solid_block_size,
                        self.thread_count,
                    ),
                ]
                if self.password and not self.onion_encrypt:
                    cmd_7z.extend([f"-p{self.password}", "-mhe=on"])
                cmd_7z.extend([f"-v{self.volume_size}", str(sz_archive), str(folder_path)])
                if not self.run_command(cmd_7z):
                    self.log("  [失败] 核心压缩包生成失败，跳过该文件夹。")
                    self.mark_failure_reason(f"核心压缩包生成失败：{folder_path.name}")
                    continue
                volumes = sorted(list(folder_temp.glob(f"{folder_path.name}.7z.*")))

                plain_volumes = []
                if self.should_export_plain_copy and self.password and not self.onion_encrypt:
                    plain_archive = folder_temp / f"{folder_path.name}_plain.7z"
                    cmd_plain_7z = [
                        self.sz_path,
                        "a",
                        "-t7z",
                        *pack_7z_option_switches(
                            self.compression_level,
                            self.compression_method,
                            self.dictionary_size,
                            self.word_size,
                            self.solid_block_size,
                            self.thread_count,
                        ),
                        f"-v{self.volume_size}",
                        str(plain_archive),
                        str(folder_path),
                    ]
                    self.log("  [阶段] 生成未加密版核心压缩包。")
                    if self.run_command(cmd_plain_7z):
                        plain_volumes = sorted(list(folder_temp.glob(f"{folder_path.name}_plain.7z.*")))
                        if plain_volumes:
                            self.log(f"  [成功] 未加密版核心压缩包已生成，分卷数量：{len(plain_volumes)}。")
                        else:
                            self.log("  [警告] 未检测到未加密版核心压缩产物。")
                            self.mark_failure_reason(f"未检测到未加密版核心压缩产物：{folder_path.name}")
                    else:
                        self.log("  [警告] 未加密版核心压缩包生成失败；加密版将继续输出。")

                total_vols = len(volumes)
                if total_vols == 0:
                    self.log("  [失败] 未检测到核心压缩产物，跳过该文件夹。")
                    self.mark_failure_reason(f"未检测到核心压缩产物：{folder_path.name}")
                    continue
                self.log(f"  [成功] 核心压缩包已生成，分卷数量：{total_vols}。")

                if self.remove_used_media:
                    required_media = self.required_media_uses_for_folder(total_vols, len(plain_volumes))
                    self.log(f"  [素材] 本文件夹预计消耗素材：{required_media} 个；当前剩余：{len(media_files)} 个。")
                    if len(media_files) < required_media:
                        detail = (
                            f"{folder_path.name} 分卷素材不足：需要 {required_media} 个，"
                            f"当前剩余 {len(media_files)} 个"
                        )
                        self.log(f"  [失败] {detail}，跳过该文件夹。")
                        self.mark_failure_reason(detail)
                        failed_volumes += total_vols
                        continue

                for plain_idx, plain_vol in enumerate(plain_volumes, 1):
                    plain_base = folder_base + int((plain_idx - 1) / max(1, len(plain_volumes)) * max(1, folder_done - folder_base - 4)) + 4
                    plain_done = folder_base + int(plain_idx / max(1, len(plain_volumes)) * max(1, folder_done - folder_base - 4)) + 4
                    if not self.build_plain_disguise_layers(
                        plain_vol,
                        final_out_dir,
                        folder_temp,
                        folder_path,
                        media_files,
                        plain_idx,
                        len(plain_volumes),
                        plain_base,
                        plain_done,
                    ):
                        failed_volumes += 1

                for idx, vol in enumerate(volumes, 1):
                    current_file = vol
                    self.log(f"  [分卷] [{idx}/{total_vols}] {vol.name}")
                    volume_base = folder_base + int((idx - 1) / max(1, total_vols) * max(1, folder_done - folder_base - 4)) + 4
                    volume_done = folder_base + int(idx / max(1, total_vols) * max(1, folder_done - folder_base - 4)) + 4
                    self.report_progress(volume_base, f"正在处理分卷 [{idx}/{total_vols}] {vol.name}")
                    volume_ok = True

                    for layer in range(1, self.pack_layers + 1):
                        self.log(f"    [层级] L{layer}/{self.pack_layers} 开始。")
                        layer_base = volume_base + int((layer - 1) / max(1, self.pack_layers) * max(1, volume_done - volume_base))
                        layer_done = volume_base + int(layer / max(1, self.pack_layers) * max(1, volume_done - volume_base))
                        self.report_progress(layer_base, f"正在构建 L{layer}/{self.pack_layers}：{vol.name}")
                        if layer > 1:
                            nested_name = f"nested_L{layer}_{idx}"
                            nested_target = folder_temp / f"{nested_name}.7z"
                            cmd_nest = [self.sz_path, "a", "-t7z", "-mx0"]
                            if self.password and not self.onion_encrypt:
                                cmd_nest.extend([f"-p{self.password}", "-mhe=on"])
                            cmd_nest.extend([str(nested_target), str(current_file)])

                            if not self.run_command(cmd_nest):
                                self.log(f"    [失败] L{layer} 内层加密壳构建失败，跳过该分卷。")
                                self.mark_failure_reason(f"L{layer} 内层加密壳构建失败：{vol.name}")
                                volume_ok = False
                                break
                            try:
                                current_file.unlink(missing_ok=True)
                            except Exception as e:
                                self.log(f"    [警告] 清理上层临时文件失败：{e}")
                            current_file = nested_target

                        media = self.choose_media_file(media_files, f"{vol.name} L{layer}/{self.pack_layers}")
                        if media is None:
                            volume_ok = False
                            break
                        if layer == self.pack_layers:
                            final_name = self.final_disguise_name(folder_path, media, idx)
                            final_target = final_out_dir / final_name
                        else:
                            final_name = f"shell_L{layer}_{idx}{media.suffix}"
                            final_target = folder_temp / final_name

                        if self.onion_encrypt:
                            try:
                                media_used_successfully = False
                                final_target = unique_path(final_target)
                                if self.should_export_plain_copy:
                                    plain_name = self.final_disguise_name(folder_path, media, idx, "未加密")
                                    plain_target = unique_path(final_out_dir / plain_name)
                                    plain_start = layer_base + max(1, (layer_done - layer_base) // 5)
                                    plain_end = layer_base + max(1, (layer_done - layer_base) // 3)
                                    media_used_successfully = self.write_plain_media_shell(
                                        current_file,
                                        media,
                                        plain_target,
                                        plain_start,
                                        plain_end,
                                        vol.name,
                                        f"L{layer}",
                                    )
                                self.report_progress(layer_base + max(1, (layer_done - layer_base) // 3), f"正在 Onion 加密封装：{vol.name}")
                                compression = "7z"
                                self.seal_onion_media_with_progress(
                                    current_file,
                                    media,
                                    final_target,
                                    package_id,
                                    idx,
                                    total_vols,
                                    layer_base + max(1, (layer_done - layer_base) // 3),
                                    layer_done,
                                    f"正在 Onion 加密封装：{vol.name}",
                                    compression,
                                )
                                media_used_successfully = True
                                self.log(f"    [成功] L{layer} Onion 媒体壳输出：{final_target.name}")
                                if media_used_successfully:
                                    self.remove_used_media_file(media)
                                try:
                                    current_file.unlink(missing_ok=True)
                                except Exception as e:
                                    self.log(f"    [警告] 清理 Onion 前置文件失败：{e}")
                            except Exception as e:
                                if media_used_successfully:
                                    self.remove_used_media_file(media)
                                self.log(f"    [失败] L{layer} Onion 加密封装异常：{e}")
                                self.mark_failure_reason(f"L{layer} Onion 加密封装异常：{vol.name} | {e}")
                                volume_ok = False
                                break
                        else:
                            zip_target = folder_temp / f"wrap_L{layer}_{idx}.zip"
                            self.report_progress(layer_base + max(1, (layer_done - layer_base) // 3), f"正在包装 ZIP：{vol.name}")
                            if not self.run_command([self.sz_path, "a", "-tzip", "-mx0", str(zip_target), str(current_file)]):
                                self.log(f"    [失败] L{layer} ZIP 包装失败，跳过该分卷。")
                                self.mark_failure_reason(f"L{layer} ZIP 包装失败：{vol.name}")
                                volume_ok = False
                                break
                            try:
                                current_file.unlink(missing_ok=True)
                            except Exception as e:
                                self.log(f"    [警告] 清理 ZIP 前置文件失败：{e}")

                            try:
                                final_target = unique_path(final_target)
                                self.report_progress(layer_base + max(1, (layer_done - layer_base) * 2 // 3), f"正在注入媒体壳：{vol.name}")
                                if not self.binary_concat_with_progress(
                                    media,
                                    zip_target,
                                    final_target,
                                    layer_base + max(1, (layer_done - layer_base) * 2 // 3),
                                    layer_done,
                                    f"正在注入媒体壳：{vol.name}",
                                ):
                                    self.log(f"    [失败] L{layer} 媒体注入后体积校验异常。")
                                    self.mark_failure_reason(f"L{layer} 媒体注入体积校验异常：{vol.name}")
                                    volume_ok = False
                                    break
                                self.log(f"    [成功] L{layer} 输出：{final_target.name}")
                                self.remove_used_media_file(media)
                            except Exception as e:
                                self.log(f"    [失败] L{layer} 媒体注入异常：{e}")
                                self.mark_failure_reason(f"L{layer} 媒体注入异常：{vol.name} | {e}")
                                volume_ok = False
                                break
                            finally:
                                try:
                                    zip_target.unlink(missing_ok=True)
                                except Exception:
                                    pass
                        current_file = final_target
                        self.report_progress(layer_done, f"已完成 L{layer}/{self.pack_layers}：{vol.name}")

                    if volume_ok:
                        generated_count += 1
                        self.report_progress(volume_done, f"已完成分卷 [{idx}/{total_vols}] {vol.name}")
                    else:
                        failed_volumes += 1

            output_after = collect_output_inventory(final_out_dir)
            output_delta = compare_output_inventory(output_before, output_after)

            self.log("[清理] 正在清理伪装临时目录。")
            self.report_progress(94, "正在清理伪装临时目录")
            cleanup_task_temp_dir(temp_pack_dir)
            temp_pack_dir = None
            self.log("[清理] 伪装临时目录已清理。")
            self.report_progress(98, "正在验证伪装输出")
        except Exception as e:
            fatal_error = e
            self.mark_failure_reason(f"伪装任务异常终止：{e}")
            self.log(f"[致命错误] 伪装任务异常终止：{e}")
        finally:
            if temp_pack_dir is not None:
                try:
                    cleanup_task_temp_dir(temp_pack_dir)
                except Exception as e:
                    self.log(f"[警告] 兜底清理伪装临时目录失败：{e}")
            self.log("\n========== 伪装任务汇总 ==========")
            self.log(
                f"处理文件夹：{processed_folders} 个；跳过文件夹：{skipped_folders} 个；"
                f"成功处理分卷：{generated_count} 个；失败分卷：{failed_volumes} 个。"
            )
            self.log(
                f"输出验证：新增或变更文件 {output_delta['file_count']} 个，新增目录 {output_delta['dir_count']} 个，"
                f"新增/变更文件体积约 {format_bytes(output_delta['total_size'])}。"
            )
            if generated_count > 0 and not output_delta.get("has_output"):
                self.mark_failure_reason("流程记录存在成功分卷，但输出目录验证未检测到新增或变更文件")
            if processed_folders == 0 and skipped_folders > 0:
                self.mark_failure_reason("所有待伪装文件夹均不存在或被跳过")

            failure_reasons = self.summarize_failure_reasons()
            reason_text = "；".join(failure_reasons[:5])
            if failure_reasons:
                self.log("失败原因：" + reason_text + "。")

            if fatal_error:
                detail = self.with_environment_hint(reason_text or f"伪装任务异常终止：{fatal_error}")
                self.result_status = "failed"
                self.result_reason = detail
                self.result_message = self.classify_result_message("failed", detail)
                self.log(f"任务结果：失败。{detail}。")
            elif generated_count > 0 and failed_volumes > 0:
                detail = self.with_environment_hint(f"已检测到有效输出；已知问题：{reason_text}" if reason_text else "已检测到有效输出；存在失败分卷")
                self.result_status = "partial"
                self.result_reason = detail
                self.result_message = self.classify_result_message("partial", detail)
                self.log(f"任务结果：部分完成。{detail}。")
            elif output_delta.get("has_output") and generated_count > 0:
                if failure_reasons:
                    detail = self.with_environment_hint(f"完成，但存在需要注意的问题：{reason_text}")
                    self.result_status = "partial"
                    self.result_reason = detail
                    self.result_message = self.classify_result_message("partial", detail)
                    self.log(f"任务结果：{detail}。")
                else:
                    self.result_status = "success"
                    self.result_reason = "已检测到实际输出"
                    self.result_message = self.classify_result_message("success")
                    self.log("任务结果：完成，已检测到实际输出。")
            else:
                detail = self.with_environment_hint(reason_text or "未检测到新增输出，请检查素材池、压缩引擎返回信息或输出目录权限")
                self.result_status = "failed"
                self.result_reason = detail
                self.result_message = self.classify_result_message("failed", detail)
                self.log(f"任务结果：失败。{detail}。")
            self.log("=" * 40)
            self.report_progress(100, self.result_message)
            self.finished_job.emit()
