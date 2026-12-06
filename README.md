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
mkdir -p output
./.venv/bin/python collect_reviews.py --film the-room --sort both --pages 2 > output/the-room-both-pilot.jsonl
```

`--film` accepts a Letterboxd film slug and defaults to `the-room`. `--sort` accepts `newest` (the default), `activity`, or `both`. `--pages` sets the maximum number of pages **per sort** and defaults to 20. The example requests two pages each of **Newest First** and **Review Activity**.

The script prints progress to the terminal and writes one JSON record per distinct review to the output file. In combined mode, a review that appears in both sorts has one record with both listing sources. If a request fails, the script reports the error and exits with a nonzero status. The output then contains the reviews collected before the failure.

On 6 December 2026, the [newest-first listing for The Room](https://letterboxd.com/film/the-room/reviews/by/added/page/256/) stopped offering an **Older** link at page 256. The site's [earliest-first listing](https://letterboxd.com/film/the-room/reviews/by/added-earliest/) shows entries going back years. Each sort provides a different selection of reviews.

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
