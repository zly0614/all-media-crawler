# Usage Examples

## A. People.com.cn corn topic (10 full articles)

```bash
python scripts/site_search_crawler.py --urls-file reference/samples/people-yumi-urls-10.txt --topic 玉米 --site people.com.cn --limit 10
```

## B. Multi-site discovery

```bash
python scripts/site_search_crawler.py --query 人工智能 --topic 人工智能 --site cctv.com,chinanews.com.cn --per-site-limit 20 --limit 20
```

## C. Download images

```bash
python scripts/download-images.py --dir output/raw/玉米 --concurrent 15
```
