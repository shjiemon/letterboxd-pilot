# Letterboxd review collector

This project examines how reviewers express enjoyment of films in Letterboxd’s [Low Rated, Most Loved list](https://letterboxd.com/crew/list/low-rated-most-loved-top-50-by-highest-total/). Save the review listings in Chrome, then use the collector to extract the review cards from those files with Beautiful Soup.

## Setup

Use Python 3.11 or later. From the project folder, create a virtual environment if you need one:

```bash
python3 -m venv .venv
```

Install Beautiful Soup into that environment:

```bash
./.venv/bin/python -m pip install "beautifulsoup4==4.15.0"
```

## Save review pages in Chrome

1. Make a subfolder under `saved-pages/` named after the film’s Letterboxd slug. For *The Room*, use `saved-pages/the-room/`.
2. Open the film's **Newest First** or **Review Activity** listing in regular Chrome. Once you can see the reviews, press **Cmd+S** and save as **Webpage, HTML Only**.
3. Use the actual sort and page number in the filename.

```text
saved-pages/
  the-room/
    newest-1.html
    newest-2.html
    activity-1.html
    activity-2.html
```

## Run the collector

With no options, the collector imports every film folder with snapshots under `saved-pages/`. Use `--film` for one folder or `--films` for a comma-separated selection:

```bash
./.venv/bin/python collect_reviews.py
./.venv/bin/python collect_reviews.py --film the-room
./.venv/bin/python collect_reviews.py --films the-room,twilight,cats
```

The collector reads both sorts by default. Use `--sort newest` or `--sort activity` to import one sort and `--pages` to limit the number of files per film and sort. Use `--saved-pages DIR` for a different input directory. The `--saved` option selects the default `saved-pages/` folder.

In an interactive terminal, the collector writes matching timestamped `.jsonl` and `.csv` files to `output/` and prints the review count and both paths. Use `--output FILE` to choose a base filename for the pair. For example, `--output output/reviews.jsonl` writes `output/reviews-<timestamp>.jsonl` and `output/reviews-<timestamp>.csv` with the same UTC timestamp. Use `--output -`, a pipe, or redirection for JSONL on stdout.

The collector processes files locally in page order. It deduplicates by review URL and records both listing sources when a review appears in both sorts. The collection timestamp records when the files were parsed.

## Review data

| Fields | Contents |
| --- | --- |
| `film_slug`, `review_url` | Film identifier and review permalink |
| `watch_date`, `review_added_at` | Watch date on a **Watched by** or **Rewatched by** card, or the timestamp on an **Added by** card |
| `rating` | Stars out of five, including half-stars. Unrated reviews have a value of `null`. |
| `film_heart` | Whether the reviewer marked the film with a heart |
| `rewatched` | Whether the card marks the viewing as a rewatch. If the card provides neither a watch nor a rewatch label, the value is `null`. |
| `review_likes`, `review_comments` | Engagement counts for the review. Unavailable counts have a value of `null`. |
| `review_text`, `text_truncated` | Text shown on the listing and whether the card displays a preview |
| `listing_url`, `collected_at_utc` | First source listing and collection timestamp |
| `listing_sources` | Mapping from each sort that surfaced the review to its listing page URL |

The CSV includes the review permalink (`review_url`) and the first listing where it appeared (`listing_url`). The full `listing_sources` mapping is available in JSONL. Missing CSV values appear as empty cells.

When a saved review card shows a preview, its record contains the preview text. Git ignores the snapshots in `saved-pages/` and the generated files in `output/`.
