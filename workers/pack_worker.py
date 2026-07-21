import hashlib
import shutil
import subprocess
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.constants import CREATE_NO_WINDOW, SYSTEM_ENCODING, COMMAND_TIMEOUT_SECONDS
from app.i18n import tr
from core.utils import (
    compact_output, unique_path,
    format_bytes, folder_size, collect_output_inventory, compare_output_inventory,
    create_task_temp_dir, cleanup_task_temp_dir, paths_overlap,
)
from core.pack_options import (
    parse_pack_layers,
    normalize_pack_compression_level, normalize_pack_dictionary_size, normalize_pack_method,
    normalize_pack_word_size, normalize_pack_solid_block_size, normalize_pack_thread_count,
    pack_7z_option_switches,
)
from core.disguise_media import (
    collect_disguise_media_files,
    choose_media_file,
    final_disguise_name,
    minimum_media_uses_per_folder,
    remove_media_file,
    required_media_uses_for_folder,
)
from core.task_result import classify_pack_result_message, with_environment_hint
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
        self.failure_reason_codes = set()
        self.result_status = "failed"
        self.result_message = tr("task.result.pack_not_finished")
        self.result_reason = ""

    def choose_media_file(self, media_files, context_label=""):
        if not media_files:
            detail = tr("worker.choose_media_file.text_fb7b87d6ce")
            if context_label:
                detail = f"{detail}：{context_label}"
            self.log(tr("worker.choose_media_file.text_3bfe89b6e8", value1=detail))
            self.mark_failure_reason(detail, "media_pool")
            return None
        return choose_media_file(media_files, remove_from_pool=self.remove_used_media)

    def remove_used_media_file(self, media_path):
        if not self.remove_used_media:
            return
        media_path = Path(media_path)
        try:
            remove_media_file(media_path)
            self.log(tr("worker.remove_used_media_file.text_b2e977b217", value1=media_path.name))
        except Exception as e:
            self.log(tr("worker.remove_used_media_file.text_95c457341d", value1=media_path.name, value2=e))
            self.mark_failure_reason(tr("worker.remove_used_media_file.text_fc7cec4e26", value1=media_path.name, value2=e))

    def minimum_media_uses_per_folder(self):
        return minimum_media_uses_per_folder(
            onion_encrypt=self.onion_encrypt,
            pack_layers=self.pack_layers,
            export_plain_copy=self.should_export_plain_copy,
            has_password=bool(self.password),
        )

    def required_media_uses_for_folder(self, volume_count, plain_volume_count=0):
        return required_media_uses_for_folder(
            volume_count,
            plain_volume_count,
            onion_encrypt=self.onion_encrypt,
            pack_layers=self.pack_layers,
        )

    def log(self, message):
        self.log_msg.emit(message)

    @staticmethod
    def normalize_onion_key_mode(mode):
        text = str(mode or "").strip().lower().replace(" ", "")
        # i18n: exclude-start - legacy persisted key-mode aliases must remain readable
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
        # i18n: exclude-end
        return aliases.get(text, "password")

    def onion_key_mode_label(self):
        labels = {
            "password": tr("key_mode.password"),
            "image": tr("key_mode.image"),
            "image+password": tr("key_mode.image_password"),
            "builtin": tr("key_mode.builtin"),
        }
        return labels.get(self.onion_key_mode, self.onion_key_mode)

    def report_progress(self, value, message):
        try:
            value = max(0, min(100, int(value)))
        except Exception:
            value = 0
        self.progress_msg.emit(value, str(message or ""))

    def mark_failure_reason(self, detail, code=""):
        detail = str(detail or "").strip()
        if detail and detail not in self.failure_reason_notes:
            self.failure_reason_notes.append(detail)
        code = str(code or "").strip().lower()
        if code:
            self.failure_reason_codes.add(code)

    def summarize_failure_reasons(self):
        return self.failure_reason_notes[:5]

    def with_environment_hint(self, detail):
        return with_environment_hint(detail, self.tool_environment_warnings)

    def classify_result_message(self, status, reason_text=""):
        priority = (
            "media_pool", "folder_missing", "compression", "zip", "onion",
            "media", "timeout", "exception", "no_output",
        )
        reason_code = next(
            (code for code in priority if code in self.failure_reason_codes), ""
        )
        return classify_pack_result_message(status, reason_code)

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
                tool_name = Path(cmd_list[0]).name if cmd_list else tr("worker.run_command_capture.text_28ad0b958c")
                self.log(tr("worker.run_command.text_11195ae0a6", value1=result.returncode, value2=output or tool_name))
                self.mark_failure_reason(tr("worker.run_command.text_68a67a3d10", value1=result.returncode, value2=tool_name))
                return False
            return True
        except subprocess.TimeoutExpired:
            tool_name = Path(cmd_list[0]).name if cmd_list else tr("worker.run_command_capture.text_28ad0b958c")
            self.log(tr("worker.run_command_capture.text_9bdfd8d8a1", value1=tool_name))
            self.mark_failure_reason(tr("worker.run_command_capture.text_11c90f88d9", value1=tool_name), "timeout")
            return False
        except Exception as e:
            tool_name = Path(cmd_list[0]).name if cmd_list else tr("worker.run_command_capture.text_28ad0b958c")
            self.log(tr("worker.run_command_capture.text_1733e8fa30", value1=e))
            self.mark_failure_reason(tr("worker.run_command_capture.text_e0fcea1e0e", value1=tool_name, value2=e), "exception")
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
            self.mark_failure_reason(str(e), "onion")
            raise
        except OnionContainerError as e:
            self.mark_failure_reason(tr("worker.seal_onion_media_with_progress.text_6a64858b01", value1=Path(source).name, value2=e), "onion")
            raise

    def final_disguise_name(self, folder_path, media_path, part_index, variant_label=""):
        return final_disguise_name(
            folder_path,
            media_path,
            part_index,
            use_media_name=self.use_media_name,
            variant_label=variant_label,
        )

    def plain_archive_output_name(self, folder_path, part_index):
        return f"{Path(folder_path).name}_plain.7z.{int(part_index):03d}"

    def export_plain_archive_volume(self, source, final_out_dir, folder_path, part_index, part_count, progress_value=None):
        source = Path(source)
        target = unique_path(Path(final_out_dir) / self.plain_archive_output_name(folder_path, part_index))
        try:
            if progress_value is not None:
                self.report_progress(progress_value, tr("worker.export_plain_archive_volume.text_bffe9badb1", value1=part_index, value2=part_count, value3=source.name))
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            if not target.exists() or target.stat().st_size != source.stat().st_size:
                self.log(tr("worker.export_plain_archive_volume.text_c4c3e4aa5b", value1=target.name))
                self.mark_failure_reason(tr("worker.export_plain_archive_volume.text_ac6b547724", value1=source.name))
                return False
            self.log(tr("worker.export_plain_archive_volume.text_9ebe052555", value1=target.name))
            return True
        except Exception as e:
            self.log(tr("worker.export_plain_archive_volume.text_32bc162d4e", value1=source.name, value2=e))
            self.mark_failure_reason(tr("worker.export_plain_archive_volume.text_e0867a3264", value1=source.name, value2=e))
            return False

    def run(self):
        processed_folders = 0
        skipped_folders = 0
        generated_count = 0
        failed_volumes = 0
        fatal_error = None
        output_delta = {"file_count": 0, "dir_count": 0, "total_size": 0, "has_output": False}
        temp_pack_dir = None
        final_out_dir = Path(self.output_dir)

        try:
            self.report_progress(0, tr("pack.progress.preparing"))
            temp_pack_dir = create_task_temp_dir("pack", final_out_dir)
            media_dir = Path(self.media_pool_dir)
            if paths_overlap(temp_pack_dir, final_out_dir):
                raise RuntimeError(tr("worker.run.text_5c95edcca1"))
            final_out_dir.mkdir(parents=True, exist_ok=True)
            output_before = collect_output_inventory(final_out_dir)

            self.log(tr("worker.run.text_d422ba2f9a"))
            self.log(tr("worker.run.text_f20c1616c8"))
            self.log(tr("worker.run.text_687cd28019", value1=len(self.folder_queue)))
            self.log(tr("worker.run.text_4f432b2f12", value1=final_out_dir))
            self.log(tr("worker.run.text_0f7dc9ca1c", value1=media_dir))
            self.log(tr("worker.run.text_0077af7b55", value1=temp_pack_dir))
            self.log(tr("worker.run.text_018b382d41", value1=self.volume_size))
            self.log(tr("worker.run.text_6ea93e82df"))
            self.log(tr("worker.run.text_b03b2afbd3", value1=self.compression_level))
            self.log(tr("worker.run.text_a1070ae6d4", value1=self.compression_method))
            self.log(tr("worker.run.text_5f2f2661eb", value1=self.dictionary_size))
            self.log(tr("worker.run.text_7512b34193", value1=self.word_size))
            self.log(tr("worker.run.text_d41b2563dc", value1=self.solid_block_size))
            self.log(tr("worker.run.text_e89fe17bb1", value1=self.thread_count))
            self.log(tr("worker.run.text_690223da1a", value1=self.pack_layers))
            self.log(tr("worker.run.text_256d64bc00", value1=tr("worker.run.text_b2687030b2") if self.use_media_name else tr("worker.run.text_ca4227255c")))
            self.log(tr("worker.run.text_b133ef3bea", value1=tr("worker.run.text_d4e9ca3dd4") if self.should_export_plain_copy else tr("worker.run.text_6c14bd7f6f")))
            self.log(tr("worker.run.text_1f1277eb63", value1=tr("worker.run.text_d4e9ca3dd4") if self.remove_used_media else tr("worker.run.text_6c14bd7f6f")))

            if not media_dir.is_dir():
                self.log(tr("worker.run.text_d4ce2c6aa9"))
                self.mark_failure_reason(tr("worker.run.text_46b92330b4", value1=media_dir), "media_pool")
                return
            media_files = collect_disguise_media_files(media_dir)
            if not media_files:
                self.log(tr("worker.run.text_9fc0630aa5"))
                self.mark_failure_reason(tr("worker.run.text_d6df4de9a6"), "media_pool")
                return
            self.log(tr("worker.run.text_a7d34cc599", value1=len(media_files)))
            if self.remove_used_media:
                valid_folder_count = sum(1 for item in self.folder_queue if Path(item).is_dir())
                minimum_required_media = valid_folder_count * self.minimum_media_uses_per_folder()
                if len(media_files) < minimum_required_media:
                    detail = tr("worker.run.text_bcf529868d", value1=minimum_required_media, value2=len(media_files))
                    self.log(tr("worker.run.text_b088e19c94", value1=detail))
                    self.mark_failure_reason(detail, "media_pool")
                    return
                self.log(tr("worker.run.text_e2af975ea3", value1=minimum_required_media))

            self.log(tr("worker.run.text_ce508ee53d"))
            if self.onion_encrypt:
                self.log(tr("worker.run.text_9730908ce3", value1=self.onion_key_mode_label()))
                if self.onion_key_mode in {"image", "image+password"}:
                    image_key = Path(self.image_key_path)
                    if not image_key.is_file():
                        self.log(tr("worker.run.text_53c5cda09a"))
                        self.mark_failure_reason(tr("worker.run.text_29af76ade0", value1=image_key), "onion")
                        return
                    self.log(tr("worker.run.text_6c0d2cb9a7", value1=image_key))
                if self.onion_key_mode == "image+password" and not self.password:
                    self.log(tr("worker.run.text_15dad68157"))
                    self.mark_failure_reason(tr("worker.run.text_39cb755562"), "onion")
                    return
                self.log(tr("worker.run.text_f56ef0f7b5"))
            else:
                self.log(tr("worker.run.text_680dc32ce7"))

            for folder_index, folder_str in enumerate(self.folder_queue, 1):
                folder_path = Path(folder_str)
                folder_base = 5 + int(((folder_index - 1) / max(1, len(self.folder_queue))) * 85)
                folder_done = 5 + int((folder_index / max(1, len(self.folder_queue))) * 85)
                self.report_progress(folder_base, tr("worker.run.text_c5133a5d5c", value1=folder_index, value2=len(self.folder_queue), value3=folder_path.name))
                if not folder_path.is_dir():
                    skipped_folders += 1
                    self.log(tr("worker.run.text_62948324cd", value1=folder_index, value2=len(self.folder_queue), value3=folder_path))
                    self.mark_failure_reason(tr("worker.run.text_14ec60bfbe", value1=folder_path), "folder_missing")
                    continue

                processed_folders += 1
                package_id = new_package_id() if self.onion_encrypt else ""
                self.log(tr("worker.run.text_c4d5e967da", value1=folder_index, value2=len(self.folder_queue), value3=folder_path.name))
                self.log(tr("worker.run.text_17cc79b3a1", value1=folder_path))
                self.log(tr("worker.run.text_37d10fd252", value1=format_bytes(folder_size(folder_path))))
                if self.onion_encrypt:
                    self.log(tr("worker.run.text_c8043ded1c", value1=package_id))

                folder_key = hashlib.sha1(str(folder_path.resolve(strict=False)).encode("utf-8", "replace")).hexdigest()[:10]
                folder_temp = temp_pack_dir / f"{folder_index:03d}_{folder_path.name[:80]}_{folder_key}"
                folder_temp.mkdir(parents=True, exist_ok=True)

                self.log(tr("worker.run.text_2a2d66e0e7"))
                self.report_progress(folder_base + 2, tr("worker.run.text_3b12689ea5", value1=folder_path.name))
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
                    self.log(tr("worker.run.text_df07a47203"))
                    self.mark_failure_reason(tr("worker.run.text_ed77093d60", value1=folder_path.name), "compression")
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
                    self.log(tr("worker.run.text_6e67e2d084"))
                    if self.run_command(cmd_plain_7z):
                        plain_volumes = sorted(list(folder_temp.glob(f"{folder_path.name}_plain.7z.*")))
                        if plain_volumes:
                            self.log(tr("worker.run.text_787a5e481e", value1=len(plain_volumes)))
                        else:
                            self.log(tr("worker.run.text_c7142746bb"))
                            self.mark_failure_reason(tr("worker.run.text_a8b83634ee", value1=folder_path.name))
                    else:
                        self.log(tr("worker.run.text_3363a1c484"))

                total_vols = len(volumes)
                if total_vols == 0:
                    self.log(tr("worker.run.text_f80665fc37"))
                    self.mark_failure_reason(tr("worker.run.text_6fbf5385ab", value1=folder_path.name), "compression")
                    continue
                self.log(tr("worker.run.text_06f1254285", value1=total_vols))

                if self.remove_used_media:
                    required_media = self.required_media_uses_for_folder(total_vols, len(plain_volumes))
                    self.log(tr("worker.run.text_4043239bde", value1=required_media, value2=len(media_files)))
                    if len(media_files) < required_media:
                        detail = (
                            tr("worker.run.text_cfff1ba86c", value1=folder_path.name, value2=required_media, value3=len(media_files))
                        )
                        self.log(tr("worker.run.text_62bb52cf43", value1=detail))
                        self.mark_failure_reason(detail)
                        failed_volumes += total_vols
                        continue

                for plain_idx, plain_vol in enumerate(plain_volumes, 1):
                    plain_base = folder_base + int((plain_idx - 1) / max(1, len(plain_volumes)) * max(1, folder_done - folder_base - 4)) + 4
                    if not self.export_plain_archive_volume(
                        plain_vol,
                        final_out_dir,
                        folder_path,
                        plain_idx,
                        len(plain_volumes),
                        plain_base,
                    ):
                        failed_volumes += 1

                for idx, vol in enumerate(volumes, 1):
                    current_file = vol
                    self.log(tr("worker.run.text_ccf09d2b75", value1=idx, value2=total_vols, value3=vol.name))
                    volume_base = folder_base + int((idx - 1) / max(1, total_vols) * max(1, folder_done - folder_base - 4)) + 4
                    volume_done = folder_base + int(idx / max(1, total_vols) * max(1, folder_done - folder_base - 4)) + 4
                    self.report_progress(volume_base, tr("worker.run.text_eb52421b63", value1=idx, value2=total_vols, value3=vol.name))
                    volume_ok = True

                    for layer in range(1, self.pack_layers + 1):
                        self.log(tr("worker.run.text_cca17178ae", value1=layer, value2=self.pack_layers))
                        layer_base = volume_base + int((layer - 1) / max(1, self.pack_layers) * max(1, volume_done - volume_base))
                        layer_done = volume_base + int(layer / max(1, self.pack_layers) * max(1, volume_done - volume_base))
                        self.report_progress(layer_base, tr("worker.run.text_e1fce78705", value1=layer, value2=self.pack_layers, value3=vol.name))
                        if layer > 1:
                            nested_name = f"nested_L{layer}_{idx}"
                            nested_target = folder_temp / f"{nested_name}.7z"
                            cmd_nest = [self.sz_path, "a", "-t7z", "-mx0"]
                            if self.password and not self.onion_encrypt:
                                cmd_nest.extend([f"-p{self.password}", "-mhe=on"])
                            cmd_nest.extend([str(nested_target), str(current_file)])

                            if not self.run_command(cmd_nest):
                                self.log(tr("worker.run.text_0559c247d0", value1=layer))
                                self.mark_failure_reason(tr("worker.run.text_f9bed7068a", value1=layer, value2=vol.name))
                                volume_ok = False
                                break
                            try:
                                current_file.unlink(missing_ok=True)
                            except Exception as e:
                                self.log(tr("worker.run.text_3cbb8d51b1", value1=e))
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
                                    self.export_plain_archive_volume(
                                        current_file,
                                        final_out_dir,
                                        folder_path,
                                        idx,
                                        total_vols,
                                        layer_base + max(1, (layer_done - layer_base) // 5),
                                    )
                                self.report_progress(layer_base + max(1, (layer_done - layer_base) // 3), tr("worker.run.text_c15d041b09", value1=vol.name))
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
                                    tr("worker.run.text_c15d041b09", value1=vol.name),
                                    compression,
                                )
                                media_used_successfully = True
                                self.log(tr("worker.run.text_d9c229d556", value1=layer, value2=final_target.name))
                                if media_used_successfully:
                                    self.remove_used_media_file(media)
                                try:
                                    current_file.unlink(missing_ok=True)
                                except Exception as e:
                                    self.log(tr("worker.run.text_a1cde37052", value1=e))
                            except Exception as e:
                                if media_used_successfully:
                                    self.remove_used_media_file(media)
                                self.log(tr("worker.run.text_8ff3813bb2", value1=layer, value2=e))
                                self.mark_failure_reason(tr("worker.run.text_5733fafdfa", value1=layer, value2=vol.name, value3=e))
                                volume_ok = False
                                break
                        else:
                            zip_target = folder_temp / f"wrap_L{layer}_{idx}.zip"
                            self.report_progress(layer_base + max(1, (layer_done - layer_base) // 3), tr("worker.run.text_a55901c0ae", value1=vol.name))
                            if not self.run_command([self.sz_path, "a", "-tzip", "-mx0", str(zip_target), str(current_file)]):
                                self.log(tr("worker.run.text_c4bfd9364d", value1=layer))
                                self.mark_failure_reason(tr("worker.run.text_41083fbc6c", value1=layer, value2=vol.name), "zip")
                                volume_ok = False
                                break
                            try:
                                current_file.unlink(missing_ok=True)
                            except Exception as e:
                                self.log(tr("worker.run.text_45e1ac7ffe", value1=e))

                            try:
                                final_target = unique_path(final_target)
                                self.report_progress(layer_base + max(1, (layer_done - layer_base) * 2 // 3), tr("worker.run.text_0665c8ea23", value1=vol.name))
                                if not self.binary_concat_with_progress(
                                    media,
                                    zip_target,
                                    final_target,
                                    layer_base + max(1, (layer_done - layer_base) * 2 // 3),
                                    layer_done,
                                    tr("worker.run.text_0665c8ea23", value1=vol.name),
                                ):
                                    self.log(tr("worker.run.text_bdf4c4c0f9", value1=layer))
                                    self.mark_failure_reason(tr("worker.run.text_5c10d3bc86", value1=layer, value2=vol.name), "media")
                                    volume_ok = False
                                    break
                                self.log(tr("worker.run.text_803073547d", value1=layer, value2=final_target.name))
                                self.remove_used_media_file(media)
                            except Exception as e:
                                self.log(tr("worker.run.text_18ddf29eba", value1=layer, value2=e))
                                self.mark_failure_reason(tr("worker.run.text_91b5f608bd", value1=layer, value2=vol.name, value3=e), "media")
                                volume_ok = False
                                break
                            finally:
                                try:
                                    zip_target.unlink(missing_ok=True)
                                except Exception:
                                    pass
                        current_file = final_target
                        self.report_progress(layer_done, tr("worker.run.text_46a1cd2c24", value1=layer, value2=self.pack_layers, value3=vol.name))

                    if volume_ok:
                        generated_count += 1
                        self.report_progress(volume_done, tr("worker.run.text_2a058831fd", value1=idx, value2=total_vols, value3=vol.name))
                    else:
                        failed_volumes += 1

            output_after = collect_output_inventory(final_out_dir)
            output_delta = compare_output_inventory(output_before, output_after)

            self.log(tr("worker.run.text_304dfd3b10"))
            self.report_progress(94, tr("worker.run.text_f988cc521a"))
            cleanup_task_temp_dir(temp_pack_dir, final_out_dir)
            temp_pack_dir = None
            self.log(tr("worker.run.text_a27753c637"))
            self.report_progress(98, tr("worker.run.text_1aeb56688d"))
        except Exception as e:
            fatal_error = e
            self.mark_failure_reason(tr("worker.run.text_b24609c31a", value1=e), "exception")
            self.log(tr("worker.run.text_cc11f48b76", value1=e))
        finally:
            if temp_pack_dir is not None:
                try:
                    cleanup_task_temp_dir(temp_pack_dir, final_out_dir)
                except Exception as e:
                    self.log(tr("worker.run.text_67d6e6719a", value1=e))
            self.log(tr("worker.run.text_4aa2925606"))
            self.log(
                tr("worker.run.text_4ea1783e2c", value1=processed_folders, value2=skipped_folders, value3=generated_count, value4=failed_volumes)
            )
            self.log(
                tr("worker.run.text_eb4077f1e8", value1=output_delta['file_count'], value2=output_delta['dir_count'], value3=format_bytes(output_delta['total_size']))
            )
            if generated_count > 0 and not output_delta.get("has_output"):
                self.mark_failure_reason(tr("worker.run.text_d50a7c1f32"), "no_output")
            if processed_folders == 0 and skipped_folders > 0:
                self.mark_failure_reason(tr("worker.run.text_cdbd0cdd06"), "folder_missing")

            failure_reasons = self.summarize_failure_reasons()
            reason_text = "；".join(failure_reasons[:5])
            if failure_reasons:
                self.log(tr("worker.run.text_6e6d7f075f") + reason_text + "。")

            if fatal_error:
                detail = self.with_environment_hint(reason_text or tr("worker.run.text_b24609c31a", value1=fatal_error))
                self.result_status = "failed"
                self.result_reason = detail
                self.result_message = self.classify_result_message("failed", detail)
                self.log(tr("worker.run.text_5b83797e9c", value1=detail))
            elif generated_count > 0 and failed_volumes > 0:
                detail = self.with_environment_hint(tr("worker.run.text_f8f784e7aa", value1=reason_text) if reason_text else tr("worker.run.text_74e4057af0"))
                self.result_status = "partial"
                self.result_reason = detail
                self.result_message = self.classify_result_message("partial", detail)
                self.log(tr("worker.run.text_2901859b61", value1=detail))
            elif output_delta.get("has_output") and generated_count > 0:
                if failure_reasons:
                    detail = self.with_environment_hint(tr("worker.run.text_d119156a9d", value1=reason_text))
                    self.result_status = "partial"
                    self.result_reason = detail
                    self.result_message = self.classify_result_message("partial", detail)
                    self.log(tr("worker.run.text_04e601c3ba", value1=detail))
                else:
                    self.result_status = "success"
                    self.result_reason = tr("worker.run.text_9d2d9403a4")
                    self.result_message = self.classify_result_message("success")
                    self.log(tr("worker.run.text_a046388fd8"))
            else:
                detail = self.with_environment_hint(reason_text or tr("worker.run.text_a7fe56e4df"))
                self.result_status = "failed"
                self.result_reason = detail
                self.result_message = self.classify_result_message("failed", detail)
                self.log(tr("worker.run.text_5b83797e9c", value1=detail))
            self.log("=" * 40)
            self.report_progress(100, self.result_message)
            self.finished_job.emit()
