import json
import re
import ssl
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

KST = timezone(timedelta(hours=9))
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

# 20 active Naver blog-based campaign feeds (verified 2026-12-25)
NAVER_BLOG_FEEDS = [
    ("올바른체험단", "allbareunm"),
    ("웨이워즈", "show2217"),
    ("리뷰천국", "reviewmarketing"),
    ("지니의리뷰", "genius_marketing"),
    ("두루컴퍼니", "duru_company"),
    ("밀크블로그", "redman0011"),
    ("블로그119체험단", "jyplove7942"),
    ("코리아체험단", "passional90"),
    ("트윙클체험단", "cmil727"),
    ("잠자리체험단", "alljam2018"),
    ("리우체험단", "wdo2"),
    ("블랙바나나", "black_bana"),
    ("펜션다나와", "pensiondanawa_"),
    ("지오체험단", "blogmozip"),
    ("다르다체험단", "dardamarketing"),
    ("베이비템", "sil9285"),
    ("어스푼", "aspooncj"),
    ("리뷰의만족", "dlwornsla12345"),
    ("소녀체험단", "tiqmfh"),
    ("울산와이체험단", "velsablue"),
]

CLOSED_RE = re.compile(r"(\[마감\]|\(마감\)|모집\s*마감|체험단\s*발표|당첨자\s*발표|선정\s*발표|오픈\s*안내|이용\s*안내)")
REGION_WORDS = ["서울", "인천", "부평", "송도", "경기", "수원", "성남", "분당", "일산", "고양", "용인", "부산", "대구", "대전", "광주", "울산", "제주", "충남", "충북", "경남", "경북", "전남", "전북", "강원", "천안", "아산", "충주"]
TAG_MAP = {
    "기자단/원고료": ["기자단", "원고료", "포스팅비", "포스팅알바"],
    "제품/배송형": ["[제품]", "배송형", "쇼핑몰", "구매형"],
    "방문/맛집": ["맛집", "카페", "이자카야", "고기", "식사", "미용실", "피어싱", "안경", "와인"],
    "숙박/여행": ["호텔", "펜션", "숙소", "여행"],
}

def strip_html(text):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()

def detect_tags(title):
    tags = []
    for label, kws in TAG_MAP.items():
        if any(k in title for k in kws):
            tags.append(label)
    regions = [r for r in REGION_WORDS if r in title]
    return tags, regions

def fetch_blog_feed(source_name, blog_id, cutoff):
    url = f"https://rss.blog.naver.com/{blog_id}.xml"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    out = []
    try:
        with urllib.request.urlopen(req, timeout=10, context=CTX) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
        for item in root.findall(".//item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_raw = (item.findtext("pubDate") or "").strip()
            desc = strip_html(item.findtext("description") or "")[:120]
            if not title or not link:
                continue
            if CLOSED_RE.search(title):
                continue
            try:
                dt = parsedate_to_datetime(pub_raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue
            if dt < cutoff:
                continue
            tags, regions = detect_tags(title)
            out.append({
                "title": title,
                "source": source_name,
                "source_type": "네이버 블로그",
                "url": link,
                "published_at": dt.astimezone(KST).strftime("%Y-%m-%d %H:%M"),
                "date": dt.astimezone(KST).strftime("%Y-%m-%d"),
                "tags": tags,
                "regions": regions,
                "snippet": desc,
            })
    except Exception as e:
        print(f"WARN {source_name}: {e}")
    return out

def main():
    now = datetime.now(KST)
    cutoff = datetime.now(timezone.utc) - timedelta(days=14)
    items = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(fetch_blog_feed, n, bid, cutoff) for n, bid in NAVER_BLOG_FEEDS]
        for fu in as_completed(futs):
            items.extend(fu.result())
    # dedup by url
    seen = set()
    dedup = []
    for x in sorted(items, key=lambda z: z["published_at"], reverse=True):
        if x["url"] in seen:
            continue
        seen.add(x["url"])
        dedup.append(x)
    payload = {
        "updated_at": now.strftime("%Y-%m-%d %H:%M KST"),
        "source_count": len(NAVER_BLOG_FEEDS),
        "total_items": len(dedup),
        "items": dedup[:300],
    }
    out_path = Path("campaigns_live.json")
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK: {len(dedup)} active campaign items (last 14 days) from {len(NAVER_BLOG_FEEDS)} sources -> {out_path}")
    for x in dedup[:10]:
        print(f"  - [{x['date']}] ({x['source']}) {x['title'][:55]}")

if __name__ == "__main__":
    main()
