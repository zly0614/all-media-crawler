# Python Workflow

This repository uses Python-only crawling.

## Main scripts

- `scripts/site_search_crawler.py`: discover/crawl full articles
- `scripts/download-images.py`: download images from crawl JSON
- `scripts/test-env.py`: environment check

## Crawl modes

1. Site-search mode
- input: `--query`
- output: topic JSON + Markdown

2. URL-file mode (recommended)
- input: `--urls-file`
- output: topic JSON + Markdown

## Output layout

- `output/raw/<topic>/YYYY-MM-DD-<topic>.json`
- `output/raw/<topic>/YYYY-MM-DD-<topic>-site-search-urls.txt`
- `output/articles/<topic>/*.md`
