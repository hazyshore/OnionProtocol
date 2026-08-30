from .card_detector import CARD_MARKERS, detect_card
from .dependency_reader import extract_requirements_from_card, extract_required_guids_from_card
from .dependency_analysis import analyze_card_mod_dependencies, dependency_resolution_label, dependency_resolution_note, dependency_source_label
from .models import DependencyCheckResult, DependencyResolution, KoiCardInfo, MaterialShaderRequirement, MaterialShaderResolution, ModRequirement, PngPayload, ZipmodInfo, ZipmodScanResult
from .material_shader_resolver import MaterialShaderResolver, extract_material_shader_requirements_from_card, read_material_editor_shaders_from_zipmod
from .paths import derive_game_paths, detect_game_type, expected_game_executable, path_status, validate_game_root, validate_game_root_pair, validate_mod_repository
from .png_reader import PNG_SIGNATURE, file_sha256, find_png_extra, is_png, read_png_payload
from .safe_writer import backup_file, copy_files_preserve_names
from .zipmod_reader import parse_manifest_xml, read_zipmod_manifest, save_zipmod_index, scan_zipmods, scan_zipmods_result, zipmod_index_to_jsonable
from .zipmod_cache import (
    ZipmodGlobalIndexBuildResult,
    ZipmodGlobalSourceResult,
    ZipmodAuthorOrganizeResult,
    ZipmodCacheClearResult,
    ZipmodUnusedMoveResult,
    ZipmodUnusedMoveSourceResult,
    build_global_zipmod_index,
    clear_zipmod_cache,
    clear_zipmod_cache_detail,
    clear_zipmod_global_index,
    configure_zipmod_cache_dir,
    default_cache_path,
    load_global_zipmod_scan,
    load_global_zipmod_scan_for_guids,
    load_global_zipmod_status,
    load_global_zipmod_compatibility_status,
    load_global_zipmod_preview_rows,
    add_zipmods_to_global_index,
    organize_zipmods_by_author_from_global_index,
    scan_zipmods_result_cached,
)
from .zipmod_compatibility import (
    ZipmodCompatibilityIssue,
    ZipmodCompatibilityReport,
    ZipmodCompatibilitySourceReport,
    analyze_zipmod_compatibility,
)
from .unused_mod_archive import (
    CardDependencyCacheRecord,
    ZipmodContentProfile,
    UnusedModCandidate,
    UnusedModAnalysisSourceResult,
    UnusedModAnalysisResult,
    UnusedModArchiveItem,
    UnusedModArchiveBatch,
    analyze_unused_zipmods,
    archive_selected_zipmods,
    list_unused_archive_batches,
    restore_unused_archive_batch,
)
from .zipmod_remote import (
    SideloaderDirectoryEntry,
    ZipmodRemoteLink,
    ZipmodRemoteScrapeResult,
    ZipmodRemoteSource,
    list_zipmod_remote_sources,
    parse_sideloader_autoindex,
    parse_size_text,
    query_zipmod_remote_links,
    scrape_sideloader_source,
    upsert_zipmod_remote_links,
    upsert_zipmod_remote_source,
)
from .cloud_mirror import (
    CloudMirrorConfig,
    CloudMirrorDownloadResult,
    CloudMirrorEntry,
    CloudMirrorError,
    CloudMirrorResolveResult,
    cloud_config_to_dict,
    download_cloud_mirror_entry,
    get_cloud_member_status,
    normalize_cloud_config,
    request_cloud_mirror_download_url,
    resolve_cloud_mirror_guids,
)
from .mod_updater import (
    ModUpdateSource,
    ModUpdateContentHash,
    ModUpdateCondition,
    ModUpdateManifest,
    ModUpdateRemoteFile,
    ModUpdateItem,
    ModUpdateTask,
    ModUpdatePlan,
    ModUpdateBatchItem,
    ModUpdateBatch,
    ModUpdateTransferControl,
    fetch_update_sources,
    parse_update_manifest,
    manifest_applies,
    list_remote_files,
    build_update_task,
    discover_mod_updates,
    apply_mod_update,
    restore_mod_update_batch,
    list_mod_update_batches,
    delete_mod_update_batch,
    resume_mod_update_batch,
    cleanup_mod_update_staging,
)
from .mod_update_sources import (
    SourceDescriptor,
    UpdateSourceAdapter,
    ArchiveSourceAdapter,
    CsbS3SourceAdapter,
    HttpFtpSourceAdapter,
    MegacmdAdapter,
    create_source_adapter,
    describe_source,
    redact_source_url,
    source_kind,
    source_ref,
)
from .mod_update_index import (
    RemoteIndexFile,
    RemoteIndexPack,
    RemoteModUpdateIndex,
    build_remote_mod_update_index,
    write_remote_mod_update_index,
)
from .mod_update_mirror import (
    DEFAULT_MOD_UPDATE_MIRROR_URL,
    ModUpdateMirrorError,
    MirrorCatalog,
    discover_mod_updates_from_mirror,
)

from .card_conversion import (
    CharacterCardConversionReport,
    apply_character_card_game_conversion,
    build_character_card_conversion_report,
    convert_character_card_game,
    inspect_character_card_game_conversion,
)
from .plugin_compat import PluginCompatibilityReport, build_plugin_compatibility_report
from .plugin_manager import (
    PluginDeclaration,
    PluginDependency,
    PluginFileRecord,
    PluginInstallItem,
    PluginInstallPlan,
    PluginManagerError,
    PluginOperationBatch,
    PluginOperationItem,
    PluginScanResult,
    apply_plugin_install,
    archive_plugins,
    configured_plugin_paths,
    discover_plugin_files,
    list_plugin_operation_batches,
    prepare_plugin_install,
    restore_plugin_operation_batch,
    scan_plugins,
    set_plugins_enabled,
)
from .plugin_cloud_catalog import (
    CloudArtifact,
    CloudPluginDependency,
    CloudPluginPackage,
    CloudPluginRelease,
    PluginCatalog,
    PluginCloudCatalogError,
    PluginCloudConfig,
    fetch_plugin_catalog,
)
from .plugin_environment_profile import (
    PluginEnvironmentComponentHealth,
    PluginEnvironmentHealth,
    PluginEnvironmentProfile,
    PluginEnvironmentProfileComponent,
    PluginEnvironmentProfileError,
    PluginEnvironmentProfileFile,
    check_environment_profile,
    parse_environment_profiles,
)
from .plugin_submission import (
    PluginSubmissionDraft,
    PluginSubmissionError,
    PluginSubmissionFile,
    PluginSubmissionReceipt,
    PluginSubmissionScan,
    PluginUploadBatch,
    PluginUploadBatchReceipt,
    discard_plugin_upload_batch,
    discard_plugin_submission_draft,
    get_plugin_submission_capabilities,
    prepare_plugin_upload_directory,
    prepare_plugin_submission,
    submit_plugin_upload_batch,
    submit_plugin_submission,
)
from .plugin_version_plan import (
    CloudPluginInstallPlan,
    PluginReceipt,
    PluginReceiptFile,
    PluginVersionPlanError,
    apply_cloud_plugin_install,
    load_plugin_receipt,
    prepare_cloud_plugin_install,
)
from .character_data import KoiCharacterData, KoiCharacterEditInfo, SaveCharacterResult, load_character_edit_info, save_low_risk_character_fields
from .kkex_data import (
    EmbeddedImage,
    KKExAnalysis,
    KKExPlugin,
    KSOXTexture,
    KSOXTextureReplacement,
    MaterialTexture,
    MaterialTextureReplacement,
    TextureWriteReport,
    analyze_kkex,
    apply_kkex_texture_replacements,
    apply_ksox_texture_replacements,
    apply_material_texture_replacements,
    detect_image_format,
    image_dimensions,
    extract_embedded_images,
)
from .g_pack_baseline import GuidBaseline, GuidBaselineHit, load_guid_baseline
from .personality import PersonalityOption, personality_options, personality_name, personality_display, coerce_personality_id, normalize_game_key, game_label, personality_id_range, is_personality_id_allowed

from .coordinate_data import (
    KoiCoordinateInfo,
    coordinate_info_json,
    export_coordinate_info_json,
    load_coordinate_info,
)

from .inspector import (
    character_block_overview,
    character_inspection_dict,
    character_inspection_json,
    export_character_inspection_json,
    preview_low_risk_diff,
    diff_to_text,
)


from .resource_reader import (
    ZipEntrySummary,
    ZipmodResourceReport,
    inspect_zipmod_resources,
    resource_report_to_json,
    resource_report_to_text,
    save_resource_report,
)


from .unity_asset_reader import (
    UnityObjectSummary,
    UnityBundleSummary,
    UnityZipmodAssetReport,
    inspect_zipmod_unity_assets,
    save_unity_asset_report,
    unity_asset_report_to_json,
    unity_asset_report_to_text,
    unitypy_status,
)

from .asset_exporter import (
    UnityExportedAsset,
    UnityAssetExportReport,
    MaterialPreviewAsset,
    MaterialPreviewReport,
    export_zipmod_unity_previews,
    export_zipmod_material_preview_package,
    material_preview_report_to_json,
    material_preview_report_to_text,
    save_material_preview_report,
    save_unity_export_report,
    unity_export_report_to_json,
    unity_export_report_to_text,
)


from .obj_preview import ObjMesh, ObjFace, load_obj_mesh, obj_mesh_summary_text

from .card_resource_linker import (
    CardResourceLink,
    CardResourceLinkReport,
    build_card_resource_link_report,
    card_resource_link_report_to_json,
    card_resource_link_report_to_text,
    save_card_resource_link_report,
)

from .scene_data import (
    EmbeddedSceneCharacter,
    KoiSceneInfo,
    SceneEnvironmentSummary,
    SceneHeaderInfo,
    SceneObjectSummary,
    analyze_scene_mod_dependencies,
    export_scene_info_json,
    extract_scene_characters,
    extract_scene_zipmod_requirements,
    inspect_scene_card,
    inspect_scene_card_process_job,
    is_scene_card_file,
    scene_dependency_report_to_text,
    scene_info_json,
    scene_info_to_text,
)

from .scene_timeline import (
    SceneAutoMotionInfo,
    SceneTimelineInfo,
    analyze_scene_auto_motion,
    analyze_scene_timeline_bytes,
    format_timeline_duration,
    inspect_scene_auto_motion,
    inspect_scene_timeline,
    inspect_scene_timeline_stream,
    timeline_filename_token,
)

from .timeline_organizer import (
    DEFAULT_TIMELINE_FILENAME_TEMPLATE,
    TimelineRenameOptions,
    TimelineRenamePlan,
    TimelineRenamePlanEntry,
    TimelineRenameResult,
    apply_timeline_rename_plan,
    build_timeline_rename_plan,
    load_timeline_rename_manifest,
    recover_timeline_rename_manifest,
    render_timeline_filename,
    undo_timeline_rename_manifest,
)


from .backup_manager import (
    KoiBackupInfo,
    find_card_backups,
    restore_backup_to_target,
)

from .batch_tools import (
    BatchKoiItem,
    BatchKoiReport,
    batch_available_mod_paths,
    copy_batch_available_mods,
    batch_report_to_json,
    batch_report_to_text,
    build_batch_koi_report,
    enrich_batch_report_details,
    iter_batch_png_files,
    save_batch_report_csv,
    save_batch_report_json,
    save_batch_report_text,
)

from .share_package import SharePackageResult, build_share_package, build_multi_card_share_package, dependency_report_text, share_package_summary

from .component_locator import (
    CardComponentCandidate,
    CardComponentPreviewReport,
    build_card_component_preview_report,
    component_preview_report_to_json,
    component_preview_report_to_text,
    save_component_preview_report,
)

from .clothes_component_analyzer import (
    ClothesColor,
    ChaClothesComponentInfo,
    DynamicBoneInfo,
    NormalDataInfo,
    ClothesComponentDirectoryReport,
    analyze_clothes_component_directory,
    clothes_component_report_to_json,
    clothes_component_report_to_text,
    save_clothes_component_report,
)

# Phase 4 enhanced 3D preview helpers
from .gltf_preview import (
    PreviewScene,
    PreviewSceneMesh,
    preview_scene_from_obj_paths,
    export_obj_paths_to_glb,
    load_glb_preview_scene,
)

from .character_assembly import (
    GameBaseResourceCandidate,
    GameBaseResourceIndex,
    ProceduralBodyReport,
    ApproximateAssemblyReport,
    scan_game_base_resources,
    generate_procedural_base_body,
    build_approximate_assembly,
    base_resource_index_to_text,
    assembly_report_to_text,
    assembly_report_to_json,
    save_assembly_report,
)


from .game_resource_index import (
    GameBaseAssetObject,
    GameBaseBundleCandidate,
    GameBaseResourceLibrary,
    GameBasePreviewExportItem,
    GameBasePreviewExportReport,
    default_game_resource_cache_path,
    scan_game_resource_library,
    save_game_resource_library,
    load_game_resource_library,
    game_resource_library_to_text,
    export_game_base_preview_meshes,
    game_base_preview_export_report_to_json,
    game_base_preview_export_report_to_text,
    save_game_base_preview_export_report,
)

from .character_preview import (
    CharacterPreviewPart as CharacterAutoPreviewPart,
    CharacterAutoPreviewReport,
    CharacterSmartPreviewReport,
    build_character_auto_preview,
    build_character_smart_preview,
    character_auto_preview_report_to_json,
    character_auto_preview_report_to_text,
    character_smart_preview_report_to_json,
    character_smart_preview_report_to_text,
    save_character_auto_preview_report,
    save_character_smart_preview_report,
)

from .game_profiles import KoiGameProfile, KK_PROFILE, KKS_PROFILE, get_game_profile, detect_profile_from_header
from .chalist_parser import ChaListData, ChaListEntry, parse_chalist_bytes, parse_chalist_file, chalist_to_json
from .base_resource_index import (
    BaseResourceIndex,
    BaseResourceIndexBuildResult,
    build_base_resource_index,
    save_base_resource_index,
    base_resource_index_to_text as precise_base_resource_index_to_text,
)
from .face_style_parser import ParsedFacePupil, ParsedFaceMakeup, ParsedFaceStyle, parse_face_style
from .custom_coordinate_parser import ParsedHair, ParsedCustom, ParsedCoordinateSet, ParsedCoordinate, ParsedCharacterIds, parse_custom_block, parse_custom_hair, parse_coordinate_block, parse_coordinate_set, parse_character_card_ids
from .base_asset_resolver import ResolvedKoiResource, CharacterResourceResolveReport, resolve_parsed_character_resources, resolve_character_card_resources, character_resource_report_to_json, character_resource_report_to_text, save_character_resource_report

from .base_bundle_locator import (
    PreciseUnityObject,
    PreciseBundleTargetReport,
    PreciseBundleLocateReport,
    locate_character_base_assets,
    resolve_main_ab_path,
    precise_bundle_locate_report_to_json,
    precise_bundle_locate_report_to_text,
    save_precise_bundle_locate_report,
)

from .precise_asset_exporter import (
    PreciseExportedAsset,
    PreciseTargetExportReport,
    PreciseAssetExportReport,
    export_precise_character_assets,
    precise_asset_export_report_to_json,
    precise_asset_export_report_to_text,
    save_precise_asset_export_report,
)

from .character_preview_builder import (
    CharacterPreviewPart as CharacterPreviewBuildPart,
    CharacterPreviewBuildReport,
    build_character_preview_from_precise_export,
    character_preview_report_to_json,
    character_preview_report_to_text,
    save_character_preview_report,
)

# Backward-compatible public name.  The two preview pipelines have different
# part schemas, so explicit aliases are exported above for unambiguous imports.
CharacterPreviewPart = CharacterPreviewBuildPart

from .character_preview_assembler import (
    PreviewTransform,
    CharacterPreviewAssemblyPart,
    CharacterPreviewAssemblyReport,
    assemble_character_preview_scene,
    load_character_preview_assembly,
    character_preview_assembly_report_to_json,
    character_preview_assembly_report_to_text,
    save_character_preview_assembly_report,
)

from .precise_mapping_verifier import (
    MappingCheckItem,
    PreciseMappingVerificationReport,
    verify_precise_mapping,
    precise_mapping_verification_to_json,
    precise_mapping_verification_to_text,
    save_precise_mapping_verification_report,
)

from .precise_chara_index import (
    PreciseIndexAsset,
    PreciseIndexEntry,
    PreciseAssetGroup,
    PreciseCardAssetSlot,
    PreciseCardAssetReport,
    PreciseCharaIndex,
    build_precise_card_asset_report,
    precise_card_asset_report_to_json,
    precise_card_asset_report_to_text,
    save_precise_card_asset_report,
)

from .chara_upack_index import (
    CharaUpackAsset,
    CharaUpackFamily,
    CharaUpackIndex,
    build_chara_upack_index,
    chara_upack_index_to_json,
    chara_upack_index_to_text,
    save_chara_upack_index,
)

from .preview_material_map import (
    PreviewTextureCandidate,
    PreviewMaterialCandidate,
    PreviewRendererMaterialEntry,
    PreviewMaterialMap,
    build_preview_material_map,
    preview_material_map_to_json,
    preview_material_map_to_text,
    save_preview_material_map,
)
