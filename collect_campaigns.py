import html as html_mod
import json
import re
import ssl
import time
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

# 4) 16 additional public web campaign platforms (scan-verified 2026-12-26, 위비티 제외)
# Only collects title, source, URL, basic tags/region/D-day (no images, no full text).
# Each entry: (source name, [list page urls], parser key)
EXTRA_WEB_SOURCES = [
    ("가보자체험단", ["https://xn--o39a04kpnjo4k9hgflp.com/"], "gaboja"),
    ("르뷰", ["https://studioshallwe.com/"], "shallwe"),
    ("리뷰통", [
        "https://www.reviewtong.co.kr/campaign/visit.php",
        "https://www.reviewtong.co.kr/campaign/editor.php",
        "https://www.reviewtong.co.kr/campaign/product.php",
    ], "reviewtong"),
    ("아싸뷰", ["https://assaview.co.kr/campaign_list.php"], "assaview"),
    ("어디야체험단", ["https://odiya.kr/html_file.php?file=all_campaign.html"], "odiya"),
    ("오픈리뷰", ["https://openreview.kr/"], "openreview"),
    ("위유체험단", ["https://weu.kr/ko-kr/campaignlist"], "weu"),
    ("체리쿡", ["https://cherry-cook.com/mission"], "cherrycook"),
    ("츄블", ["https://chuble.net/"], "chuble"),
    ("투잡커넥트", ["https://www.tojobcn.com/bbs/gonggo_blog"], "tojobcn"),
    ("라미라미체험단", ["https://ramirami.kr/"], "ramirami"),
    ("후키(HUKI)", ["https://www.huki.co.kr/"], "huki"),
    ("체허미", ["https://chehumy.io/"], "chehumy"),
    ("리뷰웨이브", ["https://reviewwave.kr/"], "reviewwave"),
    ("리뷰나비", ["https://reviewnavi.kr/"], "reviewnavi"),
    ("이놀자 데뷰", ["https://enolja.com/newdevu/"], "enolja"),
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
            tags, regions, dday = detect_meta(title)
            # 일부 플랫폼은 마감 문구가 제목 뒤쪽(120자 이후)에 붙어 있어,
            # 잘라내기 전에 제목에서 D-day를 먼저 추출하고 문구를 제거한다.
            if not dday:
                derived = _derive_dday_from_title(title)
                if derived:
                    dday = derived
                    title = _strip_dday_phrase(title)
            title = title[:120]
            seen.add(full_url)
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

# ---------- 16 additional web platforms: parsers ----------
# Each parser takes (html_text, page_url) and returns a list of
# (raw_title, href, raw_dday_text) tuples. Normalization of title/URL/D-day is done by
# fetch_extra_web so every source shares the same 9-field schema.
GENERIC_TITLES = {"이미지", "상품 이미지", "캠페인이미지", "캠페인 이미지", "이미지 없음", "대표이미지", "썸네일", "thumbnail", "no image"}

def _clean_title(text):
    t = clean_text(text)
    t = re.sub(r"\[\s+", "[", t)
    t = re.sub(r"\s+\]", "]", t)
    t = re.sub(r"^[#*·\-\s]+", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t

def _valid_title(title):
    if not title or len(title) < 2:
        return False
    if title.lower() in GENERIC_TITLES:
        return False
    if re.fullmatch(r"[0-9\W_]+", title):
        return False
    return True

def _norm_dday(text, today):
    """Normalize deadline text to ('D-DAY' / 'D-N' / '', closed). Past deadlines are closed."""
    t = text or ""
    if re.search(r"(마감|종료|모집\s*완료|closed)", re.sub(r"마감\s*임박", "", t), re.I):
        return "", True
    if re.search(r"D\s*-\s*(?:DAY|0(?!\d))", t, re.I):
        return "D-DAY", False
    m = re.search(r"D\s*-\s*(\d+)", t, re.I)
    if m:
        n = int(m.group(1))
        return ("D-DAY" if n == 0 else f"D-{n}"), False
    m = re.search(r"(\d+)\s*일\s*(?:남음|남았)", t)
    if m:
        n = int(m.group(1))
        return ("D-DAY" if n == 0 else f"D-{n}"), False
    if re.search(r"오늘\s*마감", t):
        return "D-DAY", False
    dates = re.findall(r"(20\d{2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{1,2})", t)
    if dates:
        y, mo, d = map(int, dates[-1])
        try:
            deadline = datetime(y, mo, d).date()
        except ValueError:
            deadline = None
        if deadline is not None:
            days = (deadline - today).days
            if days < 0:
                return "", True
            return ("D-DAY" if days == 0 else f"D-{days}"), False
    return "", False

def _derive_dday_from_title(title):
    m = re.search(r"(\d+)\s*일\s*남음", title or "")
    if m:
        n = int(m.group(1))
        return "D-DAY" if n == 0 else f"D-{n}"
    if re.search(r"오늘\s*마감", title or ""):
        return "D-DAY"
    if re.search(r"마감\s*임박", title or ""):
        return "D-DAY"
    return ""

def _strip_dday_phrase(title):
    t = re.sub(r"\s*\d+\s*일\s*남음\s*", " ", title or "")
    t = re.sub(r"\s*오늘\s*마감\s*", " ", t)
    t = re.sub(r"\s*마감\s*임박\s*", " ", t)
    return re.sub(r"\s+", " ", t).strip()

def _parse_gaboja(html_txt, page_url):
    out = []
    for m in re.finditer(r'<a\b([^>]*)>([\s\S]*?)</a>', html_txt, re.I):
        hm = re.search(r'href=["\']([^"\']*/cmp/\?id=\d+[^"\']*)', m.group(1), re.I)
        if not hm:
            continue
        inner = m.group(2)
        dt = re.search(r'<dt[^>]*>([\s\S]*?)</dt>', inner)
        if not dt:
            continue
        dd = re.search(r'<dd[^>]*>([\s\S]*?)</dd>', inner)
        title = clean_text(dt.group(1))
        if dd and clean_text(dd.group(1)):
            title = (title + ' ' + clean_text(dd.group(1))).strip()
        cat = re.search(r'<ul class="cate[^>]*>([\s\S]*?)</ul>', inner)
        dday_txt = clean_text(cat.group(1)) if cat else clean_text(inner)
        out.append((title, hm.group(1), dday_txt))
    return out

def _parse_shallwe(html_txt, page_url):
    out = []
    for m in re.finditer(r'<a\b([^>]*)>([\s\S]*?)</a>', html_txt, re.I):
        hm = re.search(r'href=["\']([^"\']*/campaign-detail/\d+[^"\']*)', m.group(1), re.I)
        if not hm:
            continue
        t = clean_text(m.group(2))
        t = re.sub(r'^(릴스|쇼츠|롱폼|블로그|인스타그램|인스타|유튜브|클립|틱톡)\s*', '', t)
        dm = re.search(r'D\s*-\s*(?:DAY|\d+)', t)
        dday_txt = dm.group(0) if dm else ''
        t = re.sub(r'D\s*-\s*(?:DAY|\d+)\s*', '', t)
        t = re.sub(r'\s*\d+\s*명\s*모집\s*$', '', t).strip()
        out.append((t, hm.group(1), dday_txt))
    return out

def _parse_reviewtong(html_txt, page_url):
    out = []
    for b in re.findall(r'<div class="campaignBox">([\s\S]*?)</dl>\s*</div>', html_txt):
        hm = re.search(r'href="([^"]+)"', b)
        h6 = re.search(r'<h6[^>]*>([\s\S]*?)</h6>', b)
        ol = re.search(r'<ol>([\s\S]*?)</ol>', b)
        if not hm or not h6:
            continue
        href = html_mod.unescape(hm.group(1))
        idx = re.search(r'idx=(\d+)', href)
        if idx:
            # drop page/sort params that duplicate the same campaign
            href = urllib.parse.urlsplit(urllib.parse.urljoin(page_url, href)).path + f'?ptype=view&idx={idx.group(1)}'
        title = clean_text(h6.group(1))
        dday_txt = clean_text(ol.group(1)) if ol else ''
        out.append((title, href, dday_txt))
    return out

def _parse_assaview(html_txt, page_url):
    out = []
    for m in re.finditer(r'<li data-cp-id="(\d+)"[^>]*>([\s\S]*?)</li>', html_txt, re.I):
        b = m.group(2)
        hm = re.search(r'href=["\']([^"\']*campaign\.php\?cp_id=\d+[^"\']*)', b)
        sub = re.search(r'<div class="subject">([\s\S]*?)</div>', b)
        tm = re.search(r'<div class="timer"[^>]*>([\s\S]*?)</div>', b)
        if not hm or not sub:
            continue
        opt = re.search(r'class="opt_name[^"]*">([\s\S]*?)</span>', b)
        title = clean_text(sub.group(1))
        if opt and clean_text(opt.group(1)):
            title = (title + ' ' + clean_text(opt.group(1))).strip()
        dday_txt = clean_text(tm.group(1)) if tm else ''
        if 'sold_out' in b:
            dday_txt = '마감'
        out.append((title, hm.group(1), dday_txt))
    return out

def _parse_odiya(html_txt, page_url):
    out = []
    starts = [m.start() for m in re.finditer(r'<table[^>]*onclick=location\.href="detail\.php\?number=\d+', html_txt)]
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else len(html_txt)
        blk = html_txt[s:e]
        nm = re.search(r'detail\.php\?number=(\d+)&(?:amp;)?category=(\d+)', blk)
        if not nm:
            continue
        dd = re.search(r'class="font_17[^"]*"[^>]*>\s*(D-\d+|D-DAY|마감|오늘\s*마감|\d+\s*일\s*남음)\s*<', blk)
        if not dd:
            continue  # 리뷰 등록 카드 등 모집 공고가 아닌 카드 제외
        strong = re.search(r'<strong>\s*([^<]{2,}?)\s*</strong>', blk)
        title = clean_text(strong.group(1)) if strong else ''
        if not title:
            continue
        out.append((title, f'detail.php?number={nm.group(1)}&category={nm.group(2)}', dd.group(1)))
    return out

ODIYA_BASE_URL = "https://odiya.kr/html_file.php?file=all_campaign.html"

def _resolve_odiya_titles(rows, max_fetch=30):
    """어디야 목록은 제목이 '...'로 잘려 있어, 잘린 항목만 상세 페이지의 캠페인명으로 보완한다."""
    out = []
    fetched = 0
    for title, href, dday_txt in rows:
        if (title.endswith('...') or title.endswith('..') or title.endswith('…')) and fetched < max_fetch:
            fetched += 1
            try:
                full_url = urllib.parse.urljoin(ODIYA_BASE_URL, href)
                req = urllib.request.Request(full_url, headers=UA)
                with urllib.request.urlopen(req, timeout=10, context=CTX) as resp:
                    detail_html = resp.read(200000).decode("utf-8", "ignore")
                m = re.search(r'캠페인명\s*</td>\s*<td[^>]*>([\s\S]*?)</td>', detail_html)
                full = _clean_title(m.group(1)) if m else ''
                if full and _valid_title(full):
                    title = full
            except Exception as e:
                print(f"WARN odiya detail {href}: {e}")
            time.sleep(0.15)
        out.append((title, href, dday_txt))
    return out

def _parse_openreview(html_txt, page_url):
    out = []
    pos = [m.start() for m in re.finditer(r'<div class="(?:horizontal|vertical)-card"', html_txt)]
    for i, s in enumerate(pos):
        e = pos[i + 1] if i + 1 < len(pos) else len(html_txt)
        blk = html_txt[s:e]
        hm = re.search(r'href=["\']([^"\']*exp_view\.php\?ex_idx=\d+[^"\']*)', blk)
        tit = re.search(r'<div class="card-title[^"]*">([\s\S]*?)</div>', blk)
        dd = re.search(r'<div class="dday-area">([\s\S]*?)</div>', blk)
        if not hm or not tit:
            continue
        idx = re.search(r'ex_idx=(\d+)', hm.group(1))
        href = hm.group(1)
        if idx:
            href = urllib.parse.urlsplit(urllib.parse.urljoin(page_url, href)).path + f'?ex_idx={idx.group(1)}'
        out.append((clean_text(tit.group(1)), href, clean_text(dd.group(1)) if dd else ''))
    return out

def _parse_weu(html_txt, page_url):
    out = []
    for m in re.finditer(r'<a\b([^>]*)>([\s\S]*?)</a>', html_txt, re.I):
        hm = re.search(r'href=["\']([^"\']*/detailPage/\d+[^"\']*)', m.group(1), re.I)
        if not hm:
            continue
        inner = m.group(2)
        name = re.search(r'data-testid="card-name"[^>]*>([\s\S]*?)</p>', inner)
        if not name:
            continue
        offer = re.search(r'data-testid="card-offer"[^>]*>([\s\S]*?)</p>', inner)
        area = re.search(r'data-testid="card-area"[^>]*>([\s\S]*?)</p>', inner)
        dl = re.search(r'data-testid="card-deadline"[^>]*>([\s\S]*?)</span>', inner)
        title = clean_text(name.group(1))
        if offer and clean_text(offer.group(1)):
            off = re.sub(r'[#*`]+', ' ', clean_text(offer.group(1)))
            off = re.sub(r'\s+', ' ', off).strip()
            if off:
                title = (title + ' ' + off).strip()
        if area and clean_text(area.group(1)):
            title = (clean_text(area.group(1)) + ' ' + title).strip()
        out.append((title, hm.group(1), clean_text(dl.group(1)) if dl else ''))
    return out

def _parse_cherrycook(html_txt, page_url):
    out = []
    for m in re.finditer(r'<a\b([^>]*)>([\s\S]*?)</a>', html_txt, re.I):
        hm = re.search(r'href=["\']([^"\']*/item/\d+)[^"\']*["\']', m.group(1), re.I)
        if not hm:
            continue
        inner = m.group(2)
        prod = re.search(r'class="item-product"[^>]*>([\s\S]*?)</div>', inner)
        if not prod:
            continue
        dl = re.search(r'class="item-deadline(?P<done>-done)?"[^>]*>([\s\S]*?)</div>', inner)
        dday_txt = clean_text(dl.group(2)) if dl else ''
        if dl and dl.group('done'):
            dday_txt = '모집완료'
        out.append((clean_text(prod.group(1)), hm.group(1), dday_txt))
    return out

def _parse_chuble(html_txt, page_url):
    out = []
    for m in re.finditer(r'<a\b([^>]*)>([\s\S]*?)</a>', html_txt, re.I):
        if 'common_rows_title' not in m.group(1):
            continue
        hm = re.search(r'href=["\']([^"\']*detail\.php\?number=\d+[^"\']*)', m.group(1), re.I)
        if not hm:
            continue
        title = clean_text(m.group(2))
        tail = html_txt[m.end(): m.end() + 1200]
        dd = re.search(r'common_rows_dday[^>]*>\s*([^<]+?)\s*</span>', tail)
        out.append((title, hm.group(1), dd.group(1).strip() if dd else ''))
    return out

def _parse_tojobcn(html_txt, page_url):
    out = []
    for m in re.finditer(r'<li class="list-item[^"]*">([\s\S]*?)</li>', html_txt):
        b = m.group(1)
        tack = re.search(r'<span class="tack-icon[^"]*">\s*([^<]+?)\s*</span>', b)
        # 광고·제안 글(리뷰어)은 제외하고 '모집중' / '기자단모집' 접두 글만 수집
        if not tack or tack.group(1).strip() not in ('모집중', '기자단모집'):
            continue
        hm = re.search(r'<a href="([^"]*wr_id=\d+)[^"]*" class="item-subject">([\s\S]*?)</a>', b)
        if not hm:
            continue
        inner = re.sub(r'<span class="tack-icon[^"]*">[\s\S]*?</span>', ' ', hm.group(2))
        title = clean_text(inner)
        if not title:
            continue
        out.append((title, html_mod.unescape(hm.group(1)), ''))
    return out

def _parse_ramirami(html_txt, page_url):
    out = []
    for m in re.finditer(r'<a\b([^>]*)>([\s\S]*?)</a>', html_txt, re.I):
        hm = re.search(r'href=["\']([^"\']*/campaigns_view\.html\?uid=\d+[^"\']*)', m.group(1), re.I)
        if not hm:
            continue
        inner = m.group(2)
        tit = re.search(r'card__title[^>]*>([\s\S]*?)</strong>', inner)
        if not tit:
            continue
        desc = re.search(r'card__desc[^>]*>([\s\S]*?)</p>', inner)
        dd = re.search(r'class="[^"]*d-day[^"]*"[^>]*>([\s\S]*?)</span>', inner)
        title = clean_text(tit.group(1))
        if desc and clean_text(desc.group(1)):
            title = (title + ' ' + clean_text(desc.group(1))).strip()
        out.append((title, hm.group(1), clean_text(dd.group(1)) if dd else ''))
    return out

def _parse_huki(html_txt, page_url):
    out = []
    for m in re.finditer(r'<a\b([^>]*)>([\s\S]*?)</a>', html_txt, re.I):
        if 'swiper-fix' not in m.group(1):
            continue
        hm = re.search(r'href=["\']([^"\']*bo_table=campaign[^"\']*wr_id=\d+[^"\']*)', m.group(1), re.I)
        if not hm:
            continue
        inner = m.group(2)
        tt = re.search(r'class="t_tit"[^>]*>([\s\S]*?)</p>', inner)
        if not tt:
            continue
        ts = re.search(r'class="t_sub"[^>]*>([\s\S]*?)</p>', inner)
        top = re.search(r'class="t_top"[^>]*>([\s\S]*?)</p>', inner)
        title = clean_text(tt.group(1))
        if ts and clean_text(ts.group(1)):
            title = (title + ' ' + clean_text(ts.group(1))).strip()
        out.append((title, hm.group(1), clean_text(top.group(1)) if top else ''))
    return out

def _parse_chehumy(html_txt, page_url):
    out = []
    pos = [m.start() for m in re.finditer(r'<div class="box">', html_txt)]
    for i, s in enumerate(pos):
        e = pos[i + 1] if i + 1 < len(pos) else len(html_txt)
        b = html_txt[s:e]
        hm = re.search(r'href=["\']([^"\']*review_campaign\.php\?cp_id=\d+[^"\']*)', b)
        nm = re.search(r'class="it_name"[^>]*>([\s\S]*?)</span>', b)
        if not hm or not nm:
            continue
        term = re.search(r'class="term_cp"[^>]*>([\s\S]*?)</span>', b)
        dd = re.search(r'class="dday"[^>]*>([\s\S]*?)</span>', b)
        dday_txt = clean_text(term.group(1)) if term else (clean_text(dd.group(1)) if dd else '')
        out.append((clean_text(nm.group(1)), hm.group(1), dday_txt))
    return out

def _parse_reviewwave(html_txt, page_url):
    out = []
    pos = [m.start() for m in re.finditer(r'<div class="box">', html_txt)]
    for i, s in enumerate(pos):
        e = pos[i + 1] if i + 1 < len(pos) else len(html_txt)
        b = html_txt[s:e]
        hm = re.search(r'href=["\']([^"\']*campaign\.php\?cp_id=\d+[^"\']*)', b)
        nm = re.search(r'class="it_name"[^>]*>([\s\S]*?)</span>', b)
        if not hm or not nm:
            continue
        dd = re.search(r'class="[^"]*dday[^"]*"[^>]*>([\s\S]*?)</span>', b)
        out.append((clean_text(nm.group(1)), hm.group(1), clean_text(dd.group(1)) if dd else ''))
    return out

def _parse_reviewnavi(html_txt, page_url):
    out = []
    for m in re.finditer(r'<article class="([^"]*)">([\s\S]*?)</article>', html_txt):
        cls, b = m.group(1), m.group(2)
        hm = re.search(r'href="(/campaigns/\d+)"', b)
        if not hm:
            continue
        tit = re.search(r'class="[^"]*__title[^"]*"[^>]*>([\s\S]*?)</a>', b)
        dd = re.search(r'class="[^"]*__dDay[^"]*"[^>]*>([\s\S]*?)</span>', b)
        if not tit:
            continue
        dday_txt = clean_text(dd.group(1)) if dd else ''
        if 'cardClosed' in cls:
            dday_txt = '마감'
        out.append((clean_text(tit.group(1)), hm.group(1), dday_txt))
    return out

def _parse_enolja(html_txt, page_url):
    out = []
    for m in re.finditer(r'<article class="devu-card[^"]*"[^>]*>([\s\S]*?)</article>', html_txt):
        b = m.group(1)
        hm = re.search(r'href="(/dv/\d+)"', b)
        if not hm:
            continue
        tit = re.search(r'class="devu-card-title"[^>]*>([\s\S]*?)</div>', b)
        if not tit:
            continue
        t = re.sub(r'<span class="devu-card-loc[^"]*">[\s\S]*?</span>', ' ', tit.group(1))
        title = clean_text(t)
        dd = re.search(r'class="d-day[^"]*"[^>]*>([\s\S]*?)</span>', b)
        badge = re.search(r'class="badge[^"]*">([\s\S]*?)</span>', b)
        dday_txt = clean_text(dd.group(1)) if dd else ''
        if not dday_txt and badge and '리뷰' in clean_text(badge.group(1)):
            dday_txt = '마감'  # 이미 '리뷰 등록' 단계로 넘어간 캠페인
        out.append((title, hm.group(1), dday_txt))
    return out

EXTRA_WEB_PARSERS = {
    "gaboja": _parse_gaboja,
    "shallwe": _parse_shallwe,
    "reviewtong": _parse_reviewtong,
    "assaview": _parse_assaview,
    "odiya": _parse_odiya,
    "openreview": _parse_openreview,
    "weu": _parse_weu,
    "cherrycook": _parse_cherrycook,
    "chuble": _parse_chuble,
    "tojobcn": _parse_tojobcn,
    "ramirami": _parse_ramirami,
    "huki": _parse_huki,
    "chehumy": _parse_chehumy,
    "reviewwave": _parse_reviewwave,
    "reviewnavi": _parse_reviewnavi,
    "enolja": _parse_enolja,
}

def fetch_extra_web(source_name, urls, kind, today_str, now_str, today):
    parser = EXTRA_WEB_PARSERS[kind]
    out = []
    seen = set()
    try:
        for page_url in urls:
            html_txt = None
            for attempt in (1, 2):
                try:
                    req = urllib.request.Request(page_url, headers=UA)
                    with urllib.request.urlopen(req, timeout=10, context=CTX) as resp:
                        html_txt = resp.read(600000).decode("utf-8", "ignore")
                    break
                except Exception as e:
                    print(f"WARN web2 {source_name} {page_url} (try {attempt}): {e}")
                    time.sleep(0.3)
            if html_txt is None:
                continue
            try:
                rows = parser(html_txt, page_url)
                if kind == "odiya":
                    rows = _resolve_odiya_titles(rows)
                for title, href, dday_txt in rows:
                    full_url = urllib.parse.urljoin(page_url, href)
                    if full_url in seen:
                        continue
                    dday, closed = _norm_dday(dday_txt, today)
                    if closed:
                        continue
                    title = _clean_title(title)
                    if not _valid_title(title):
                        continue
                    seen.add(full_url)
                    tags, regions, meta_dday = detect_meta(title)
                    if not dday:
                        dday = meta_dday
                    out.append({
                        "title": title[:120],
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
                print(f"WARN web2 {source_name} parse: {e}")
            time.sleep(0.2)
    except Exception as e:
        print(f"WARN web2 {source_name}: {e}")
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
        futs += [ex.submit(fetch_extra_web, n, us, k, today_str, now_str, today) for n, us, k in EXTRA_WEB_SOURCES]
        for fu in as_completed(futs):
            try:
                items.extend(fu.result())
            except Exception as e:
                print(f"WARN future: {e}")

    # Post-process: some platforms put the countdown only inside the title text
    # (e.g. "... 1일 남음", "마감임박 ..."). When dday is empty, derive it from the title
    # and strip that countdown phrase so the product/offer text stays intact.
    for x in items:
        if not x.get("dday"):
            derived = _derive_dday_from_title(x.get("title", ""))
            if derived:
                x["dday"] = derived
                x["title"] = _strip_dday_phrase(x["title"])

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
        "source_count": len(NAVER_BLOG_FEEDS) + len(WEB_PLATFORMS) + len(DANAWA_SOURCES) + len(EXTRA_WEB_SOURCES),
        "blog_source_count": len(NAVER_BLOG_FEEDS),
        "web_source_count": len(WEB_PLATFORMS) + len(DANAWA_SOURCES) + len(EXTRA_WEB_SOURCES),
        "total_items": len(dedup),
        "source_counts": dict(sorted(source_summary.items(), key=lambda kv: -kv[1])),
        "items": dedup[:1500],
    }
    out_path = Path("campaigns_live.json")
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK: {len(dedup)} items from {payload['source_count']} sources (blog {len(NAVER_BLOG_FEEDS)} + web {len(WEB_PLATFORMS)} + danawa {len(DANAWA_SOURCES)} + extra {len(EXTRA_WEB_SOURCES)})")
    print("Top sources:", list(payload["source_counts"].items())[:15])

if __name__ == "__main__":
    main()
