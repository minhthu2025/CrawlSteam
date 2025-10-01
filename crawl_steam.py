import re
import csv
import time
import random
import argparse
from dataclasses import dataclass, asdict, fields
from pathlib import Path
from typing import Optional, List, Dict

import requests
from bs4 import BeautifulSoup
from loguru import logger


BASE_URL = ("https://store.steampowered.com/search/"
            "?sort_by=Reviews_DESC&filter=topsellers&os=win"
            "&supportedlang=vietnamese&count=50&page={page}")

DEFAULT_HEADERS = {"User-Agent": "Mozilla/5.0"}
DEFAULT_COOKIES = {"wants_mature_content": "1", "birthtime": "-2208988800"}


@dataclass
class GameRecord:
    title: str = "N/A"
    description: str = "N/A"
    release_date: str = "N/A"
    genre: str = "N/A"
    review: str = "N/A"
    storage: str = "N/A"
    publisher: str = "N/A"
    price_raw: str = "N/A"
    price_original: str = ""    # có thể trống nếu không giảm giá
    price_final: str = ""       # giá sau giảm, nếu có
    discount: str = ""          # ví dụ: "-20%"
    url: str = ""


# -----------------------------
# 1) HTTP helpers
# -----------------------------
def make_session(headers: Dict[str, str], cookies: Dict[str, str]) -> requests.Session:
    s = requests.Session()
    s.headers.update(headers)
    s.cookies.update(cookies)
    return s


def fetch_soup(session: requests.Session, url: str,
               retries: int = 3, base_sleep: float = 1.0,
               timeout: int = 10) -> Optional[BeautifulSoup]:
    """
    Tải URL → trả về BeautifulSoup hoặc None nếu thất bại sau retries.
    Có backoff: 1s, 2s, 4s (+ jitter nhỏ).
    """
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=timeout)
            resp.raise_for_status()
            return BeautifulSoup(resp.text, "lxml")
        except Exception as e:
            wait = (base_sleep * (2 ** attempt)) + random.random() * 0.5
            logger.warning(f"Lỗi GET {url}: {e}. Thử lại sau {wait:.1f}s")
            time.sleep(wait)
    logger.error(f"Thất bại tải URL sau {retries} lần: {url}")
    return None


# -----------------------------
# 2) Xử lý văn bản & giá
# -----------------------------
def clean_text(text: Optional[str]) -> str:
    return re.sub(r"\s+", " ", text or "").strip() or "N/A"


def parse_price_block(row: BeautifulSoup) -> Dict[str, str]:
    """
    Tách các thông tin giá từ khối kết quả tìm kiếm.
    Hỗ trợ các trường hợp: có/không có giảm giá, nhiều dòng.
    """
    price_raw_el = row.select_one("div.col.search_price, div.search_price")
    price_raw = clean_text(price_raw_el.get_text("\n") if price_raw_el else "")

    # Discount percent nếu có
    discount_el = row.select_one("div.col.search_discount span")
    discount = clean_text(discount_el.get_text() if discount_el else "")

    # Thử nhận dạng 2 số tiền trong price_raw (giá gốc và giá cuối)
    # Không ép định dạng tiền tệ, chỉ tách theo "chuỗi có chữ số"
    money = re.findall(r"[0-9][0-9\.\,\s]*", price_raw)  # đơn giản, đa ngôn ngữ
    price_original, price_final = "", ""
    if discount and len(money) >= 2:
        price_original, price_final = money[0].strip(), money[-1].strip()
    elif not discount and len(money) >= 1:
        price_final = money[-1].strip()

    return {
        "price_raw": price_raw or "N/A",
        "price_original": price_original,
        "price_final": price_final,
        "discount": discount,
    }


def parse_list_row(row: BeautifulSoup) -> GameRecord:
    """
    Rút thông tin cơ bản từ trang danh sách.
    """
    title_el = row.select_one("span.title")
    date_el = row.select_one("div.search_released")
    review_el = row.select_one("span.search_review_summary")

    rec = GameRecord()
    rec.title = clean_text(title_el.get_text() if title_el else "")
    rec.release_date = clean_text(date_el.get_text() if date_el else "")
    rec.review = review_el.get("data-tooltip-html") if review_el else "N/A"
    rec.url = row.get("href", "")

    price_info = parse_price_block(row)
    rec.price_raw = price_info["price_raw"]
    rec.price_original = price_info["price_original"]
    rec.price_final = price_info["price_final"]
    rec.discount = price_info["discount"]

    return rec


def extract_by_subtitle(soup: BeautifulSoup, label_contains: str) -> str:
    """
    Trên trang game, Steam thường có các khối:
    <div class="dev_row">
        <div class="subtitle column">Publisher:</div>
        <div class="summary column"><a>...</a></div>
    </div>
    Hàm này tìm theo subtitle chứa chuỗi label_contains.
    """
    for row in soup.select("div.dev_row"):
        sub = row.select_one(".subtitle")
        if not sub:
            continue
        if label_contains.lower() in sub.get_text(strip=True).lower():
            summary = row.select_one(".summary")
            if summary:
                # Lấy text của tất cả <a>, fallback sang text thô
                links = [a.get_text(strip=True) for a in summary.select("a")]
                return ", ".join([t for t in links if t]) or clean_text(summary.get_text())
    return "N/A"


def parse_detail(soup: Optional[BeautifulSoup]) -> Dict[str, str]:
    """
    Rút mô tả, thể loại, dung lượng, publisher từ trang chi tiết.
    """
    if not soup:
        return {"description": "N/A", "genre": "N/A", "storage": "N/A", "publisher": "N/A"}

    # Mô tả ngắn
    desc_el = soup.select_one("div.game_description_snippet")
    description = clean_text(desc_el.get_text() if desc_el else "")

    # Thể loại (tags phổ biến)
    genres = [clean_text(g.get_text()) for g in soup.select("div.glance_tags.popular_tags a.app_tag")]
    genre = ", ".join([g for g in genres if g and g != "N/A"]) or "N/A"

    # Dung lượng (trong khối yêu cầu hệ thống)
    storage = "N/A"
    for req in soup.select("div.game_area_sys_req"):
        txt = req.get_text(" ")
        if "Storage" in txt or "Dung lượng" in txt:
            storage = clean_text(req.get_text())
            break

    # Publisher đúng nghĩa
    publisher = extract_by_subtitle(soup, "Publisher")

    return {
        "description": description,
        "genre": genre,
        "storage": storage,
        "publisher": publisher,
    }


# -----------------------------
# 3) Luồng chính
# -----------------------------
def crawl(pages: int,
          min_delay: float,
          max_delay: float,
          session: requests.Session) -> List[GameRecord]:
    results: List[GameRecord] = []
    for page in range(1, pages + 1):
        url = BASE_URL.format(page=page)
        logger.info(f"Crawl trang {page}: {url}")
        list_soup = fetch_soup(session, url)
        if not list_soup:
            continue

        rows = list_soup.select("a.search_result_row")
        logger.info(f"Trang {page}: tìm thấy {len(rows)} kết quả")

        for row in rows:
            base = parse_list_row(row)

            # Chi tiết
            detail_soup = fetch_soup(session, base.url)
            detail = parse_detail(detail_soup)

            # Gộp dữ liệu
            rec = GameRecord(
                title=base.title,
                description=detail["description"],
                release_date=base.release_date,
                genre=detail["genre"],
                review=base.review,
                storage=detail["storage"],
                publisher=detail["publisher"],
                price_raw=base.price_raw,
                price_original=base.price_original,
                price_final=base.price_final,
                discount=base.discount,
                url=base.url,
            )
            results.append(rec)

            # Nghỉ ngẫu nhiên để tự nhiên hơn
            delay = random.uniform(min_delay, max_delay)
            time.sleep(delay)
    return results


def write_csv(out_path: Path, records: List[GameRecord]) -> None:
    if not records:
        logger.warning("Không có dữ liệu để ghi CSV.")
        return
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [f.name for f in fields(GameRecord)]
    with out_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in records:
            writer.writerow(asdict(r))
    logger.info(f"Đã xuất dữ liệu vào file {out_path.name}")


def build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Crawl Steam Top Sellers sorted by user reviews.")
    p.add_argument("--pages", type=int, default=2, help="Số trang cần crawl (mặc định: 2).")
    p.add_argument("--out", type=Path, default=Path("steam_top100_sorted.csv"),
                   help="Đường dẫn file CSV output.")
    p.add_argument("--min-delay", type=float, default=0.8, help="Nghỉ tối thiểu giữa các request.")
    p.add_argument("--max-delay", type=float, default=2.0, help="Nghỉ tối đa giữa các request.")
    return p


def main():
    args = build_argparser().parse_args()
    session = make_session(DEFAULT_HEADERS, DEFAULT_COOKIES)
    records = crawl(
        pages=args.pages,
        min_delay=args.min_delay,
        max_delay=args.max_delay,
        session=session,
    )
    write_csv(args.out, records)


if __name__ == "__main__":
    main()