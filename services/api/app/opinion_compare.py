"""Evidence-constrained, proposition-relative cross-podcast stance comparison.

Legacy rule-extracted claim stances describe lexical cues, NOT support for a
particular proposition. Do not reuse them as relative stance labels.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from typing import Dict, List, Optional

from services.worker.llm_provider import LLMError

STANCE_ORDER = ("SUPPORT", "OPPOSE", "NEUTRAL", "MIXED")


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "")).strip().casefold()


def is_verbatim_evidence(evidence: str, transcript: str) -> bool:
    quote = _normalize(evidence)
    return len(quote) >= 12 and quote in _normalize(transcript)


def select_evidence(rows: List[Dict], ranked_segment_ids: List[str], limit: int = 12) -> List[Dict]:
    """Select actually quoted claims with source and time; max two per podcast."""
    rank = {sid: index for index, sid in enumerate(ranked_segment_ids)}
    rows = sorted(
        rows,
        key=lambda row: (
            rank.get(row["segment_id"], len(rank)),
            -float(row.get("confidence") or 0),
            row["claim_id"],
        ),
    )
    selected: List[Dict] = []
    by_source: Counter[str] = Counter()
    for row in rows:
        podcast_id = row.get("podcast_id") or row["episode_id"]
        evidence = (row.get("evidence_text") or "").strip()
        if (
            by_source[podcast_id] >= 2
            or float(row.get("confidence") or 0) < 0.5
            or not is_verbatim_evidence(evidence, row.get("transcript") or "")
        ):
            continue
        selected.append({
            "claim_id": row["claim_id"],
            "claim_text": row.get("claim_text") or "",
            "evidence_text": evidence,
            "segment_id": row["segment_id"],
            "episode_id": row["episode_id"],
            "podcast_id": podcast_id,
            "episode_title": row.get("episode_title") or "",
            "start_ms": int(row.get("start_ms") or 0),
            "end_ms": int(row.get("end_ms") or 0),
            "jump_url": f"/episode/{row['episode_id']}?t={int(row.get('start_ms') or 0)//1000}",
            "confidence": float(row.get("confidence") or 0),
        })
        by_source[podcast_id] += 1
        if len(selected) >= limit:
            break
    return selected


def classify_relative_stance(llm, proposition: str, evidence: List[Dict]) -> Dict[str, tuple[str, str]]:
    """Trust a model verdict only if its literal quote exists in cited evidence."""
    if llm is None or not evidence:
        return {}
    prompt_payload = {
        "proposition": proposition,
        "claims": [{
            "claim_id": c["claim_id"],
            "claim_text": c["claim_text"],
            "evidence_text": c["evidence_text"],
        } for c in evidence],
    }
    messages = [
        {"role": "system", "content": (
            "Determine stance of each claim RELATIVE TO the supplied proposition, "
            "not generic positive/negative sentiment. A word like 'disagree' alone "
            "does NOT determine stance. Only use the supplied verbatim evidence. "
            "Return ONLY JSON: {\"assessments\":[{\"claim_id\":\"...\","
            "\"stance\":\"SUPPORT|OPPOSE|NEUTRAL|MIXED\",\"quote\":\"...\"}]}. "
            "Omit uncertain claims. quote must be an exact substring of evidence_text."
        )},
        {"role": "user", "content": json.dumps(prompt_payload, ensure_ascii=False)},
    ]
    try:
        raw = llm.chat(messages, max_tokens=1400)
        parsed = json.loads(raw)
        verdicts = parsed["assessments"]
    except (LLMError, TypeError, ValueError, KeyError):
        return {}
    if not isinstance(verdicts, list):
        return {}
    by_id = {item["claim_id"]: item for item in evidence}
    outcomes: Dict[str, tuple[str, str]] = {}
    for verdict in verdicts:
        if not isinstance(verdict, dict):
            continue
        cid, stance, quote = (
            verdict.get("claim_id"), verdict.get("stance"), verdict.get("quote")
        )
        if (
            cid not in by_id
            or cid in outcomes
            or stance not in STANCE_ORDER
            or not isinstance(quote, str)
            or not is_verbatim_evidence(quote, by_id[cid]["evidence_text"])
        ):
            continue
        outcomes[cid] = (stance, quote)
    return outcomes


def build_comparison(
    topic_id: str, topic_name: str, proposition: str,
    evidence: List[Dict], classifications: Dict[str, tuple[str, str]],
    *, llm_available: bool,
) -> Dict:
    grouped: Dict[str, List[Dict]] = {stance: [] for stance in STANCE_ORDER}
    sources: set[str] = set()
    for item in evidence:
        verdict = classifications.get(item["claim_id"])
        if verdict is None:
            continue
        stance, quote = verdict
        sources.add(item["podcast_id"])
        grouped[stance].append({
            "claim_id": item["claim_id"],
            "claim_text": item["claim_text"],
            "evidence_text": quote,
            "stance": stance,
            "confidence": item["confidence"],  # extraction heuristic, not LLM probability
            "segment_id": item["segment_id"],
            "episode_title": item["episode_title"],
            "start_ms": item["start_ms"],
            "end_ms": item["end_ms"],
            "jump_url": item["jump_url"],
        })
    has_opposition = bool(grouped["SUPPORT"]) and bool(grouped["OPPOSE"])
    comparable = len(sources) >= 2 and has_opposition
    if not evidence:
        reason = "没有找到经过原文核验的观点证据"
    elif not llm_available:
        reason = "未配置相对命题立场分类器，仅显示可核验的候选证据"
    elif not classifications:
        reason = "模型未返回可通过原文校验的立场判断"
    elif len(sources) < 2:
        reason = "有效立场证据不足两个不同播客来源，不能视为跨播客比较"
    elif not has_opposition:
        reason = "没有获得双方均有原文依据的支持与反对观点，不强行制造对立"
    else:
        reason = None
    stances = [
        {
            "stance": stance,
            "summary": f"已核验 {len(grouped[stance])} 条与命题相关的{stance}证据",
            "claims": grouped[stance],
        }
        for stance in STANCE_ORDER if grouped[stance]
    ]
    return {
        "topic_id": topic_id,
        "topic_name": topic_name,
        "proposition": proposition,
        "insufficient_evidence": not comparable,
        "insufficient_evidence_reason": (
            None if comparable else ("NO_CITATIONS" if not evidence else "INSUFFICIENT_CLAIMS")
        ),
        "insufficient_evidence_detail": reason,
        "candidate_evidence": evidence,
        "stances": stances,
    }
