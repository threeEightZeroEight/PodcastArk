-- ============================================================
-- PodcastArk MySQL 建表快照
-- 仅供首次建库参考，schema 的权威定义为 Alembic migration。
-- 任何 schema 变更走 Alembic，不要直接改动本文件。
-- ============================================================

CREATE DATABASE IF NOT EXISTS podcastark CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE podcastark;

-- 见 docs/PodcastArk 具体实现文档.md §4.1 与代数 spec 2.1
-- 完整表结构（含补充列）由 Alembic 初始 migration 落地，此处仅占位说明。