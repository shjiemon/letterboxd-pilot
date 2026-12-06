"""Collect public Letterboxd review cards and write one JSON object per line."""

import argparse
import json
import re
import sys
from collections.abc import Iterator
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright


SORT_PATHS = {
    "newest": "added",
    "activity": "activity"
}


def parse_count(value: str | None) -> int | None:
    """Read an engagement count from a label or data attribute."""
    match = re.search(r"\d[\d,]*", value or "")
    return int(match[0].replace(",", "")) if match else None


def parse_listing(html: str, listing_url: str, film: str) -> tuple[list[dict], str | None]:
    """Extract review records and the next page URL from a listing.

    Record the film slug and resolve links relative to the listing URL.
    Return None for the next page URL when the listing has no next page.
    """
    soup = BeautifulSoup(html, "html.parser")
    collected_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    reviews = []

    for card in soup.select("article.production-viewing"):
        link = card.select_one(".attribution-detail a.context[href]")
        body = card.select_one(".js-review-body")
        if link is None or body is None:
            continue

        rating_icon = card.select_one("svg.-rating[aria-label]")
        rating_label = rating_icon["aria-label"] if rating_icon else None
        rating = None
        if rating_label:
            rating = rating_label.count(
                "★") + (0.5 if "½" in rating_label else 0)

        attribution = link.get_text(" ", strip=True)
        date_element = card.select_one(
            ".content-reactions-strip time[datetime]")
        displayed_date = date_element["datetime"] if date_element else None
        rewatched = None
        if attribution.startswith(("Watched by", "Rewatched by")):
            rewatched = attribution.startswith("Rewatched by")

        likes_counter = card.select_one("[data-likes-page][data-count]")
        likes_label = None
        if likes_counter is not None:
            likes_label = str(likes_counter["data-count"])
        elif likes_link := card.select_one('a[href$="/likes/"]'):
            likes_label = likes_link.get_text(" ", strip=True)
        comments_label = card.select_one('a[href$="#comments"] .label')

        preview = body.select_one(".collapsed-text")
        visible_text = preview if preview is not None else body
        reviews.append(
            {
                "film_slug": film,
                "review_url": urljoin(
                    listing_url,
                    link["href"]  # pyright: ignore[reportArgumentType]
                ),
                "watch_date": displayed_date if rewatched is not None else None,
                "review_added_at": displayed_date if attribution.startswith("Added by") else None,
                "rating": rating,
                "film_heart": card.select_one("svg.inline-liked") is not None,
                "rewatched": rewatched,
                "review_likes": parse_count(likes_label),
                "review_comments": parse_count(
                    comments_label.get_text(
                        " ", strip=True) if comments_label else None
                ),
                "review_text": visible_text.get_text(" ", strip=True),
                "text_truncated": preview is not None,
                "listing_url": listing_url,
                "collected_at_utc": collected_at,
            }
        )

    next_link = soup.select_one("a.next[href]")
    next_url = urljoin(
        listing_url,
        str(next_link["href"]),
    ) if next_link else None

    return reviews, next_url


def iter_listing_reviews(
    page: Page, film: str, sort: str, page_limit: int
) -> Iterator[dict]:
    """Yield review records from one listing order up to the page limit."""
    listing_path = f"/film/{film}/reviews/"
    listing_url = f"https://letterboxd.com{listing_path}by/{SORT_PATHS[sort]}/"
    visited_pages = set()

    for page_number in range(1, page_limit + 1):
        requested_url = urlsplit(listing_url)
        if (
            requested_url.scheme != "https"
            or requested_url.netloc != "letterboxd.com"
            or not requested_url.path.startswith(listing_path)
            or listing_url in visited_pages
        ):
            raise RuntimeError(f"Unexpected pagination link: {listing_url}")
        visited_pages.add(listing_url)

        response = page.goto(
            listing_url, wait_until="domcontentloaded", timeout=25000
        )
        if response is None or not response.ok:
            status = f"HTTP {response.status}" if response else "no response"
            raise RuntimeError(f"{listing_url} returned {status}.")

        reviews, next_url = parse_listing(page.content(), page.url, film)
        if not reviews:
            raise RuntimeError(
                f"No review cards found at {page.url} ({page.title()})."
            )

        yield from reviews
        print(
            f"{sort} page {page_number}: {len(reviews)} reviews from {page.url}",
            file=sys.stderr,
        )
        if next_url is None:
            break
        listing_url = next_url


def collect(film: str, page_limit: int, sort: str = "newest") -> None:
    """Write distinct reviews for a film as JSON Lines to stdout.

    Apply the page limit to each requested sort and record the first
    listing where each sort surfaced the review. Report progress to stderr.
    """
    sorts = tuple(SORT_PATHS) if sort == "both" else (sort,)
    by_url = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=False)
        try:
            page = browser.new_page()
            for listing_sort in sorts:
                for review in iter_listing_reviews(
                    page, film, listing_sort, page_limit
                ):
                    review_url = review["review_url"]
                    listing_url = review["listing_url"]
                    if existing := by_url.get(review_url):
                        existing["listing_sources"].setdefault(
                            listing_sort, listing_url)
                        continue
                    review["listing_sources"] = {listing_sort: listing_url}
                    by_url[review_url] = review
                    if sort != "both":
                        print(json.dumps(review, ensure_ascii=False))
        finally:
            if sort == "both":
                for review in by_url.values():
                    print(json.dumps(review, ensure_ascii=False))
            browser.close()

    print(f"Collected {len(by_url)} distinct reviews.", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--film", default="the-room",
                        help="Letterboxd film slug (default: the-room)")
    parser.add_argument("--pages", default=20, type=int,
                        help="maximum listing pages per sort (default: %(default)s)")
    parser.add_argument("--sort", choices=(*SORT_PATHS, "both"), default="newest",
                        help="listing order (default: %(default)s)")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", args.film):
        parser.error("--film must be a Letterboxd slug, such as the-room")
    if args.pages < 1:
        parser.error("--pages must be at least 1")

    try:
        collect(args.film, args.pages, args.sort)
    except (PlaywrightError, RuntimeError) as error:
        print(f"Collection stopped: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
