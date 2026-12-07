"""Extract Letterboxd reviews from saved HTML and export JSON Lines and CSV."""

import argparse
import csv
import json
import re
import sys
from collections.abc import Iterator
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from typing import TextIO
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup


DEFAULT_SAVED_PAGES = Path("saved-pages")
FILM_SLUG_REGEX = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

SORT_PATHS = {
    "newest": "added",
    "activity": "activity"
}

SORT_LABELS = {
    "newest": "Newest First",
    "activity": "Review Activity"
}

# the CSV fields for the reviews, in order
CSV_FIELDS = (
    "film_slug",
    "review_url",
    "watch_date",
    "review_added_at",
    "rating",
    "film_heart",
    "rewatched",
    "review_likes",
    "review_comments",
    "review_text",
    "text_truncated",
    "listing_url",
    "collected_at_utc",
)


def parse_count(value: str | None) -> int | None:
    """Read an engagement count from a label or data attribute."""
    match = re.search(r"\d[\d,]*", value or "")
    return int(match[0].replace(",", "")) if match else None


def parse_listing(html: str, listing_url: str, film: str) -> list[dict]:
    """Extract review records from a saved listing.

    Record the film slug and resolve links relative to the listing URL.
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

    return reviews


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
        and FILM_SLUG_REGEX.fullmatch(folder.name)
        and any(saved_listing_files(folder, order) for order in sorts)
    ]


def iter_saved_listing_reviews(
    directory: Path, film: str, sort: str, page_limit: int | None
) -> Iterator[dict]:
    """Extract reviews from local HTML files named by sort and page number."""
    base_url = f"https://letterboxd.com/film/{film}/reviews/by/{SORT_PATHS[sort]}/"
    for page_number, path in saved_listing_files(directory, sort)[:page_limit]:
        listing_url = base_url if page_number == 1 else f"{base_url}page/{page_number}/"
        reviews = parse_listing(path.read_text(
            encoding="utf-8-sig"), listing_url, film)
        if not reviews:
            raise RuntimeError(
                f"No review cards found in {path}. Save the listing as HTML.")
        if any(f"/film/{film}/" not in urlsplit(review["review_url"]).path for review in reviews):
            raise RuntimeError(
                f"{path} contains review links for a different film.")

        yield from reviews
        print(
            f"  {SORT_LABELS[sort]}: {len(reviews)} review cards from {path.name}.", file=sys.stderr)


def iter_reviews(
    film: str, page_limit: int | None, sorts: tuple[str, ...], saved_pages: Path
) -> Iterator[tuple[str, dict]]:
    """Read the requested sorts from one film's saved-page folder."""
    film_directory = saved_pages / film
    if not film_directory.is_dir():
        raise RuntimeError(
            f"Saved-page folder for {film} not found: {film_directory}")
    found_reviews = False
    for sort in sorts:
        for review in iter_saved_listing_reviews(film_directory, film, sort, page_limit):
            found_reviews = True
            yield sort, review
    if not found_reviews:
        raise RuntimeError(
            f"No saved pages for the requested sort in {film_directory}.")


def write_review(
    review: dict, destination: TextIO, csv_writer: csv.DictWriter | None
) -> None:
    """Write a review to JSON Lines and include the selected fields in CSV."""
    print(json.dumps(review, ensure_ascii=False), file=destination)
    if csv_writer is not None:
        row = {field: review[field] for field in CSV_FIELDS}
        csv_writer.writerow(row)


def collect(
    film: str,
    page_limit: int | None,
    sort: str = "both",
    destination: TextIO | None = None,
    saved_pages: Path = DEFAULT_SAVED_PAGES,
    csv_writer: csv.DictWriter | None = None,
) -> None:
    """Write distinct reviews for a film to the requested outputs.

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
                existing["listing_sources"].setdefault(
                    listing_sort, listing_url)
                continue
            review["listing_sources"] = {listing_sort: listing_url}
            by_url[review_url] = review
            if sort != "both":
                # pyright: ignore[reportArgumentType]
                write_review(review, destination, csv_writer)
    finally:
        if sort == "both":
            for review in by_url.values():
                # pyright: ignore[reportArgumentType]
                write_review(review, destination, csv_writer)
        print(f"Collected {len(by_url)} distinct reviews.", file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    """Define the command-line options and their defaults."""
    parser = argparse.ArgumentParser(description=__doc__)
    film_selection = parser.add_mutually_exclusive_group()
    film_selection.add_argument("--film", metavar="SLUG",
                                help="one Letterboxd film slug")
    film_selection.add_argument("--films", metavar="SLUGS",
                                help="comma-separated Letterboxd film slugs")
    parser.add_argument("--pages", type=int,
                        help="maximum pages per sort and film (default: all saved files)")
    parser.add_argument("--sort", choices=(*SORT_PATHS, "both"), default="both",
                        help="listing order (default: %(default)s)")
    parser.add_argument("--output", metavar="FILE",
                        help="base filename for timestamped JSONL and CSV, or - for JSONL on stdout")
    saved_source = parser.add_mutually_exclusive_group()
    saved_source.add_argument("--saved", dest="saved_pages", action="store_const",
                              const=DEFAULT_SAVED_PAGES,
                              help="use the default saved-pages/ folder")
    saved_source.add_argument("--saved-pages", type=Path, metavar="DIR",
                              help="read local HTML files from DIR/<film-slug>/")
    parser.set_defaults(saved_pages=DEFAULT_SAVED_PAGES)
    return parser


def parse_film_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> list[str]:
    """Create a list of films using the film(s) command line argument"""
    films = []
    if args.films is not None:
        films = list(dict.fromkeys(
            slug.strip() for slug in args.films.split(",")
        ))
    elif args.film is not None:
        films = [args.film.strip()]
    for film in films:
        # check if supplied film slugs are formatted correctly
        if not FILM_SLUG_REGEX.fullmatch(film):
            parser.error(f"Invalid Letterboxd film slug: {film!r}")
    return films


def construct_output_filename_and_path(sort: str, films: list[str]) -> Path:
    """Construct the default JSONL base path for the selected films."""
    output_label = films[0] if len(films) == 1 else "films"
    output_path = Path("output") / \
        f"{output_label}-{sort}.jsonl"

    return output_path


def prepare_output_files(output_path, outputs):
    if output_path is None:
        return None, None, False, sys.stdout, None  # JSONL on stdout.

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S-%fZ")
    output_path = output_path.with_stem(f"{output_path.stem}-{timestamp}")
    csv_path = output_path.with_suffix(".csv")
    if output_path.suffix.lower() == ".csv":
        csv_path = output_path
        output_path = output_path.with_suffix(".jsonl")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    destination = outputs.enter_context(
        output_path.open("x", encoding="utf-8"))
    try:
        csv_file = outputs.enter_context(
            csv_path.open("x", encoding="utf-8", newline=""))
    except (OSError, KeyboardInterrupt):
        destination.close()
        # Remove the JSONL file if opening the CSV failed.
        output_path.unlink()
        raise
    created_files = True
    csv_writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
    csv_writer.writeheader()
    return output_path, csv_path, created_files, destination, csv_writer


def process_film_reviews(
    output: str | None,
    page_limit: int | None,
    sort: str,
    saved_pages: Path,
    films: list[str],
) -> tuple[Path | None, Path | None, bool, int]:
    """Collect reviews for the selected films and return output status.

    The returned tuple contains the JSONL path, CSV path, whether output files
    were created, and the process exit code.
    """

    output_path = None
    csv_path = None
    created_files = False
    exit_code = 0

    try:
        if not films:
            films = discover_saved_films(saved_pages, sort)
            if not films:
                raise RuntimeError(
                    f"No film folders with matching saved pages in {saved_pages}.")

        if output is not None and output != "-":
            output_path = Path(output).expanduser()
        elif output is None and sys.stdout.isatty():
            output_path = construct_output_filename_and_path(sort, films)

        with ExitStack() as outputs:
            output_path, csv_path, created_files, destination, csv_writer = prepare_output_files(
                output_path, outputs)

            for index, film in enumerate(films, start=1):
                if len(films) > 1:
                    print(f"{film} ({index}/{len(films)})", file=sys.stderr)
                collect(film,
                        page_limit,
                        sort,
                        destination,
                        saved_pages,
                        csv_writer
                        )
    except KeyboardInterrupt:
        print("Collection cancelled.", file=sys.stderr)
        exit_code = 130
    except (OSError, RuntimeError) as error:
        problem = str(error).partition("\n")[0] or type(error).__name__
        print(f"Collection stopped: {problem}", file=sys.stderr)
        exit_code = 1

    return output_path, csv_path, created_files, exit_code


def main() -> int:

    # Build the parser to define command-line options
    parser = build_parser()

    # Get args that specify (for example) the film(s),
    # sorting method, and number of review pages to process
    args = parser.parse_args()
    page_limit = args.pages
    sort = args.sort
    saved_pages = args.saved_pages.expanduser()

    films = parse_film_args(parser, args)

    if page_limit is not None and page_limit < 1:
        parser.error("--pages must be at least 1")

    output_path, csv_path, created_files, exit_code = process_film_reviews(
        args.output, page_limit, sort, saved_pages, films
    )

    if created_files:
        result = "Partial output" if exit_code else "Output"
        print(f"{result} (JSONL): {output_path}", file=sys.stderr)
        print(f"{result} (CSV): {csv_path}", file=sys.stderr)

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
