#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
🖼️ 图片批量下载器 - Python 高性能版
配合 Node.js 爬虫使用，专门负责图片下载

使用场景：
1. Node.js 爬虫先爬取文章和元数据
2. Python 脚本批量下载所有图片
3. 结合两者优势：Node.js 稳定 + Python 快速
"""

import asyncio
import aiohttp
import aiofiles
import json
import os
import sys
from pathlib import Path
from datetime import datetime
from urllib.parse import urlparse

try:
    from tqdm import tqdm
    HAS_TQDM = True
except ImportError:
    HAS_TQDM = False

# ==================== 配置 ====================

# 并发控制
MAX_CONCURRENT = 15  # 最大并发下载数
SEMAPHORE = asyncio.Semaphore(MAX_CONCURRENT)

# 请求头
IMAGE_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
}

# 备用 Referer
ALTERNATE_REFERERERS = [
    'https://www.baidu.com/',
    'https://www.bing.com/',
    'https://www.google.com/',
    'https://weibo.com/',
    'https://www.sohu.com/'
]

def default_output_root() -> Path:
    return Path(__file__).resolve().parents[3] / 'output'


def sanitize_path_part(name: str) -> str:
    cleaned = (name or '').strip()
    for ch in ['\\', '/', ':', '*', '?', '"', '<', '>', '|']:
        cleaned = cleaned.replace(ch, '_')
    cleaned = '_'.join(cleaned.split())
    return cleaned or 'unknown'


def date_from_article(article: dict) -> str:
    val = str(article.get('publishedDate') or article.get('crawledAt') or '')
    if len(val) >= 10:
        cand = val[:10].replace('/', '-').replace('年', '-').replace('月', '-').replace('日', '')
        if len(cand) == 10 and cand[4] == '-' and cand[7] == '-':
            return cand
    return datetime.now().strftime('%Y-%m-%d')


# ==================== 异步下载函数 ====================

async def download_image(session, url, save_path, retry=3):
    """异步下载图片（带尺寸检查）"""
    for attempt in range(retry):
        try:
            # 构建请求头
            headers = IMAGE_HEADERS.copy()
            if attempt > 0:
                # 重试时更换 Referer
                headers['Referer'] = ALTERNATE_REFERERERS[(attempt - 1) % len(ALTERNATE_REFERERERS)]
            
            async with session.get(url, headers=headers, timeout=30) as resp:
                if resp.status == 200:
                    data = await resp.read()
                    
                    # 检查图片大小（太小可能是图标或像素点）
                    if len(data) < 1024:  # 小于 1KB
                        return False, '图片过小 (<1KB)'
                    
                    # 尝试获取图片尺寸
                    try:
                        from PIL import Image
                        import io
                        img = Image.open(io.BytesIO(data))
                        width, height = img.size
                        
                        # 检查尺寸（小于 50x50 认为是图标）
                        if width < 50 or height < 50:
                            return False, f'图片尺寸过小 ({width}x{height})'
                        
                    except ImportError:
                        # 没有安装 Pillow，跳过尺寸检查
                        pass
                    except Exception:
                        # 无法解析图片，但下载成功
                        pass
                    
                    # 确保目录存在
                    save_path.parent.mkdir(parents=True, exist_ok=True)
                    
                    async with aiofiles.open(save_path, 'wb') as f:
                        await f.write(data)
                    return True, f'{len(data)/1024:.1f}KB'
                
                elif resp.status == 403:
                    if attempt < retry - 1:
                        continue  # 重试更换 Referer
                    return False, 'HTTP 403 防盗链'
                
                elif resp.status == 404:
                    return False, 'HTTP 404 不存在'
                
                elif resp.status >= 500:
                    if attempt < retry - 1:
                        await asyncio.sleep(1)
                        continue
                    return False, f'HTTP {resp.status}'
                
                else:
                    return False, f'HTTP {resp.status}'
        
        except asyncio.TimeoutError:
            if attempt < retry - 1:
                await asyncio.sleep(1)
                continue
            return False, '超时'
        
        except Exception as e:
            if attempt < retry - 1:
                await asyncio.sleep(1)
                continue
            return False, str(e)[:30]
    
    return False, f'重试{retry}次失败'


async def download_article_images(session, article_id, images, image_dir, semaphore):
    """下载单篇文章的所有图片"""
    async with semaphore:
        img_dir = image_dir / article_id
        img_dir.mkdir(parents=True, exist_ok=True)
        
        results = {
            'total': len(images),
            'success': 0,
            'failed': 0,
            'details': []
        }
        
        # 创建下载任务
        tasks = []
        for i, img_url in enumerate(images, 1):
            # 生成文件名
            ext = '.jpg'
            try:
                parsed = urlparse(img_url)
                path_ext = os.path.splitext(parsed.path)[1]
                if path_ext and len(path_ext) <= 5:
                    ext = path_ext
            except:
                pass
            
            filename = f'image_{i:03d}{ext}'
            save_path = img_dir / filename
            
            task = download_image(session, img_url, save_path)
            tasks.append((task, img_url, save_path))
        
        # 并发下载
        for task, img_url, save_path in tasks:
            success, msg = await task
            
            if success:
                results['success'] += 1
                results['details'].append({
                    'url': img_url,
                    'success': True,
                    'size': msg,
                    'path': str(save_path)
                })
            else:
                results['failed'] += 1
                results['details'].append({
                    'url': img_url,
                    'success': False,
                    'reason': msg
                })
        
        return results


# ==================== 主流程 ====================

async def download_from_json(json_path, semaphore, output_root: Path):
    """从 JSON 文件读取并下载图片"""
    print(f"\n📥 读取 JSON: {json_path}")
    
    try:
        async with aiofiles.open(json_path, 'r', encoding='utf-8') as f:
            content = await f.read()
            data = json.loads(content)
    except Exception as e:
        print(f"  ❌ 读取失败：{e}")
        return None
    
    # 提取信息（兼容两种格式）
    topic = 'unknown'
    articles = []
    
    if isinstance(data, list):
        # 格式 1: 直接是文章数组
        articles = data
        # 从第一篇文章提取主题
        if len(articles) > 0:
            topic = articles[0].get('topic', 'unknown') if isinstance(articles[0], dict) else 'unknown'
    else:
        # 格式 2: 包含 topic 和 articles 的对象
        topic = data.get('topic', 'unknown')
        articles = data.get('articles', [])
    
    if not articles or len(articles) == 0:
        print(f"  ⚠️ 没有文章数据")
        return None
    
    print(f"  📊 主题：{topic}")
    print(f"  📄 文章数：{len(articles)}")
    
    # 统计图片
    total_images = 0
    for article in articles:
        if not article or not isinstance(article, dict):
            continue
        full_content = article.get('fullContent')
        if full_content and isinstance(full_content, dict):
            images = full_content.get('images', [])
            total_images += len(images)
    
    print(f"  🖼️ 总图片数：{total_images}")
    
    # 开始下载
    async with aiohttp.ClientSession() as session:
        tasks = []
        
        for article in articles:
            # 跳过空文章
            if not article or not isinstance(article, dict):
                continue
            
            article_id = article.get('id', '')
            # 不再使用地点分级，直接保存到主题目录
            full_content = article.get('fullContent')
            
            # 安全获取图片列表，过滤 GIF
            images = []
            if full_content and isinstance(full_content, dict):
                all_imgs = full_content.get('images', [])
                # 过滤掉 GIF 动图
                images = [img for img in all_imgs if not img.lower().endswith('.gif')]
                if len(all_imgs) != len(images):
                    print(f"         ⚠️ 已过滤 {len(all_imgs) - len(images)} 张 GIF 动图")
            
            if images and len(images) > 0:
                safe_topic = sanitize_path_part(article.get('topic') or topic)
                safe_title = sanitize_path_part(article.get('title') or article_id)[:64]
                image_dir = output_root / safe_topic / safe_title / 'images'
                task = download_article_images(
                    session, article_id, images, image_dir, semaphore
                )
                tasks.append(task)
        
        # 执行所有下载任务
        if HAS_TQDM:
            print(f"\n🚀 开始下载 {total_images} 张图片...\n")
            results = await asyncio.gather(*tasks, return_exceptions=True)
        else:
            print(f"\n🚀 开始下载 {total_images} 张图片...\n")
            results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # 统计结果
        total_success = 0
        total_failed = 0
        
        for result in results:
            if isinstance(result, dict):
                total_success += result.get('success', 0)
                total_failed += result.get('failed', 0)
        
        print(f"\n{'='*60}")
        print(f"📊 下载统计:")
        print(f"   总图片数：{total_images}")
        print(f"   成功：{total_success}")
        print(f"   失败：{total_failed}")
        if total_images > 0:
            print(f"   成功率：{(total_success / total_images * 100):.1f}%")
        print(f"{'='*60}")
        
        return {
            'topic': topic,
            'total_images': total_images,
            'success': total_success,
            'failed': total_failed,
            'success_rate': (total_success / total_images * 100) if total_images > 0 else 0
        }


async def download_from_dir(dir_path, semaphore, output_root: Path):
    """从目录中所有 JSON 文件下载图片"""
    print(f"\n📂 扫描目录：{dir_path}")
    
    json_files = list(dir_path.glob('**/*.json'))
    
    if not json_files:
        print(f"  ⚠️ 未找到 JSON 文件")
        return None
    
    print(f"  ✅ 找到 {len(json_files)} 个 JSON 文件")
    
    all_results = []
    
    for json_file in json_files:
        result = await download_from_json(json_file, semaphore, output_root)
        if result:
            all_results.append(result)
    
    # 汇总统计
    total_images = sum(r['total_images'] for r in all_results)
    total_success = sum(r['success'] for r in all_results)
    total_failed = sum(r['failed'] for r in all_results)
    
    print(f"\n{'='*60}")
    print(f"📊 总统计:")
    print(f"   JSON 文件数：{len(json_files)}")
    print(f"   总图片数：{total_images}")
    print(f"   成功：{total_success}")
    print(f"   失败：{total_failed}")
    if total_images > 0:
        print(f"   总成功率：{(total_success / total_images * 100):.1f}%")
    print(f"{'='*60}")
    
    return all_results


# ==================== 命令行入口 ====================

async def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='图片批量下载器 - 配合 Node.js 爬虫使用')
    parser.add_argument('--json', type=str, help='单个 JSON 文件路径')
    parser.add_argument('--dir', type=str, help='包含 JSON 文件的目录')
    parser.add_argument('--concurrent', type=int, default=15, help='最大并发数（默认 15）')
    parser.add_argument('--output-root', type=str, default='', help='统一输出根目录（默认: 技能根目录/output）')
    
    args = parser.parse_args()
    
    # 设置并发数
    global SEMAPHORE
    SEMAPHORE = asyncio.Semaphore(args.concurrent)
    
    output_root = Path(args.output_root) if args.output_root else default_output_root()

    print(f"{'='*60}")
    print(f"🖼️ 图片批量下载器 - Python 高性能版")
    print(f"📅 时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"⚡ 并发数：{args.concurrent}")
    print(f"📁 输出根目录：{output_root}")
    print(f"{'='*60}")
    
    if args.json:
        json_path = Path(args.json)
        if not json_path.exists():
            print(f"❌ 文件不存在：{json_path}")
            sys.exit(1)
        
        result = await download_from_json(json_path, SEMAPHORE, output_root)
        
    elif args.dir:
        dir_path = Path(args.dir)
        if not dir_path.exists():
            print(f"❌ 目录不存在：{dir_path}")
            sys.exit(1)
        
        result = await download_from_dir(dir_path, SEMAPHORE, output_root)
        
    else:
        # 默认：从最新的汇总 JSON 下载
        latest_json = output_root / '汇总.json'
        if latest_json.exists():
            print(f"ℹ️ 未指定文件，使用默认：{latest_json}")
            result = await download_from_json(latest_json, SEMAPHORE, output_root)
        else:
            print("❌ 请指定 --json 或 --dir 参数")
            parser.print_help()
            sys.exit(1)
    
    if result:
        print(f"\n✅ 任务完成！")
        print(f"📁 图片目录（按主题/时间/来源）：{output_root}")
    else:
        print(f"\n❌ 任务失败！")
        sys.exit(1)


if __name__ == '__main__':
    # Windows 编码兼容
    if sys.platform == 'win32':
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    
    asyncio.run(main())
