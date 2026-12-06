# Letterboxd review collector

This pilot collects public Letterboxd reviews of *The Room* (2003) for a project on how reviewers express enjoyment of films in Letterboxd’s [Low Rated, Most Loved list](https://letterboxd.com/crew/list/low-rated-most-loved-top-50-by-highest-total/). Playwright opens the chronological review listing in Chrome and follows its **Older** links. Beautiful Soup extracts the information shown on each review card.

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
mkdir -p output
./.venv/bin/python collect_reviews.py --film the-room --pages 2 > output/the-room-reviews.jsonl
```

`--film` accepts a Letterboxd film slug and defaults to `the-room`. `--pages` sets the maximum number of listing pages and defaults to two. The script prints progress to the terminal and writes one JSON record per distinct review to the output file.

## Review data

| Fields | Contents |
| --- | --- |
| `film_slug`, `review_url` | Film identifier and review permalink |
| `watch_date` | The watch date shown on the card, when available |
| `rating` | Stars out of five, including half-stars. Unrated reviews have a value of `null`. |
| `film_heart` | Whether the reviewer marked the film with a heart |
| `rewatched` | Whether the card marks the viewing as a rewatch. If the card provides neither a watch nor a rewatch label, the value is `null`. |
| `review_text`, `text_truncated` | Text shown on the listing and whether the card displays a preview |
| `listing_url`, `collected_at_utc` | Source listing and collection timestamp |

The initial test returned 24 distinct reviews from two pages of *The Room*. Two cards displayed truncated text. The script reads the listings, so those records contain the visible preview. Generated review files in `output/` are ignored by Git.
