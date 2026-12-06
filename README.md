# Letterboxd review collector

This pilot collects public Letterboxd reviews of *The Room* (2003) for a project on how reviewers express enjoyment of films in Letterboxd’s [Low Rated, Most Loved list](https://letterboxd.com/crew/list/low-rated-most-loved-top-50-by-highest-total/). Playwright opens the review listings in Chrome and follows their **Older** or **Next** links. Beautiful Soup extracts the information shown on each review card.

## Setup

Use Python 3.11 or later and an installed copy of Google Chrome. From the project folder, create a virtual environment if you need one:

```bash
python3 -m venv .venv
```

Install the pilot’s dependencies into that environment:

```bash
./.venv/bin/python -m pip install "beautifulsoup4==4.15.0" "playwright==1.65.3"
```

## Run the pilot

```bash
./.venv/bin/python collect_reviews.py --film the-room --sort both --pages 2
```

For live collection, specify one Letterboxd film slug with `--film` or several with `--films` and a comma-separated list. `--sort` accepts `newest` (the default), `activity`, or `both`. `--pages` sets the maximum number of pages **per film and sort** and defaults to 20 for live collection. The example requests two pages each of **Newest First** and **Review Activity**.

In an interactive terminal, the script saves reviews to a timestamped JSONL file in `output/`. The terminal shows progress, the final review count, and the file path. Use `--output FILE` to choose a new file, or `--output -` to write the records to stdout. Piping or redirecting stdout also keeps the existing JSONL behavior.

The script retries temporary failures up to twice, including timeouts and HTTP 429 or 503 responses. It waits at least as long as a valid `Retry-After` value and stops if the server asks it to wait more than 60 seconds. An HTTP 403 or a Cloudflare browser challenge stops the run immediately. The script identifies challenges using the `cf-mitigated` response header. On failure, it reports the cause, exits with a nonzero status, and preserves the reviews collected so far.

Each distinct review has one record. When a review appears in both sorts, its record lists both sources.

On 6 December 2026, the [newest-first listing for The Room](https://letterboxd.com/film/the-room/reviews/by/added/page/256/) stopped offering an **Older** link at page 256. The site's [earliest-first listing](https://letterboxd.com/film/the-room/reviews/by/added-earliest/) shows entries going back years. Each sort provides a different selection of reviews.

## Import pages saved in Chrome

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

```bash
./.venv/bin/python collect_reviews.py --saved
```

`--saved` reads both sorts from every film folder with matching snapshots under `saved-pages/`. Use `--film` for one folder or `--films` for a comma-separated selection:

```bash
./.venv/bin/python collect_reviews.py --saved --film the-room
./.venv/bin/python collect_reviews.py --saved --films the-room,twilight,cats
```

Use `--sort` to import one sort or `--pages` to limit the number of files per film and sort. To use another input directory, pass `--saved-pages DIR` and choose `--sort both` if you want both sorts. A multi-film run writes one JSONL file with the film slug in each record.

The collector reads files in page order. It parses the same review fields, deduplicates by review URL, and records the sources from the filenames. It processes the files locally with zero network requests. The collection timestamp records when the files were parsed.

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

The initial test returned 24 distinct reviews from two pages of *The Room*. Two cards displayed truncated text. The script reads the listings, so those records contain the visible preview. Generated review files in `output/` are ignored by Git.
