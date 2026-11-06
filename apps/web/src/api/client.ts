import axios from "axios";
import type { EpisodeMetadataSearchResponse } from "../../../../packages/contracts/types";
import type {
  AdminStats,
  CatalogResponse,
  AdoptFeedResponse,
  DiscoverResponse,
  Episode,
  EpisodeListResponse,
  ExperimentSearchResponse,
  GraphData,
  JobListResponse,
  OpinionResponse,
  PlaylistResponse,
  QAResponse,
  RecommendationResponse,
  SearchResponse,
  TranscriptResponse,
  TrendResponse,
} from "./types";

const http = axios.create({ baseURL: "/api", timeout: 60000 });

export async function fetchTopics(offset = 0): Promise<CatalogResponse> {
  return (await http.get("/topics", { params: { limit: 100, offset } })).data;
}

export async function fetchPodcasts(offset = 0): Promise<CatalogResponse> {
  return (await http.get("/podcasts", { params: { limit: 100, offset } })).data;
}

export async function fetchHealth(): Promise<{ status: string; migration?: string }> {
  const { data } = await http.get("/health");
  return data;
}

export async function search(params: {
  q: string;
  mode?: "keyword" | "semantic" | "hybrid";
  top_k?: number;
  podcast_id?: string;
  topic_ids?: string[];
  group_by?: "none" | "episode";
  page?: number;
  date_from?: string;
  date_to?: string;
}): Promise<SearchResponse> {
  const { data } = await http.get("/search", {
    params,
    paramsSerializer: { indexes: null },
  });
  return data;
}

export async function searchEpisodes(params: {
  q: string; page?: number; page_size?: number; podcast_id?: string; date_from?: string; date_to?: string;
}): Promise<EpisodeMetadataSearchResponse> {
  return (await http.get("/search/episodes", { params })).data;
}

export async function fetchEpisode(episodeId: string): Promise<Episode> {
  const { data } = await http.get(`/episodes/${encodeURIComponent(episodeId)}`);
  return data;
}

export async function fetchEpisodes(params?: {
  podcast_id?: string;
  status?: string;
  limit?: number;
  offset?: number;
}): Promise<EpisodeListResponse> {
  const { data } = await http.get("/episodes", { params });
  return data;
}

export async function discoverPodcasts(q: string, maxResults = 8): Promise<DiscoverResponse> {
  const { data } = await http.get("/discover", { params: { q, max_results: maxResults } });
  return data;
}

export async function adoptFeed(payload: {
  rss_url: string;
  feed_id?: string | null;
  title?: string | null;
  authorized?: boolean;
}): Promise<AdoptFeedResponse> {
  const { data } = await http.post("/feeds", payload);
  return data;
}

export async function fetchTranscript(
  episodeId: string,
  page: { limit?: number; offset?: number; around_ms?: number } = {},
): Promise<TranscriptResponse> {
  const { data } = await http.get(`/episodes/${encodeURIComponent(episodeId)}/transcript`, {
    params: { limit: 500, ...page },
  });
  return data;
}

export async function fetchRecommendations(interests?: string[]): Promise<RecommendationResponse> {
  const { data } = await http.get("/recommendations/home", {
    params: { interests }, paramsSerializer: { indexes: null },
  });
  return data;
}

export async function fetchTopicGraph(topicId: string, depth = 2): Promise<GraphData> {
  const { data } = await http.get(`/topics/${encodeURIComponent(topicId)}/graph`, {
    params: { depth },
  });
  return data;
}

export async function fetchTopicTrend(
  topicId: string,
  range: "week" | "month" | "year" = "month",
): Promise<TrendResponse> {
  const { data } = await http.get(`/topics/${encodeURIComponent(topicId)}/trend`, {
    params: { range },
  });
  return data;
}

export async function fetchTopicOpinions(topicId: string, proposition: string): Promise<OpinionResponse> {
  const { data } = await http.get(`/topics/${encodeURIComponent(topicId)}/opinions`, { params: { proposition } });
  return data;
}

export async function generatePlaylist(payload: {
  goal: string;
  duration_min: number;
  preferences?: string[];
}): Promise<PlaylistResponse> {
  const { data } = await http.post("/playlists/generate", payload);
  return data;
}

export async function askQuestion(question: string, topK = 8): Promise<QAResponse> {
  const { data } = await http.post("/qa/ask", { question, top_k: topK });
  return data;
}

export async function fetchAdminStats(): Promise<AdminStats> {
  const { data } = await http.get("/admin/stats");
  return data;
}

export async function fetchAdminJobs(params: {
  status?: string;
  page?: number;
}): Promise<JobListResponse> {
  const { data } = await http.get("/admin/jobs", { params });
  return data;
}

export async function fetchExperimentSearch(
  experimentId?: string,
): Promise<ExperimentSearchResponse | Record<string, never>> {
  const { data } = await http.get("/admin/experiments/search", {
    params: { experiment_id: experimentId },
  });
  return data;
}

export default http;
