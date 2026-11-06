// PodcastArk 契约层 TypeScript 类型。
// 唯一事实源之一：与 openapi.yaml、models.py 严格对齐。
// CI 中由 openapi-typescript 重新生成并比对，本文档作为可直接 import 的等价物。

export type SearchMode = 'keyword' | 'semantic' | 'hybrid';

export type Stance = 'SUPPORT' | 'OPPOSE' | 'NEUTRAL' | 'MIXED';

export type InsufficientEvidenceReason =
  | 'INSUFFICIENT_CLAIMS'
  | 'LOW_CONFIDENCE'
  | 'NO_CITATIONS';

export type JobType =
  | 'COLLECT'
  | 'DOWNLOAD'
  | 'TRANSCRIBE'
  | 'ANALYZE'
  | 'INDEX'
  | 'PUBLISH_EVENT';

export type UserEventType = 'PLAY' | 'PAUSE' | 'SEEK' | 'COMPLETE' | 'COLLECT' | 'LIKE';

export type GraphNodeType = 'TOPIC' | 'PODCAST' | 'EPISODE' | 'SEGMENT' | 'CLAIM';

export type GraphEdgeType =
  | 'MENTIONS'
  | 'RELATED_TO'
  | 'SUPPORTS'
  | 'OPPOSES'
  | 'FROM_EPISODE';

export type RecommendationItemType = 'EPISODE' | 'SEGMENT';

export type JobStatus = 'PENDING' | 'RUNNING' | 'SUCCESS' | 'FAILED' | 'RETRYING';

// --- 搜索 ---

export interface TopicRef {
  id: string;
  name: string;
}

export interface ScoreSet {
  bm25?: number | null;
  vector?: number | null;
  rrf?: number | null;
}

export interface SearchHit {
  segment_id: string;
  episode_id: string;
  podcast_id: string;
  episode_title: string;
  podcast_title: string;
  text: string;
  highlight: string;
  start_ms: number;
  end_ms: number;
  audio_url: string;
  jump_url: string;
  topics: TopicRef[];
  scores: ScoreSet;
  reason: string;
}

export interface EpisodeMetadataSearchHit {
  episode_id: string;
  podcast_id: string;
  title: string;
  description: string;
  author?: string | null;
  category?: string | null;
  published_at?: string | null;
  duration_sec?: number | null;
  audio_url?: string | null;
  jump_url: string;
  bm25_score?: number | null;
}

export interface EpisodeMetadataSearchResponse {
  query: string;
  mode: 'metadata';
  total: number;
  total_is_exact: boolean;
  took_ms: number;
  page: number;
  page_size: number;
  has_next: boolean;
  items: EpisodeMetadataSearchHit[];
}

export interface CatalogResponse {
  items: { id: string; name: string; segment_count?: number; episode_count?: number }[];
  total: number;
  limit: number;
  offset: number;
  release_id?: string | null;
}

export interface SearchResponse {
  query: string;
  mode: SearchMode;
  took_ms: number;
  total: number;
  total_is_exact: boolean;
  result_window: number | null;
  page: number;
  page_size: number;
  has_next: boolean;
  items: SearchHit[];
}

// --- 推荐 ---

export interface RecommendationItem {
  item_type: RecommendationItemType;
  episode_id?: string | null;
  segment_id?: string | null;
  title: string;
  reason: string;
  score: number;
  start_ms?: number | null;
  end_ms?: number | null;
  jump_url?: string | null;
}

export interface RecommendationSection {
  type: string;
  title: string;
  items: RecommendationItem[];
}

export interface RecommendationResponse {
  sections: RecommendationSection[];
}

// --- 观点 ---

export interface Claim {
  claim_id: string;
  claim_text: string;
  evidence_text: string;
  stance: Stance;
  confidence: number;
  segment_id: string;
  episode_title: string;
  start_ms: number;
  end_ms: number;
  jump_url: string;
}

export interface StanceGroup {
  stance: Stance;
  summary: string;
  claims: Claim[];
}

export interface OpinionCandidateEvidence {
  claim_id: string;
  claim_text: string;
  evidence_text: string;
  segment_id: string;
  episode_id: string;
  podcast_id: string;
  episode_title?: string;
  start_ms: number;
  end_ms: number;
  jump_url: string;
  confidence: number; // extraction heuristic, not probability
}

export interface OpinionResponse {
  topic_id: string;
  topic_name: string;
  proposition?: string | null;
  insufficient_evidence: boolean;
  insufficient_evidence_reason?: InsufficientEvidenceReason | null;
  insufficient_evidence_detail?: string | null;
  candidate_evidence?: OpinionCandidateEvidence[];
  stances: StanceGroup[];
}

// --- 播放清单 ---

export interface PlaylistGenerateRequest {
  goal: string;
  duration_min: number;
  preferences: string[];
}

export interface PlaylistItem {
  order: number;
  segment_id: string;
  episode_title: string;
  start_ms: number;
  end_ms: number;
  summary: string;
  reason: string;
}

export interface PlaylistResponse {
  playlist_id: string;
  title: string;
  total_duration_min: number;
  items: PlaylistItem[];
}

// --- 问答 ---

export interface QARequest {
  question: string;
  top_k?: number;
}

export interface QACitation {
  segment_id: string;
  episode_title: string;
  start_ms: number;
  end_ms: number;
  jump_url: string;
}

export interface QAResponse {
  answer: string;
  confidence: number;
  insufficient_evidence: boolean;
  insufficient_evidence_reason?: InsufficientEvidenceReason | null;
  citations: QACitation[];
}

// --- 知识图谱 ---

export interface GraphNode {
  id: string;
  label: string;
  type: GraphNodeType;
  score?: number | null;
  jump_url?: string;
}

export interface GraphEdge {
  source: string;
  target: string;
  type: GraphEdgeType;
  weight?: number | null;
}

export interface GraphData {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

// --- 单集 / 转写 ---

export interface Episode {
  episode_id: string;
  podcast_id: string;
  title: string;
  description?: string | null;
  audio_url?: string | null;
  duration_sec?: number | null;
  published_at?: string | null;
  status: string;
  podcast_title?: string | null;
  cover_url?: string | null;
}

export interface TranscriptSegment {
  segment_id: string;
  start_ms: number;
  end_ms: number;
  text: string;
}

export interface TranscriptResponse {
  episode_id: string;
  total: number;
  limit: number;
  offset: number;
  has_next: boolean;
  segments: TranscriptSegment[];
}

// --- 趋势 ---

export interface TrendPoint {
  bucket: string;
  count: number;
  keywords: string[];
}

export interface TrendResponse {
  topic_id: string;
  range: string;
  points: TrendPoint[];
}

// --- 管理后台 / 实验 ---

export interface ProcessingJobCounts {
  [status: string]: number;
}

export interface AdminStats {
  podcasts: number;
  episodes: number;
  segments: number;
  audio_hours: number;
  indexed_segments: number;
  processing_jobs: ProcessingJobCounts;
  search_latency_p95_ms: number | null;
  search_sample_count: number;
  search_latency_scope: string;
  search_backend_available: boolean;
  metadata_index_delay_sec: number;
  full_index_delay_sec: number;
}

export interface JobListItem {
  job_id: string;
  episode_id?: string | null;
  job_type: JobType;
  status: JobStatus;
  retry_count: number;
  error?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface JobListResponse {
  total: number;
  page: number;
  page_size: number;
  has_next: boolean;
  items: JobListItem[];
}

export interface JobRetryResponse {
  job_id: string;
  status: string;
}

export interface ExperimentSearchMode {
  mode: SearchMode;
  recall_at_10?: number | null;
  mrr?: number | null;
  ndcg?: number | null;
  latency_ms?: number | null;
}

export interface ExperimentSearchResponse {
  experiment_id: string;
  query: string;
  modes: ExperimentSearchMode[];
}
