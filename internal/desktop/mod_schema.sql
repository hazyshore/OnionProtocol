CREATE TABLE IF NOT EXISTS zipmod_cache (
    root TEXT NOT NULL,
    path TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    mtime REAL NOT NULL,
    size INTEGER NOT NULL,
    ok INTEGER NOT NULL,
    payload TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY(root, path)
);
CREATE INDEX IF NOT EXISTS idx_zipmod_cache_root ON zipmod_cache(root);

CREATE TABLE IF NOT EXISTS zipmod_global_sources (
    source_key TEXT PRIMARY KEY,
    source_label TEXT NOT NULL,
    game TEXT NOT NULL,
    source_root TEXT NOT NULL,
    source_root_key TEXT NOT NULL,
    total_valid INTEGER NOT NULL DEFAULT 0,
    duplicate_count INTEGER NOT NULL DEFAULT 0,
    bad_file_count INTEGER NOT NULL DEFAULT 0,
    warnings TEXT NOT NULL DEFAULT '[]',
    duplicates TEXT NOT NULL DEFAULT '[]',
    bad_files TEXT NOT NULL DEFAULT '[]',
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_zipmod_global_sources_root ON zipmod_global_sources(source_root_key);

CREATE TABLE IF NOT EXISTS mod_check_card_cache (
    path_key TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    file_type TEXT NOT NULL,
    parser_version INTEGER NOT NULL,
    requirements_json TEXT NOT NULL DEFAULT '[]',
    shaders_json TEXT NOT NULL DEFAULT '[]',
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS zipmod_global_index (
    source_key TEXT NOT NULL,
    guid TEXT NOT NULL,
    primary_guid TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT '',
    author TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    game TEXT NOT NULL DEFAULT '',
    schema_ver TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT '',
    relative_path TEXT NOT NULL DEFAULT '',
    file_name TEXT NOT NULL DEFAULT '',
    file_size INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 0,
    source_root TEXT NOT NULL DEFAULT '',
    migration_guids TEXT NOT NULL DEFAULT '[]',
    manifest_path TEXT NOT NULL DEFAULT '',
    assetbundle_count INTEGER NOT NULL DEFAULT 0,
    texture_file_count INTEGER NOT NULL DEFAULT 0,
    thumbnail_count INTEGER NOT NULL DEFAULT 0,
    text_file_count INTEGER NOT NULL DEFAULT 0,
    list_file_count INTEGER NOT NULL DEFAULT 0,
    bundle_candidate_count INTEGER NOT NULL DEFAULT 0,
    total_entries INTEGER NOT NULL DEFAULT 0,
    total_uncompressed_size INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY(source_key, guid)
);
CREATE INDEX IF NOT EXISTS idx_zipmod_global_guid ON zipmod_global_index(guid);
CREATE INDEX IF NOT EXISTS idx_zipmod_global_primary_guid ON zipmod_global_index(primary_guid);
CREATE INDEX IF NOT EXISTS idx_zipmod_global_source_guid ON zipmod_global_index(source_key, guid);
CREATE INDEX IF NOT EXISTS idx_zipmod_global_source_primary_guid ON zipmod_global_index(source_key, primary_guid);

CREATE TABLE IF NOT EXISTS zipmod_global_compatibility (
    source_key TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS zipmod_duplicate_deep_analysis (
    path_key TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    analyzer_version INTEGER NOT NULL,
    payload TEXT NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_zipmod_duplicate_deep_analysis_updated
ON zipmod_duplicate_deep_analysis(updated_at);

CREATE TABLE IF NOT EXISTS zipmod_thumbnail_cache (
    path_key TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    extractor_version INTEGER NOT NULL,
    status TEXT NOT NULL,
    thumbnail_path TEXT NOT NULL DEFAULT '',
    source_kind TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_zipmod_thumbnail_cache_updated
ON zipmod_thumbnail_cache(updated_at);

CREATE TABLE IF NOT EXISTS zipmod_v3_card_dependencies (
    path_key TEXT PRIMARY KEY,
    file_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    parser_version INTEGER NOT NULL,
    guids TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS zipmod_v3_deep_comparison (
    path_key TEXT PRIMARY KEY,
    file_size INTEGER NOT NULL,
    mtime_ns TEXT NOT NULL,
    digest TEXT NOT NULL,
    objects INTEGER NOT NULL
);
