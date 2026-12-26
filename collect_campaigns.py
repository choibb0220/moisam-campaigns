import html as html_mod
import json
import re
import ssl
import urllib.parse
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
UA = {"User-Agent": "Mozilla/5.0"}

# 1) 20 active Naver blog-based campaign RSS feeds (verified 2026-12-25)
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

# 2) 9 public robots.txt-permitted direct web campaign platforms (verified 2026-12-25)
# Only collects title, source, URL, basic tags/region/D-day (no images, no full text).
# Excluded: robots.txt blocked (서울오빠, 리뷰플레이스, 리뷰노트, 리뷰메이커, 로그통) & aggregators (동네검증단 etc.)
WEB_PLATFORMS = [
    ("리뷰어스", "https://reviewus.co.kr/", r'href=["\'](review_campaign\.php\?cp_id=\d+)["\'][^>]*>(.*?)</a>'),
    ("더먹자", "https://www.themukja.com/", r'href=["\'](review_campaign\.php\?cp_id=\d+)["\'][^>]*>(.*?)</a>'),
    ("키플랫", "https://www.keyplat.net/", r'href=["\']([^"\']*review_campaign\.php\?cp_id=\d+[^"\']*)["\'][^>]*>(.*?)</a>'),
    ("스토리앤미디어", "https://www.storyn.kr/", r'href=["\']([^"\']*review_campaign\.php\?cp_id=\d+[^"\']*)["\'][^>]*>(.*?)</a>'),
    ("플레이뷰", "https://playview.co.kr/", r'href=["\']([^"\']*campaign/view\?cp_id=\d+[^"\']*)["\'][^>]*>(.*?)</a>'),
    ("모두의체험단", "https://modan.kr/campaigns", r'href=["\'](/campaigns/\d+[^"\']*)["\'][^>]*>(.*?)</a>'),
    ("링블", "https://www.ringble.co.kr/", r'href=["\']([^"\']*/campaign/\d+[^"\']*)["\'][^>]*>(.*?)</a>'),
    ("미블", "https://www.mrblog.net/", r'href=["\']([^"\']*/campaigns/\d+[^"\']*)["\'][^>]*>(.*?)</a>'),
    ("브리비", "https://brivyy.co.kr/", r'href=["\']([^"\']*/campaign/\d+[^"\']*)["\'][^>]*>(.*?)</a>'),
]

# 3) 1 public robots.txt-permitted web campaign platform parsed from its static HTML table (verified 2026-12-26)
# 다나와체험단: https://event.danawa.com/robots.txt -> User-Agent: * / Allow: /
# Only rows with status '진행중' are collected; deadline (응모기간 end) is converted into the dday field.
DANAWA_SOURCES = [
    ("다나와체험단", "https://event.danawa.com/experience/lists/"),
]

CLOSED_RE = re.compile(r"(\[마감\]|\(마감\)|모집\s*마감|체험단\s*발표|당첨자\s*발표|선정\s*발표|오픈\s*안내|이용\s*안내)")
REGION_WORDS = ["서울", "인천", "부평", "송도", "청라", "경기", "수원", "성남", "분당", "일산", "고양", "파주", "용인", "양주", "동두천", "시흥", "부산", "대구", "대전", "광주", "울산", "제주", "충남", "충북", "경남", "경북", "전남", "전북", "전주", "강원", "천안", "아산", "충주", "홍대", "강남", "성수", "종로", "영등포", "송파", "잠실"]
TAG_MAP = {
    "기자단/원고료": ["기자단", "원고료", "포스팅비", "포스팅알바"],
    "제품/배송형": ["[제품]", "배송형", "쇼핑몰", "구매형", "구매평"],
    "방문/맛집": ["맛집", "카페", "이자카야", "고기", "식사", "미용실", "피어싱", "안경", "와인", "쭈꾸미", "동태", "방어", "디너"],
    "숙박/여행": ["호텔", "펜션", "숙소", "숙박", "여행", "한옥"],
    "문화/영화": ["영화", "공연", "전시", "뮤지컬", "티켓"],
}
DDAY_RE = re.compile(r"D\s*-\s*(?:Day\s*)?(\d+)", re.I)

def clean_text(text):
    t = html_mod.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return re.sub(r"\s+", " ", t).strip()

def detect_meta(text):
    tags = [label for label, kws in TAG_MAP.items() if any(k in text for k in kws)]
    regions = [r for r in REGION_WORDS if r in text]
    dday_m = DDAY_RE.search(text)
    dday = f"D-{dday_m.group(1)}" if dday_m else ""
    return tags, regions, dday

def fetch_blog_feed(source_name, blog_id, cutoff):
    url = f"https://rss.blog.naver.com/{blog_id}.xml"
    req = urllib.request.Request(url, headers=UA)
    out = []
    try:
        with urllib.request.urlopen(req, timeout=10, context=CTX) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
        for item in root.findall(".//item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_raw = (item.findtext("pubDate") or "").strip()
            desc = clean_text(item.findtext("description") or "")[:100]
            if not title or not link or CLOSED_RE.search(title):
                continue
            try:
                dt = parsedate_to_datetime(pub_raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue
            if dt < cutoff:
                continue
            tags, regions, dday = detect_meta(title + " " + desc)
            out.append({
                "title": title,
                "source": source_name,
                "source_type": "네이버 블로그 RSS",
                "url": link,
                "published_at": dt.astimezone(KST).strftime("%Y-%m-%d %H:%M"),
                "date": dt.astimezone(KST).strftime("%Y-%m-%d"),
                "dday": dday,
                "tags": tags,
                "regions": regions,
            })
    except Exception as e:
        print(f"WARN blog {source_name}: {e}")
    return out

def fetch_web_platform(source_name, url, pattern, today_str, now_str):
    req = urllib.request.Request(url, headers=UA)
    out = []
    seen = set()
    try:
        with urllib.request.urlopen(req, timeout=10, context=CTX) as resp:
            html_txt = resp.read(280000).decode("utf-8", "ignore")
        for href, inner in re.findall(pattern, html_txt, re.S | re.I):
            full_url = urllib.parse.urljoin(url, href)
            if full_url in seen:
                continue
            title = clean_text(inner)
            if len(title) < 6 or CLOSED_RE.search(title):
                continue
            title = title[:120]
            seen.add(full_url)
            tags, regions, dday = detect_meta(title)
            out.append({
                "title": title,
                "source": source_name,
                "source_type": "웹 체험단",
                "url": full_url,
                "published_at": now_str,
                "date": today_str,
                "dday": dday,
                "tags": tags,
                "regions": regions,
            })
    except Exception as e:
        print(f"WARN web {source_name}: {e}")
    return out[:60]

def fetch_danawa_experience(source_name, url, today_str, now_str, today):
    req = urllib.request.Request(url, headers=UA)
    out = []
    seen = set()
    try:
        with urllib.request.urlopen(req, timeout=10, context=CTX) as resp:
            html_txt = resp.read(400000).decode("utf-8", "ignore")
        table_m = re.search(r"<table\b.*?</table>", html_txt, re.S | re.I)
        table_html = table_m.group(0) if table_m else ""
        for row in re.findall(r"<tr\b.*?</tr>", table_html, re.S | re.I):
            cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.S | re.I)
            if not cells or clean_text(cells[0]) != "진행중":
                continue
            a_m = re.search(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', row, re.S | re.I)
            if not a_m:
                continue
            href = html_mod.unescape(a_m.group(1))
            full_url = urllib.parse.urljoin(url, href)
            if full_url in seen:
                continue
            title_m = re.search(r'\stitle=["\']([^"\']+)["\']', a_m.group(0))
            title = clean_text(title_m.group(1) if title_m else a_m.group(2))
            if len(title) < 6 or CLOSED_RE.search(title):
                continue
            title = title[:120]
            period_txt = next(
                (clean_text(re.sub(r"<!--.*?-->", "", c, flags=re.S)) for c in cells if "~" in c),
                "",
            )
            deadline_m = re.search(
                r"(\d{4})\.(\d{1,2})\.(\d{1,2})\s*~\s*(\d{4})\.(\d{1,2})\.(\d{1,2})",
                period_txt,
            )
            dday = ""
            if deadline_m:
                try:
                    deadline = datetime(
                        int(deadline_m.group(4)), int(deadline_m.group(5)), int(deadline_m.group(6))
                    ).date()
                except ValueError:
                    deadline = None
                if deadline is not None:
                    days = (deadline - today).days
                    if days < 0:
                        continue
                    dday = "D-DAY" if days == 0 else f"D-{days}"
            seen.add(full_url)
            tags, regions, _ = detect_meta(title)
            if "제품/배송형" not in tags:
                tags.append("제품/배송형")
            out.append({
                "title": title,
                "source": source_name,
                "source_type": "웹 체험단",
                "url": full_url,
                "published_at": now_str,
                "date": today_str,
                "dday": dday,
                "tags": tags,
                "regions": regions,
            })
    except Exception as e:
        print(f"WARN web {source_name}: {e}")
    return out[:60]

def main():
    now = datetime.now(KST)
    today = now.date()
    today_str = now.strftime("%Y-%m-%d")
    now_str = now.strftime("%Y-%m-%d %H:%M")
    cutoff = datetime.now(timezone.utc) - timedelta(days=14)
    items = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(fetch_blog_feed, n, bid, cutoff) for n, bid in NAVER_BLOG_FEEDS]
        futs += [ex.submit(fetch_web_platform, n, u, p, today_str, now_str) for n, u, p in WEB_PLATFORMS]
        futs += [ex.submit(fetch_danawa_experience, n, u, today_str, now_str, today) for n, u in DANAWA_SOURCES]
        for fu in as_completed(futs):
            items.extend(fu.result())

    seen = set()
    dedup = []
    for x in sorted(items, key=lambda z: (z["date"], z["source_type"]), reverse=True):
        if x["url"] in seen:
            continue
        seen.add(x["url"])
        dedup.append(x)

    source_summary = {}
    for x in dedup:
        source_summary[x["source"]] = source_summary.get(x["source"], 0) + 1

    payload = {
        "updated_at": now.strftime("%Y-%m-%d %H:%M KST"),
        "source_count": len(NAVER_BLOG_FEEDS) + len(WEB_PLATFORMS) + len(DANAWA_SOURCES),
        "blog_source_count": len(NAVER_BLOG_FEEDS),
        "web_source_count": len(WEB_PLATFORMS) + len(DANAWA_SOURCES),
        "total_items": len(dedup),
        "source_counts": dict(sorted(source_summary.items(), key=lambda kv: -kv[1])),
        "items": dedup[:600],
    }
    out_path = Path("campaigns_live.json")
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK: {len(dedup)} items from {payload['source_count']} sources (blog {len(NAVER_BLOG_FEEDS)} + web {len(WEB_PLATFORMS)} + danawa {len(DANAWA_SOURCES)})")
    print("Top sources:", list(payload["source_counts"].items())[:15])

if __name__ == "__main__":
    main()
