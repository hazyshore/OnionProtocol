import hashlib
import shutil
import subprocess
import random
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.constants import CREATE_NO_WINDOW, SYSTEM_ENCODING, COMMAND_TIMEOUT_SECONDS
from core.utils import (
    compact_output, unique_path, parse_pack_layers,
    format_bytes, folder_size, collect_output_inventory, compare_output_inventory,
    normalize_pack_dictionary_size, pack_dictionary_7z_switch, pack_dictionary_winrar_switch,
    pack_7z_compression_switch, pack_winrar_compression_switch,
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

    def __init__(self, sz_path, winrar_path, folder_queue, output_dir, media_pool_dir, password, volume_size, dictionary_size, recovery_record, pack_layers, onion_encrypt=False, tool_environment_warnings=None, use_media_name=False):
        super().__init__()
        self.sz_path = sz_path
        self.winrar_path = winrar_path
        self.folder_queue = folder_queue
        self.output_dir = output_dir
        self.media_pool_dir = media_pool_dir
        self.password = password
        self.volume_size = volume_size
        self.dictionary_size = normalize_pack_dictionary_size(dictionary_size)
        self.recovery_record = recovery_record
        self.onion_encrypt = bool(onion_encrypt)
        self.pack_layers = 1 if self.onion_encrypt else parse_pack_layers(pack_layers)
        self.tool_environment_warnings = list(tool_environment_warnings or [])
        self.use_media_name = bool(use_media_name)
        self.failure_reason_notes = []
        self.result_status = "failed"
        self.result_message = "伪装失败：任务未完成"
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

    def final_disguise_name(self, folder_path, media_path, part_index):
        base_name = Path(media_path).stem if self.use_media_name else Path(folder_path).name
        base_name = str(base_name or "disguised").strip(" .") or "disguised"
        return f"{base_name}_part{int(part_index)}{Path(media_path).suffix}"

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
            self.log(f"压缩字典大小：{self.dictionary_size}")
            self.log(f"伪装层数：{self.pack_layers} 层")
            self.log(f"恢复记录：{self.recovery_record}")
            self.log(f"输出命名：{'使用伪装媒体文件名' if self.use_media_name else '使用待伪装文件夹名'}")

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

            use_winrar = "无" not in self.recovery_record
            rr_value = self.recovery_record.replace("% (默认)", "").replace("%", "") if use_winrar else "0"
            self.log(f"压缩引擎：{'WinRAR' if use_winrar else '7-Zip'}")
            if self.onion_encrypt:
                self.log(f"伪装模式：Onion 专属加密（{'密码加密' if self.password else '无用户密码'}）")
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
                if use_winrar:
                    archive_base = folder_temp / f"{folder_path.name}.rar"
                    cmd_pack = [
                        self.winrar_path,
                        "a",
                        pack_winrar_compression_switch(),
                        "-ep1",
                        pack_dictionary_winrar_switch(self.dictionary_size),
                    ]
                    if self.password and not self.onion_encrypt:
                        cmd_pack.extend([f"-hp{self.password}"])
                    cmd_pack.extend([f"-v{self.volume_size}", f"-rr{rr_value}p", str(archive_base), str(folder_path)])
                    if not self.run_command(cmd_pack):
                        self.log("  [失败] 核心压缩包生成失败，跳过该文件夹。")
                        self.mark_failure_reason(f"核心压缩包生成失败：{folder_path.name}")
                        continue
                    volumes = sorted(list(folder_temp.glob(f"{folder_path.name}.part*.rar")))
                    if not volumes:
                        volumes = sorted(list(folder_temp.glob(f"{folder_path.name}.rar")))
                else:
                    sz_archive = folder_temp / f"{folder_path.name}.7z"
                    cmd_7z = [
                        self.sz_path,
                        "a",
                        "-t7z",
                        pack_7z_compression_switch(),
                        pack_dictionary_7z_switch(self.dictionary_size),
                    ]
                    if self.password and not self.onion_encrypt:
                        cmd_7z.extend([f"-p{self.password}", "-mhe=on"])
                    cmd_7z.extend([f"-v{self.volume_size}", str(sz_archive), str(folder_path)])
                    if not self.run_command(cmd_7z):
                        self.log("  [失败] 核心压缩包生成失败，跳过该文件夹。")
                        self.mark_failure_reason(f"核心压缩包生成失败：{folder_path.name}")
                        continue
                    volumes = sorted(list(folder_temp.glob(f"{folder_path.name}.7z.*")))

                total_vols = len(volumes)
                if total_vols == 0:
                    self.log("  [失败] 未检测到核心压缩产物，跳过该文件夹。")
                    self.mark_failure_reason(f"未检测到核心压缩产物：{folder_path.name}")
                    continue
                self.log(f"  [成功] 核心压缩包已生成，分卷数量：{total_vols}。")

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
                            if use_winrar:
                                nested_target = folder_temp / f"{nested_name}.rar"
                                cmd_nest = [self.winrar_path, "a", "-m0", "-ep1"]
                                if self.password and not self.onion_encrypt:
                                    cmd_nest.append(f"-hp{self.password}")
                                if rr_value != "0":
                                    cmd_nest.append(f"-rr{rr_value}p")
                                cmd_nest.extend([str(nested_target), str(current_file)])
                            else:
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

                        media = random.choice(media_files)
                        if layer == self.pack_layers:
                            final_name = self.final_disguise_name(folder_path, media, idx)
                            final_target = final_out_dir / final_name
                        else:
                            final_name = f"shell_L{layer}_{idx}{media.suffix}"
                            final_target = folder_temp / final_name

                        if self.onion_encrypt:
                            try:
                                final_target = unique_path(final_target)
                                self.report_progress(layer_base + max(1, (layer_done - layer_base) // 3), f"正在 Onion 加密封装：{vol.name}")
                                compression = "rar" if current_file.suffix.lower() == ".rar" else "7z"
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
                                self.log(f"    [成功] L{layer} Onion 媒体壳输出：{final_target.name}")
                                try:
                                    current_file.unlink(missing_ok=True)
                                except Exception as e:
                                    self.log(f"    [警告] 清理 Onion 前置文件失败：{e}")
                            except Exception as e:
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
