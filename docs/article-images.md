# Licensed article images

Newly written articles can get a real cover photo and up to two inline photos. The daily job still publishes when this step does nothing.

Research packets stay research. Do not add images to the Google Drive folder. The bot does not scrape tool sites or random web pages.

## What you add

Create a free key at [pexels.com/api](https://www.pexels.com/api/). Add it as a GitHub Actions secret named `PEXELS_API_KEY` (Settings → Secrets and variables → Actions). Cursor Runtime Secrets are not visible to `bot-cron.yml`.

For a local live run, put the same name in `.env`. Do not commit the value.

The secret is optional. If it is empty, `bot-cron.yml` prints a warning and continues. Articles keep the branded cover at `/cover/{category}/{slug}` and have no inline photos.

## What the bot saves

After the quality gate, and only when the key is set:

1. It searches the Pexels API for a landscape photo. The first query is the keyword with the year and filler words removed (`best`, `review`, `tools`, and similar). If no photo description shares a word with that query, it searches a category scene, such as "person writing on a laptop" for AI Writing.
2. It downloads only Pexels' compressed landscape rendition (1200×627), not the original. Files over 800KB, or files that are not JPEG, PNG, or WebP, are skipped.
3. It stores the cover at `apps/web/public/media/{category}/{slug}/cover.jpg` (or `.png` / `.webp`) and up to two body photos as `body-1` and `body-2`.
4. The cover path, alt text, photographer, and photo page go in MDX frontmatter. Body photos are `<Image />` tags under two non-FAQ headings. The FAQ section is left alone.
5. The cron commits `apps/web/public/media/` with the article.

The site uses that file as the on-page cover, the card image, and `og:image`. The branded `/cover/{category}/{slug}` card remains for every article and is what readers see when no cover file was saved.

## Credits

Pexels lets us store and resize their photos. Their API guidelines ask for a visible Pexels link and a photographer credit. Each saved photo is captioned:

Photo by {photographer} on Pexels

"Photo" links to the Pexels photo page, the name links to the photographer, and "Pexels" links to `https://www.pexels.com`. The same caption is on the article cover, on the homepage featured image when that article has a found cover, and under each inline photo.

## When photos are skipped

Any of these keep the article and the branded cover. None of them fail the keyword or turn the daily job red:

| Situation | Log `reason` |
|---|---|
| `PEXELS_API_KEY` unset | `missing_api_key` |
| No relevant photo, or every download was rejected | `no_match` |
| HTTP 401 or 403 | `http_401` / `http_403` |
| HTTP 429 | `http_429` |
| HTTP 500, 502, 503, or 504 | `http_500`, `http_502`, `http_503`, or `http_504` |
| Connection or timeout | `network` |

An auth, rate-limit, or network failure disables further image calls for the rest of that process, so one bad response does not stall the batch. The article MDX is still written.

`--dry-run` logs `status: skipped_dry_run` with the cover query and body queries. It does not call Pexels and it does not write files.

```bash
cd apps/bot && python main.py --batch 1 --dry-run
```

This step does not backfill articles already on the site. A later rewrite of one keyword chooses photos for that new copy only. The cron does not delete old media files, so an unused `body-2.jpg` from an earlier rewrite can remain in git even if the new MDX no longer references it.
