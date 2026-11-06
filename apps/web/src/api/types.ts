// 契约类型（对齐 packages/contracts/openapi.yaml）

export interface TopicRef {
  id: string;
  name: string;
}

export interface CatalogResponse {
  items: (TopicRef & { segment_count?: number; episode_count?: number })[];
  total: number;
  limit: number;
  offset: number;
  release_id?: string | null;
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
  topics?: TopicRef[];
  scores: ScoreSet;
  reason: string;
}

export interface EpisodeGroup {
  episode_id: string;
  episode_title: string;
  podcast_id: string;
  podcast_title: string;
  hit_count: number;
  max_score: number;
  best_hit: SearchHit;
  hits?: SearchHit[];
}

export interface SearchResponse {
  query: string;
  mode: "keyword" | "semantic" | "hybrid";
  took_ms: number;
  total: number;
  total_is_exact: boolean;
  result_window: number | null;
  page: number;
  page_size: number;
  has_next: boolean;
  items: SearchHit[];
  groups?: EpisodeGroup[];
}

export interface EpisodeMetadataSearchHit {
  episode_id: string;
  podcast_id: string;
  title: string;
  description: string;
  published_at?: string | null;
  jump_url: string;
}

export interface EpisodeMetadataSearchResponse {
  query: string;
  mode: "metadata";
  total: number;
  total_is_exact: boolean;
  took_ms: number;
  page: number;
  page_size: number;
  has_next: boolean;
  items: EpisodeMetadataSearchHit[];
}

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

export interface EpisodeListItem {
  id: string;
  podcast_id: string;
  title: string;
  status: string;
  duration_sec?: number | null;
  published_at?: string | null;
  has_summary: number;
}

export interface EpisodeListResponse {
  total: number;
  count: number;
  limit: number;
  offset: number;
  items: EpisodeListItem[];
}

export interface DiscoverItem {
  feed_id?: string | null;
  title?: string | null;
  rss_url?: string | null;
  already_in_db: boolean;
  podcast_id?: string | null;
  missing_fields: string[];
}

export interface DiscoverResponse {
  query: string;
  count: number;
  items: DiscoverItem[];
}

export interface AdoptFeedResponse {
  podcast_id: string;
  rss_url: string;
  authorized: boolean;
  episodes_new: number;
  episodes_existing: number;
  jobs_created: number;
}

export interface RecommendationItem {
  item_type: "EPISODE" | "SEGMENT";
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

export interface GraphNode {
  id: string;
  label: string;
  type: "TOPIC" | "PODCAST" | "EPISODE" | "SEGMENT" | "CLAIM";
  score?: number | null;
  jump_url?: string;
}

export interface GraphEdge {
  source: string;
  target: string;
  type: "MENTIONS" | "RELATED_TO" | "SUPPORTS" | "OPPOSES" | "FROM_EPISODE";
  weight?: number | null;
}

export interface GraphData {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface TrendPoint {
  bucket: string;
  count: number;
  keywords?: string[];
}

export interface TrendResponse {
  topic_id: string;
  range: "week" | "month" | "year";
  points: TrendPoint[];
}

export interface Claim {
  claim_id: string;
  claim_text: string;
  evidence_text: string;
  stance: "SUPPORT" | "OPPOSE" | "NEUTRAL" | "MIXED";
  confidence: number;
  segment_id: string;
  episode_title: string;
  start_ms: number;
  end_ms: number;
  jump_url: string;
}

export interface StanceGroup {
  stance: string;
  summary: string;
  claims: Claim[];
}

export interface OpinionResponse {
  topic_id: string;
  topic_name: string;
  insufficient_evidence: boolean;
  insufficient_evidence_reason?: string | null;
  insufficient_evidence_detail?: string | null;
  proposition?: string;
  candidate_evidence?: (Omit<Claim, "stance"> & { episode_id: string; podcast_id: string })[];
  stances: StanceGroup[];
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
  insufficient_evidence_reason?: string | null;
  citations: QACitation[];
}

export interface AdminStats {
  podcasts: number;
  episodes: number;
  segments: number;
  audio_hours: number;
  indexed_segments: number;
  processing_jobs: Record<string, number>;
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
  job_type: string;
  status: string;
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

export interface ExperimentSearchMode {
  mode: string;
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
