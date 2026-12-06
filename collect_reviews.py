"""Collect public Letterboxd review cards and write one JSON object per line."""

import argparse
import json
import re
import sys
from collections.abc import Iterator
from contextlib import nullcontext
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from time import sleep
from typing import TextIO
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, sync_playwright


SORT_PATHS = {
    "newest": "added",
    "activity": "activity"
}
SORT_LABELS = {"newest": "Newest First", "activity": "Review Activity"}
FILM_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
RETRYABLE_STATUSES = {408, 429, 500, 502, 503, 504}
RETRYABLE_NETWORK_ERROR = re.compile(
    r"net::ERR_(?:CONNECTION_RESET|CONNECTION_CLOSED|CONNECTION_TIMED_OUT|"
    r"NETWORK_CHANGED|TIMED_OUT)\b"
)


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


def retry_after_seconds(header: str | None) -> float:
    """Read the server's requested delay in seconds or as an HTTP date."""
    if not header:
        return 0
    header = header.strip()
    try:
        if header.isdecimal():
            return int(header)
        deadline = parsedate_to_datetime(header)
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)
        return max(0, (deadline - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return 0


def load_listing(page: Page, url: str, label: str) -> None:
    """Load a page with up to two retries for temporary failures."""
    for attempt in range(1, 4):
        retry_after = None
        try:
            response = page.goto(url, wait_until="domcontentloaded", timeout=25000)
        except PlaywrightTimeoutError:
            problem = "timed out"
        except PlaywrightError as error:
            transient = RETRYABLE_NETWORK_ERROR.search(str(error))
            if transient is None:
                raise
            problem = transient[0]
        else:
            if response is None:
                problem = "no response"
            else:
                if response.header_value("cf-mitigated") == "challenge":
                    raise RuntimeError(
                        f"{label} received a Cloudflare browser challenge "
                        f"(HTTP {response.status}, {url})."
                    )
                if response.ok:
                    return
                problem = f"HTTP {response.status}"
                if response.status not in RETRYABLE_STATUSES:
                    raise RuntimeError(f"{label} returned {problem} ({url}).")
                retry_after = response.header_value("retry-after")

        if attempt == 3:
            raise RuntimeError(f"{label} failed after {attempt} attempts ({problem}, {url}).")
        delay = max(2 ** attempt, retry_after_seconds(retry_after))
        if delay > 60:
            raise RuntimeError(f"{label} returned {problem} and requested a {delay:.0f}s wait.")
        print(f"  {label} failed ({problem}). Retrying in {delay:.0f}s.", file=sys.stderr)
        sleep(delay)


def iter_listing_reviews(
    page: Page, film: str, sort: str, page_limit: int
) -> Iterator[dict]:
    """Yield review records from one listing order up to the page limit."""
    listing_path = f"/film/{film}/reviews/"
    listing_url = f"https://letterboxd.com{listing_path}by/{SORT_PATHS[sort]}/"
    visited_pages = set()
    label = SORT_LABELS[sort]
    cards_read = 0
    print(f"{label}: page limit {page_limit}.", file=sys.stderr)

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

        load_listing(page, listing_url, f"{label} page {page_number}")
        reviews, next_url = parse_listing(page.content(), page.url, film)
        if not reviews:
            raise RuntimeError(
                f"No review cards found at {page.url} ({page.title()})."
            )

        yield from reviews
        cards_read += len(reviews)
        if page_number == 1 or page_number % 5 == 0 or page_number == page_limit or next_url is None:
            print(
                f"  {label}: page {page_number}/{page_limit}, {cards_read} review cards.",
                file=sys.stderr,
            )
        if next_url is None:
            break
        listing_url = next_url


def saved_listing_files(directory: Path, sort: str) -> list[tuple[int, Path]]:
    """Find saved HTML files for the sort in page-number order."""
    snapshots = []
    for path in directory.glob(f"{sort}-*.html"):
        match = re.fullmatch(rf"{sort}-([1-9][0-9]*)\.html", path.name)
        if match and path.is_file():
            snapshots.append((int(match[1]), path))
    return sorted(snapshots)


def discover_saved_films(directory: Path, sort: str) -> list[str]:
    """Find film folders with saved pages for at least one requested sort."""
    sorts = tuple(SORT_PATHS) if sort == "both" else (sort,)
    return [
        folder.name
        for folder in sorted(directory.iterdir())
        if folder.is_dir()
        and FILM_SLUG.fullmatch(folder.name)
        and any(saved_listing_files(folder, order) for order in sorts)
    ]


def iter_saved_listing_reviews(
    directory: Path, film: str, sort: str, page_limit: int | None
) -> Iterator[dict]:
    """Extract reviews from local HTML files named by sort and page number."""
    base_url = f"https://letterboxd.com/film/{film}/reviews/by/{SORT_PATHS[sort]}/"
    for page_number, path in saved_listing_files(directory, sort)[:page_limit]:
        listing_url = base_url if page_number == 1 else f"{base_url}page/{page_number}/"
        reviews, _ = parse_listing(path.read_text(encoding="utf-8-sig"), listing_url, film)
        if not reviews:
            raise RuntimeError(f"No review cards found in {path}. Save the listing as HTML.")
        if any(f"/film/{film}/" not in urlsplit(review["review_url"]).path for review in reviews):
            raise RuntimeError(f"{path} contains review links for a different film.")

        yield from reviews
        print(f"  {SORT_LABELS[sort]}: {len(reviews)} review cards from {path.name}.", file=sys.stderr)


def iter_reviews(
    film: str, page_limit: int | None, sorts: tuple[str, ...], saved_pages: Path | None
) -> Iterator[tuple[str, dict]]:
    """Read each requested sort from the selected input source."""
    if saved_pages is not None:
        film_directory = saved_pages / film
        if not film_directory.is_dir():
            raise RuntimeError(f"Saved-page folder for {film} not found: {film_directory}")
        found_reviews = False
        for sort in sorts:
            for review in iter_saved_listing_reviews(film_directory, film, sort, page_limit):
                found_reviews = True
                yield sort, review
        if not found_reviews:
            raise RuntimeError(f"No saved pages for the requested sort in {film_directory}.")
        return

    live_page_limit = page_limit if page_limit is not None else 20
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=False)
        try:
            page = browser.new_page()
            for sort in sorts:
                for review in iter_listing_reviews(page, film, sort, live_page_limit):
                    yield sort, review
        finally:
            browser.close()


def collect(
    film: str,
    page_limit: int | None,
    sort: str = "newest",
    destination: TextIO | None = None,
    saved_pages: Path | None = None,
) -> None:
    """Write distinct reviews for a film as JSON Lines.

    Apply the page limit to each requested sort and record the first
    listing where each sort surfaced the review. Report progress to stderr.
    """
    sorts = tuple(SORT_PATHS) if sort == "both" else (sort,)
    by_url: dict[str, dict] = {}
    destination = sys.stdout if destination is None else destination
    try:
        for listing_sort, review in iter_reviews(film, page_limit, sorts, saved_pages):
            review_url = review["review_url"]
            listing_url = review["listing_url"]
            if existing := by_url.get(review_url):
                existing["listing_sources"].setdefault(listing_sort, listing_url)
                continue
            review["listing_sources"] = {listing_sort: listing_url}
            by_url[review_url] = review
            if sort != "both":
                print(json.dumps(review, ensure_ascii=False), file=destination)
    finally:
        if sort == "both":
            for review in by_url.values():
                print(json.dumps(review, ensure_ascii=False), file=destination)
        print(f"Collected {len(by_url)} distinct reviews.", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    film_selection = parser.add_mutually_exclusive_group()
    film_selection.add_argument("--film", metavar="SLUG",
                                help="one Letterboxd film slug")
    film_selection.add_argument("--films", metavar="SLUGS",
                                help="comma-separated Letterboxd film slugs")
    parser.add_argument("--pages", type=int,
                        help="maximum pages per sort (default: 20 live, all saved files offline)")
    parser.add_argument("--sort", choices=(*SORT_PATHS, "both"),
                        help="listing order (default: newest, or both with --saved)")
    parser.add_argument("--output", metavar="FILE",
                        help="JSONL file, or - for stdout (terminal default: output/)")
    saved_source = parser.add_mutually_exclusive_group()
    saved_source.add_argument("--saved", action="store_true",
                              help="import film folders from saved-pages/")
    saved_source.add_argument("--saved-pages", type=Path, metavar="DIR",
                              help="read local HTML files from DIR/<film-slug>/")
    args = parser.parse_args()
    page_limit = args.pages
    sort = args.sort or ("both" if args.saved else "newest")
    saved_pages = Path("saved-pages") if args.saved else args.saved_pages
    if saved_pages is not None:
        saved_pages = saved_pages.expanduser()

    films = []
    if args.films is not None:
        films = list(dict.fromkeys(slug.strip() for slug in args.films.split(",")))
    elif args.film is not None:
        films = [args.film.strip()]
    for film in films:
        if not FILM_SLUG.fullmatch(film):
            parser.error(f"Invalid Letterboxd film slug: {film!r}")
    if not films and saved_pages is None:
        parser.error("Live collection requires --film SLUG or --films SLUGS.")
    if page_limit is not None and page_limit < 1:
        parser.error("--pages must be at least 1")

    output_path = None
    created_file = False
    exit_code = 0
    try:
        if saved_pages is not None and not films:
            films = discover_saved_films(saved_pages, sort)
            if not films:
                raise RuntimeError(f"No film folders with matching saved pages in {saved_pages}.")

        if args.output is None and sys.stdout.isatty():
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            output_label = films[0] if len(films) == 1 else "films"
            output_path = Path("output") / f"{output_label}-{sort}-{timestamp}.jsonl"
        elif args.output not in (None, "-"):
            output_path = Path(args.output).expanduser()

        if output_path is not None:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output = output_path.open("x", encoding="utf-8")
        else:
            output = nullcontext(sys.stdout)
        with output as destination:
            created_file = output_path is not None
            for index, film in enumerate(films, start=1):
                if len(films) > 1:
                    print(f"{film} ({index}/{len(films)})", file=sys.stderr)
                collect(film, page_limit, sort, destination, saved_pages)
    except KeyboardInterrupt:
        print("Collection cancelled.", file=sys.stderr)
        exit_code = 130
    except (OSError, PlaywrightError, RuntimeError) as error:
        problem = str(error).partition("\n")[0] or type(error).__name__
        print(f"Collection stopped: {problem}", file=sys.stderr)
        exit_code = 1

    if created_file:
        result = "Partial output" if exit_code else "Output"
        print(f"{result}: {output_path}", file=sys.stderr)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
