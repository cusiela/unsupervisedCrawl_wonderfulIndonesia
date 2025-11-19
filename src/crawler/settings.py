BOT_NAME = 'wonderful_crawler'

SPIDER_MODULES = ['crawler.spiders']
NEWSPIDER_MODULE = 'crawler.spiders'

# Identitas User-Agent (Penting agar tidak diblokir firewall)
USER_AGENT = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.114 Safari/537.36'

# Hormati robots.txt
ROBOTSTXT_OBEY = True

# Pengaturan Kecepatan (Concurrent)
CONCURRENT_REQUESTS = 16
DOWNLOAD_DELAY = 5 # Delay 0.5 detik agar server tidak down

# Output Encoding
FEED_EXPORT_ENCODING = 'utf-8'