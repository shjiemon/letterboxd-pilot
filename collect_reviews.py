"""Collect public Letterboxd review cards and write one JSON object per line."""

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright


def parse_listing(html: str, listing_url: str, film: str) -> tuple[list[dict], str | None]:
    """Extract review records and the next page URL from a listing.

    Record the film slug and resolve links relative to the listing URL.
    Return None for the next page URL when the Older link is absent.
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
        watch_date = card.select_one(".content-reactions-strip time[datetime]")
        rewatched = None
        if attribution.startswith(("Watched by", "Rewatched by")):
            rewatched = attribution.startswith("Rewatched by")

        preview = body.select_one(".collapsed-text")
        visible_text = preview if preview is not None else body
        reviews.append(
            {
                "film_slug": film,
                "review_url": urljoin(
                    listing_url,
                    link["href"]  # pyright: ignore[reportArgumentType]
                ),
                "watch_date": watch_date["datetime"] if watch_date else None,
                "rating": rating,
                "film_heart": card.select_one("svg.inline-liked") is not None,
                "rewatched": rewatched,
                "review_text": visible_text.get_text(" ", strip=True),
                "text_truncated": preview is not None,
                "listing_url": listing_url,
                "collected_at_utc": collected_at,
            }
        )

    older_link = next(
        (a for a in soup.select("a[href]")
         if a.get_text(" ", strip=True) == "Older"),
        None,
    )
    next_url = urljoin(
        listing_url,
        older_link["href"]  # pyright: ignore[reportArgumentType]
    ) if older_link else None

    return reviews, next_url


def collect(film: str, page_limit: int) -> None:
    """Write distinct reviews for a film slug as JSON Lines to stdout.

    Start at the newest reviews and follow Older links up to the page
    limit. Report progress to stderr.
    """
    listing_path = f"/film/{film}/reviews/"
    listing_url = f"https://letterboxd.com{listing_path}by/added/"
    visited_pages = set()
    seen_reviews = set()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=False)
        try:
            page = browser.new_page()
            for page_number in range(1, page_limit + 1):
                requested_url = urlsplit(listing_url)
                if (
                    requested_url.scheme != "https"
                    or requested_url.netloc != "letterboxd.com"
                    or not requested_url.path.startswith(listing_path)
                    or listing_url in visited_pages
                ):
                    raise RuntimeError(
                        f"Unexpected pagination link: {listing_url}")
                visited_pages.add(listing_url)

                response = page.goto(
                    listing_url, wait_until="domcontentloaded", timeout=25000)
                if response is None or not response.ok:
                    status = f"HTTP {response.status}" if response else "no response"
                    raise RuntimeError(f"{listing_url} returned {status}.")

                reviews, next_url = parse_listing(
                    page.content(), page.url, film)
                if not reviews:
                    raise RuntimeError(
                        f"No review cards found at {page.url} ({page.title()}).")

                added = 0
                for review in reviews:
                    review_url = review["review_url"]
                    if review_url in seen_reviews:
                        continue
                    seen_reviews.add(review_url)
                    print(json.dumps(review, ensure_ascii=False))
                    added += 1

                print(
                    f"Page {page_number}: {added} new reviews from {page.url}", file=sys.stderr)
                if next_url is None:
                    break
                listing_url = next_url
        finally:
            browser.close()

    print(f"Collected {len(seen_reviews)} distinct reviews.", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--film", default="the-room",
                        help="Letterboxd film slug (default: the-room)")
    parser.add_argument("--pages", default=2, type=int,
                        help="maximum listing pages (default: 2)")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", args.film):
        parser.error("--film must be a Letterboxd slug, such as the-room")
    if args.pages < 1:
        parser.error("--pages must be at least 1")

    try:
        collect(args.film, args.pages)
    except (PlaywrightError, RuntimeError) as error:
        print(f"Collection stopped: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
