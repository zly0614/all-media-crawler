#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
环境测试脚本 - 验证 Python 爬虫环境配置
"""

import sys

def test_environment():
    """测试环境配置"""
    print("=" * 60)
    print("🧪 Python 爬虫环境测试")
    print("=" * 60)
    
    # Python 版本
    print(f"\n📌 Python 版本：{sys.version}")
    print(f"   编码：{sys.getdefaultencoding()}")
    
    # 测试依赖
    dependencies = {
        'aiohttp': '异步 HTTP',
        'aiofiles': '异步文件 IO',
        'bs4': 'HTML 解析',
        'tqdm': '进度条'
    }
    
    print("\n📦 依赖检查:")
    all_ok = True
    
    for module, desc in dependencies.items():
        try:
            __import__(module)
            print(f"   ✅ {module:15} - {desc}")
        except ImportError as e:
            print(f"   ❌ {module:15} - {desc} (缺少)")
            all_ok = False
    
    # 测试异步功能
    print("\n⚡ 异步功能测试:")
    try:
        import asyncio
        import aiohttp
        
        async def test_async():
            async with aiohttp.ClientSession() as session:
                async with session.get('https://www.baidu.com', timeout=5) as resp:
                    return resp.status
        
        status = asyncio.run(test_async())
        print(f"   ✅ 异步 HTTP 正常 (状态码：{status})")
    except Exception as e:
        print(f"   ❌ 异步 HTTP 失败：{e}")
        all_ok = False
    
    # 测试文件 IO
    print("\n💾 异步文件 IO 测试:")
    try:
        import aiofiles
        import tempfile
        import os
        
        async def test_aiofiles():
            with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.txt') as f:
                temp_path = f.name
                f.write('测试')
            
            async with aiofiles.open(temp_path, 'r', encoding='utf-8') as f:
                content = await f.read()
            
            os.unlink(temp_path)
            return content == '测试'
        
        result = asyncio.run(test_aiofiles())
        print(f"   ✅ 异步文件 IO 正常 (读写测试：{'通过' if result else '失败'})")
    except Exception as e:
        print(f"   ❌ 异步文件 IO 失败：{e}")
        all_ok = False
    
    # 测试 HTML 解析
    print("\n🔍 HTML 解析测试:")
    try:
        from bs4 import BeautifulSoup
        
        html = '<html><body><h1>测试</h1></body></html>'
        soup = BeautifulSoup(html, 'html.parser')
        title = soup.find('h1').text
        
        print(f"   ✅ BeautifulSoup 正常 (解析结果：{title})")
    except Exception as e:
        print(f"   ❌ HTML 解析失败：{e}")
        all_ok = False
    
    # 总结
    print("\n" + "=" * 60)
    if all_ok:
        print("✅ 所有测试通过！环境配置正确。")
        print("\n🚀 现在可以运行爬虫：")
        print("   python scripts/crawler-python.py --topic 玉米 --days 7 --limit 10")
    else:
        print("❌ 部分测试失败，请检查环境配置。")
        print("\n📦 安装缺失依赖：")
        print("   pip install aiohttp aiofiles beautifulsoup4 tqdm")
    print("=" * 60)
    
    return all_ok

if __name__ == '__main__':
    success = test_environment()
    sys.exit(0 if success else 1)
