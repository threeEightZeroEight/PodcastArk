"""Build portable HTML design previews from local, verified content assets."""
from __future__ import annotations

import base64
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def asset(name: str, mime: str) -> str:
    value = base64.b64encode((ROOT / "assets" / name).read_bytes()).decode("ascii")
    return f"data:{mime};base64,{value}"


def build() -> None:
    raw = json.loads((ROOT / "assets/content.json").read_text(encoding="utf-8"))
    titles = [
        ("Python 的内存，究竟去了哪里？", "Python"),
        ("下一站，Python 安全", "开发工具"),
        ("那些容易踩中的 Python 陷阱", "Python"),
        ("让代码智能体的工作过程变得可见", "AI 应用"),
        ("一起探索 Python 3.15", "Python"),
        ("当 AI 走进开源社区", "AI 应用"),
        ("用 DuckDB 重新认识数据查询", "数据科学"),
        ("Python 性能与异步的边界", "开发工具"),
    ]
    episodes = [dict(ep, short_title=title, interest=interest)
                for ep, (title, interest) in zip(raw["episodes"], titles)]
    # Adjacent source segments are joined verbatim, with their original start time.
    quotes = [
        {"start_ms": group[0]["start_ms"], "end_ms": group[-1]["end_ms"],
         "text": " ".join(s["text"] for s in group),
         "segment_ids": [s["segment_id"] for s in group]}
        for group in raw["quote_groups"]
    ]
    quotes[0]["text"] = quotes[0]["text"].split(".", 1)[0] + "."
    data = {"episodes": episodes, "quotes": quotes,
            "featured": raw["featured"], "sample_only": True}
    substitutions = {
        "{{COVER}}": asset("real-python-podcast.jpg", "image/jpeg"),
        "{{LOGO}}": asset("real-python-logo.png", "image/png"),
        "{{DATA}}": json.dumps(data, ensure_ascii=False).replace("</", "<\\/"),
    }
    for name, token in [("base.css", "{{BASE_CSS}}"), ("shared.js", "{{SHARED_JS}}"),
                        ("icons.html", "{{ICONS}}"),
                        ("fragments/player.html", "{{PLAYER}}"),
                        ("fragments/dialog.html", "{{DIALOG}}"),
                        ("fragments/search.html", "{{SEARCH_VIEW}}"),
                        ("fragments/saved.html", "{{SAVED_VIEW}}")]:
        p = ROOT / "source" / name
        if p.exists():
            substitutions[token] = p.read_text(encoding="utf-8")
    for p in (ROOT / "source").glob("*.html"):
        if p.name == "icons.html":
            continue
        html = p.read_text(encoding="utf-8")
        for key, value in substitutions.items():
            html = html.replace(key, value)
        # Shared fragments can contain asset placeholders too.
        for key, value in substitutions.items():
            html = html.replace(key, value)
        (ROOT / p.name).write_text(html, encoding="utf-8")
        print(p.name)
    (ROOT / "assets/preview-data.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    build()
