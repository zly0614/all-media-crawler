# Image Download

Use `scripts/download-images.py` after article crawling.

## Command

```bash
python scripts/download-images.py --dir output/raw/<topic> --concurrent 15
```

## Notes

- Reads image URLs from `fullContent.images` in crawl JSON.
- Stores files under `output/images/<topic>/<article_id>/`.
- Skips tiny files and invalid image responses.
