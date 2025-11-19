import scrapy
import os
import hashlib
from urllib.parse import urlparse

class WonderfulSpider(scrapy.Spider):
    name = "wonderful"
    allowed_domains = ["wonderfulindonesia.co.id"]
    start_urls = ["https://wonderfulindonesia.co.id/"]

    # Konfigurasi output path
    RAW_HTML_DIR = "../../data/raw_html"

    def __init__(self, *args, **kwargs):
        super(WonderfulSpider, self).__init__(*args, **kwargs)
        if not os.path.exists(self.RAW_HTML_DIR):
            os.makedirs(self.RAW_HTML_DIR)

    def parse(self, response):
        # 1. Identifikasi dan Simpan Raw HTML
        # Menggunakan hash URL sebagai nama file agar unik dan seragam
        url_hash = hashlib.md5(response.url.encode('utf-8')).hexdigest()
        filename = f"{url_hash}.html"
        filepath = os.path.join(self.RAW_HTML_DIR, filename)

        with open(filepath, 'wb') as f:
            f.write(response.body)

        # 2. Output Metadata untuk JSON/CSV
        yield {
            'url': response.url,
            'title': response.css('title::text').get(),
            'file_path': filepath,
            'content_type': response.headers.get('Content-Type', b'').decode('utf-8'),
            'status': response.status
        }

        # 3. Recursive Crawl (Jelajahi semua link internal)
        # Kita abaikan file non-html (pdf, jpg, zip) untuk efisiensi DOM analysis
        links = response.css('a::attr(href)').getall()
        for link in links:
            # Skip link yang bukan HTTP/HTTPS atau menuju file media
            if link.lower().endswith(('.png', '.jpg', '.jpeg', '.pdf', '.zip')):
                continue
            
            yield response.follow(link, callback=self.parse)