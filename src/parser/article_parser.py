import os
import json
import pandas as pd
from bs4 import BeautifulSoup
from glob import glob

# --- KONFIGURASI PATH ---
# Kita mengambil data dari hasil clustering agar bersih
CLUSTERED_DIR = "../../data/clustered_pages"
OUTPUT_DIR = "../../data/output"
TARGET_CLUSTERS = ["cluster_0", "cluster_3"] # Cluster yang berisi artikel

def parse_html_file(filepath):
    """
    Fungsi untuk mengekstrak data dari satu file HTML
    """
    try:
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()

        soup = BeautifulSoup(content, 'lxml')

        # 1. Ekstraksi Judul
        # Coba ambil h1, jika tidak ada coba title tag
        title = soup.select_one('h1')
        if title:
            title_text = title.get_text(strip=True)
        else:
            title_text = soup.title.get_text(strip=True) if soup.title else "No Title"

        # 2. Ekstraksi Meta Data (Tanggal & Gambar) dari Meta Tags
        # Ini lebih akurat daripada scraping teks di body
        published_time = soup.select_one('meta[property="article:published_time"]')
        published_time = published_time['content'] if published_time else None

        image_url = soup.select_one('meta[property="og:image"]')
        image_url = image_url['content'] if image_url else None
        
        author = soup.select_one('meta[name="author"]')
        author = author['content'] if author else "Wonderful Indonesia"

        # 3. Ekstraksi Konten Utama
        # Berdasarkan theme wanderic/wordpress umumnya ada di .entry-content
        article_body = soup.select_one('.entry-content') or soup.select_one('.post_content')
        
        if article_body:
            # Bersihkan script dan style di dalam artikel
            for script in article_body(["script", "style"]):
                script.extract()
            # Ambil teks bersih
            body_text = article_body.get_text(separator='\n', strip=True)
        else:
            body_text = ""

        return {
            "filename": os.path.basename(filepath),
            "title": title_text,
            "published_at": published_time,
            "author": author,
            "image_url": image_url,
            "content": body_text,
            "source_cluster": os.path.basename(os.path.dirname(filepath))
        }

    except Exception as e:
        print(f"[-] Error parsing {filepath}: {e}")
        return None

def run_parser():
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)

    all_data = []
    total_files = 0

    print(f"[*] Memulai parsing untuk cluster: {TARGET_CLUSTERS}")

    for cluster_name in TARGET_CLUSTERS:
        cluster_path = os.path.join(CLUSTERED_DIR, cluster_name)
        
        # Ambil semua file .html di folder cluster tersebut
        files = glob(os.path.join(cluster_path, "*.html"))
        total_files += len(files)

        for filepath in files:
            data = parse_html_file(filepath)
            if data:
                # Hanya simpan jika konten tidak kosong (validasi sederhana)
                if data['content']: 
                    all_data.append(data)

    # Simpan ke CSV (untuk analisis Excel/Spreadsheet)
    df = pd.DataFrame(all_data)
    csv_path = os.path.join(OUTPUT_DIR, "final_articles.csv")
    df.to_csv(csv_path, index=False)

    # Simpan ke JSON (untuk database/aplikasi)
    json_path = os.path.join(OUTPUT_DIR, "final_articles.json")
    df.to_json(json_path, orient='records', indent=4)

    print("="*30)
    print(f"[+] Selesai!")
    print(f"    Total File Processed : {total_files}")
    print(f"    Total Artikel Valid  : {len(all_data)}")
    print(f"    Output CSV           : {csv_path}")
    print(f"    Output JSON          : {json_path}")
    print("="*30)

if __name__ == "__main__":
    run_parser()