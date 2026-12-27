# vocaro-chart-data

Hourly YouTube view counts for the songs on the "보카로 차트" page.

- `songs.json` — the video ids to track (kept in sync by the chart's hourly Claude task).
- `.github/workflows/views.yml` — runs every hour, calls the YouTube Data API (`videos.list`, 50 ids per call,
  1 quota unit each) with the `YT_API_KEY` repository secret, and commits `data/latest.json`.
- `scripts/build_snapshot.py` — used by the Claude task to turn `data/latest.json` into the page's snapshot,
  with the same sanity checks as before (a count may not fall, or jump by more than 50% + 3M in an hour).

## owleduent

View counts of every video of the YouTube channel @owleduent, for the separate "듀오링노 차트" page.
`.github/workflows/owleduent.yml` runs `scripts/channel_chart.py` and commits `owleduent/chart.json`
(values at each full hour: hourly for 8 days, 6-hourly for 120 days, 12:00 for 400 days) and `owleduent/noon.jsonl` (12:00 of every day, never thinned). `owleduent/ranks.json` holds every video's
hourly place on the 1-hour chart. The page's check button makes its
task push `owleduent/tick.txt`, which starts a full reading at once. Nothing here touches the Vocaloid chart's files.

`scripts/owl_requests.py` and `.github/workflows/owl-thumbs.yml` fetch the current YouTube thumbnail of a parody's Vocaloid
original into `owleduent/thumbs/` when a viewer asks for it on that page (`thumbs_ask.json` is the request,
`thumbs_done.json` the answer). Videos that are not Vocaloid originals are refused.

`owleduent/extra.json` lists videos of other channels that a viewer added to that chart by their links; they are counted
from then on. The page's Claude task rewrites it when a button on the page is pressed.
