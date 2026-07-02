"""
Parser HTML untuk Data Pariwisata Indonesia
Menghasilkan output JSONL yang bersih untuk PEFT dan RAG LLM

Perbaikan dari versi sebelumnya:
1. Pembersihan konten yang lebih agresif (hapus formatting artifacts)
2. Struktur data yang lebih kaya untuk training LLM
3. Output JSONL (satu JSON per baris) - lebih efisien untuk streaming
4. Validasi data yang lebih ketat
5. Pemisahan konten menjadi sections untuk RAG
6. Penambahan metadata yang berguna untuk fine-tuning
"""

import os
import re
import json
import hashlib
from datetime import datetime
from bs4 import BeautifulSoup, NavigableString
from glob import glob
from typing import Optional, Dict, List, Any
from dataclasses import dataclass, asdict
import unicodedata

# --- KONFIGURASI ---
CLUSTERED_DIR = "../../data/clustered_pages"
OUTPUT_DIR = "../../data/output"
TARGET_CLUSTERS = ["cluster_0", "cluster_3"]

# Minimum karakter untuk konten valid
MIN_CONTENT_LENGTH = 200


@dataclass
class ArticleSection:
    """Representasi satu section dari artikel"""
    heading: str
    content: str
    level: int  # h1=1, h2=2, dst


@dataclass
class CleanArticle:
    """Struktur data artikel yang sudah dibersihkan"""
    id: str
    title: str
    slug: str
    published_at: Optional[str]
    author: str
    image_url: Optional[str]
    summary: str  # Ringkasan otomatis dari paragraf pertama
    content_raw: str  # Konten mentah yang sudah dibersihkan
    content_sections: List[Dict]  # Konten yang dipecah per section
    tags: List[str]  # Tag yang diekstrak dari konten
    word_count: int
    source_cluster: str
    source_file: str
    category: str  # Kategori yang diinfer dari konten
    location: Optional[str]  # Lokasi yang diekstrak jika ada


class HTMLParser:
    """Parser HTML yang dioptimalkan untuk data pariwisata"""
    
    # Pattern untuk membersihkan teks
    CLEANUP_PATTERNS = [
        (r'\s+', ' '),  # Multiple whitespace -> single space
        (r'\n\s*\n+', '\n\n'),  # Multiple newlines -> double newline
        (r'^\s+|\s+$', ''),  # Trim
        (r'\u00a0', ' '),  # Non-breaking space
        (r'[\u200b\u200c\u200d\ufeff]', ''),  # Zero-width chars
        (r'\t+', ' '),  # Tabs to space
    ]
    
    # Pattern untuk mendeteksi section headers
    SECTION_INDICATORS = [
        r'^\d+\.\s+',  # "1. Section"
        r'^[A-Z][a-z]+\s+[A-Z]',  # "Daya Tarik"
        r'^(?:Rekomendasi|Tips|Aktivitas|Kuliner|Fasilitas)',
    ]
    
    # Kategori pariwisata
    CATEGORY_KEYWORDS = {
        'gunung': ['gunung', 'pendakian', 'hiking', 'puncak', 'kawah'],
        'pantai': ['pantai', 'laut', 'snorkeling', 'diving', 'pulau'],
        'budaya': ['tradisi', 'budaya', 'adat', 'upacara', 'sejarah'],
        'kuliner': ['kuliner', 'makanan', 'restoran', 'cafe', 'warung'],
        'religi': ['masjid', 'candi', 'pura', 'gereja', 'vihara'],
        'taman': ['taman', 'kebun', 'hutan', 'safari'],
        'kota': ['kota', 'museum', 'mall', 'wisata belanja'],
    }
    
    # Lokasi Indonesia
    INDONESIAN_LOCATIONS = [
        'jawa barat', 'jawa tengah', 'jawa timur', 'bali', 'lombok',
        'sumatra', 'kalimantan', 'sulawesi', 'papua', 'ntt', 'ntb',
        'yogyakarta', 'jakarta', 'bandung', 'surabaya', 'malang',
        'garut', 'bogor', 'semarang', 'solo', 'medan', 'makassar',
        'manado', 'palembang', 'banten', 'labuan bajo', 'raja ampat',
        'flores', 'komodo', 'bromo', 'semeru', 'rinjani', 'kerinci'
    ]

    def __init__(self):
        self.processed_count = 0
        self.error_count = 0
    
    def clean_text(self, text: str) -> str:
        """Membersihkan teks dari artifacts dan formatting yang tidak diinginkan"""
        if not text:
            return ""
        
        # Normalize unicode
        text = unicodedata.normalize('NFKC', text)
        
        # Apply cleanup patterns
        for pattern, replacement in self.CLEANUP_PATTERNS:
            text = re.sub(pattern, replacement, text)
        
        # Hapus karakter kontrol
        text = ''.join(char for char in text if unicodedata.category(char)[0] != 'C' or char in '\n\t')
        
        return text.strip()
    
    def extract_title(self, soup: BeautifulSoup) -> str:
        """Ekstrak judul dengan multiple fallback"""
        # Coba h1 dulu
        h1 = soup.select_one('h1.entry-title, h1.post-title, h1')
        if h1:
            return self.clean_text(h1.get_text())
        
        # Coba meta og:title
        og_title = soup.select_one('meta[property="og:title"]')
        if og_title and og_title.get('content'):
            return self.clean_text(og_title['content'])
        
        # Fallback ke title tag
        if soup.title:
            title = self.clean_text(soup.title.get_text())
            # Hapus suffix website yang umum
            title = re.sub(r'\s*[\|–-]\s*(?:Wonderful Indonesia|Blog|Website).*$', '', title)
            return title
        
        return "Untitled"
    
    def generate_slug(self, title: str) -> str:
        """Generate URL-friendly slug dari judul"""
        slug = title.lower()
        slug = re.sub(r'[^\w\s-]', '', slug)
        slug = re.sub(r'[\s_]+', '-', slug)
        slug = re.sub(r'-+', '-', slug)
        return slug.strip('-')[:100]
    
    def extract_metadata(self, soup: BeautifulSoup) -> Dict[str, Any]:
        """Ekstrak semua metadata yang relevan"""
        metadata = {
            'published_at': None,
            'author': 'Wonderful Indonesia',
            'image_url': None,
        }
        
        # Published time
        for selector in ['meta[property="article:published_time"]', 
                        'meta[name="date"]',
                        'time[datetime]']:
            el = soup.select_one(selector)
            if el:
                metadata['published_at'] = el.get('content') or el.get('datetime')
                break
        
        # Author
        for selector in ['meta[name="author"]', 
                        '.author-name', 
                        '.entry-author']:
            el = soup.select_one(selector)
            if el:
                metadata['author'] = el.get('content') or self.clean_text(el.get_text())
                break
        
        # Image
        for selector in ['meta[property="og:image"]', 
                        '.featured-image img',
                        '.entry-content img']:
            el = soup.select_one(selector)
            if el:
                metadata['image_url'] = el.get('content') or el.get('src')
                break
        
        return metadata
    
    def extract_content_elements(self, soup: BeautifulSoup) -> List[Dict]:
        """Ekstrak konten dengan struktur (heading + paragraf)"""
        content_container = (
            soup.select_one('.entry-content') or 
            soup.select_one('.post_content') or
            soup.select_one('article') or
            soup.select_one('main')
        )
        
        if not content_container:
            return []
        
        # Hapus elemen yang tidak diinginkan
        for tag in content_container.select('script, style, nav, aside, .related-posts, .share-buttons, .comments'):
            tag.decompose()
        
        elements = []
        current_section = {'heading': '', 'content': [], 'level': 0}
        
        for child in content_container.descendants:
            if isinstance(child, NavigableString):
                continue
                
            if child.name in ['h1', 'h2', 'h3', 'h4']:
                # Simpan section sebelumnya jika ada konten
                if current_section['content']:
                    elements.append({
                        'heading': current_section['heading'],
                        'content': self.clean_text(' '.join(current_section['content'])),
                        'level': current_section['level']
                    })
                
                # Mulai section baru
                level = int(child.name[1])
                current_section = {
                    'heading': self.clean_text(child.get_text()),
                    'content': [],
                    'level': level
                }
            
            elif child.name == 'p':
                text = self.clean_text(child.get_text())
                if text and len(text) > 20:  # Filter paragraf terlalu pendek
                    current_section['content'].append(text)
            
            elif child.name == 'li':
                text = self.clean_text(child.get_text())
                if text:
                    current_section['content'].append(f"• {text}")
        
        # Jangan lupa section terakhir
        if current_section['content']:
            elements.append({
                'heading': current_section['heading'],
                'content': self.clean_text(' '.join(current_section['content'])),
                'level': current_section['level']
            })
        
        return elements
    
    def extract_raw_content(self, soup: BeautifulSoup) -> str:
        """Ekstrak konten mentah yang sudah dibersihkan"""
        content_container = (
            soup.select_one('.entry-content') or 
            soup.select_one('.post_content') or
            soup.select_one('article')
        )
        
        if not content_container:
            return ""
        
        # Hapus elemen tidak diinginkan
        for tag in content_container.select('script, style, nav, aside'):
            tag.decompose()
        
        # Ambil teks dengan separator yang proper
        text = content_container.get_text(separator='\n')
        
        # Bersihkan
        lines = []
        for line in text.split('\n'):
            cleaned = self.clean_text(line)
            if cleaned:
                lines.append(cleaned)
        
        return '\n\n'.join(lines)
    
    def generate_summary(self, content: str, max_length: int = 200) -> str:
        """Generate ringkasan dari paragraf pertama"""
        if not content:
            return ""
        
        # Ambil paragraf pertama
        paragraphs = content.split('\n\n')
        first_para = paragraphs[0] if paragraphs else content
        
        # Potong jika terlalu panjang
        if len(first_para) > max_length:
            # Potong di kata terakhir sebelum limit
            truncated = first_para[:max_length]
            last_space = truncated.rfind(' ')
            if last_space > 0:
                truncated = truncated[:last_space]
            return truncated + '...'
        
        return first_para
    
    def extract_tags(self, title: str, content: str) -> List[str]:
        """Ekstrak tag dari judul dan konten"""
        tags = set()
        combined = (title + ' ' + content).lower()
        
        # Ekstrak dari category keywords
        for category, keywords in self.CATEGORY_KEYWORDS.items():
            for keyword in keywords:
                if keyword in combined:
                    tags.add(category)
                    break
        
        # Ekstrak aktivitas
        activities = ['pendakian', 'snorkeling', 'diving', 'camping', 'trekking', 
                     'fotografi', 'kuliner', 'belanja', 'relaksasi']
        for activity in activities:
            if activity in combined:
                tags.add(activity)
        
        return list(tags)[:10]  # Max 10 tags
    
    def infer_category(self, title: str, content: str) -> str:
        """Inferensi kategori dari konten"""
        combined = (title + ' ' + content).lower()
        
        # Hitung kemunculan keywords per kategori
        scores = {}
        for category, keywords in self.CATEGORY_KEYWORDS.items():
            score = sum(1 for kw in keywords if kw in combined)
            if score > 0:
                scores[category] = score
        
        if scores:
            return max(scores, key=scores.get)
        return 'wisata_umum'
    
    def extract_location(self, title: str, content: str) -> Optional[str]:
        """Ekstrak lokasi dari konten"""
        combined = (title + ' ' + content).lower()
        
        for location in self.INDONESIAN_LOCATIONS:
            if location in combined:
                return location.title()
        
        # Coba pattern "di [Lokasi]"
        match = re.search(r'di\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)', title + ' ' + content)
        if match:
            return match.group(1)
        
        return None
    
    def generate_id(self, filename: str, title: str) -> str:
        """Generate unique ID untuk artikel"""
        unique_string = f"{filename}_{title}"
        return hashlib.md5(unique_string.encode()).hexdigest()[:12]
    
    def parse_file(self, filepath: str) -> Optional[CleanArticle]:
        """Parse satu file HTML menjadi CleanArticle"""
        try:
            with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()
            
            soup = BeautifulSoup(content, 'lxml')
            
            # Ekstrak komponen
            title = self.extract_title(soup)
            metadata = self.extract_metadata(soup)
            raw_content = self.extract_raw_content(soup)
            sections = self.extract_content_elements(soup)
            
            # Validasi konten minimum
            if len(raw_content) < MIN_CONTENT_LENGTH:
                return None
            
            filename = os.path.basename(filepath)
            
            article = CleanArticle(
                id=self.generate_id(filename, title),
                title=title,
                slug=self.generate_slug(title),
                published_at=metadata['published_at'],
                author=metadata['author'],
                image_url=metadata['image_url'],
                summary=self.generate_summary(raw_content),
                content_raw=raw_content,
                content_sections=sections,
                tags=self.extract_tags(title, raw_content),
                word_count=len(raw_content.split()),
                source_cluster=os.path.basename(os.path.dirname(filepath)),
                source_file=filename,
                category=self.infer_category(title, raw_content),
                location=self.extract_location(title, raw_content)
            )
            
            self.processed_count += 1
            return article
            
        except Exception as e:
            self.error_count += 1
            print(f"[-] Error parsing {filepath}: {e}")
            return None


def create_training_format(article: CleanArticle) -> Dict:
    """
    Konversi artikel ke format yang optimal untuk fine-tuning LLM
    Format ini mendukung berbagai use case: QA, summarization, generation
    """
    return {
        "id": article.id,
        "metadata": {
            "title": article.title,
            "category": article.category,
            "location": article.location,
            "tags": article.tags,
            "word_count": article.word_count,
            "published_at": article.published_at,
        },
        # Untuk instruction tuning / PEFT
        "instruction_data": {
            "title": article.title,
            "summary": article.summary,
            "full_content": article.content_raw,
        },
        # Untuk RAG - chunks yang lebih kecil
        "rag_chunks": [
            {
                "chunk_id": f"{article.id}_intro",
                "text": article.summary,
                "metadata": {"type": "summary", "title": article.title}
            }
        ] + [
            {
                "chunk_id": f"{article.id}_section_{i}",
                "text": f"{section['heading']}: {section['content']}" if section['heading'] else section['content'],
                "metadata": {"type": "section", "heading": section['heading'], "title": article.title}
            }
            for i, section in enumerate(article.content_sections)
        ]
    }


def create_qa_pairs(article: CleanArticle) -> List[Dict]:
    """
    Generate pasangan QA dari artikel untuk instruction tuning
    """
    qa_pairs = []
    
    # QA tentang overview
    qa_pairs.append({
        "id": f"{article.id}_qa_overview",
        "instruction": f"Jelaskan tentang {article.title}",
        "input": "",
        "output": article.summary
    })
    
    # QA tentang lokasi
    if article.location:
        qa_pairs.append({
            "id": f"{article.id}_qa_location",
            "instruction": f"Di mana lokasi {article.title}?",
            "input": "",
            "output": f"{article.title} berlokasi di {article.location}."
        })
    
    # QA per section
    for i, section in enumerate(article.content_sections):
        if section['heading'] and section['content']:
            qa_pairs.append({
                "id": f"{article.id}_qa_section_{i}",
                "instruction": f"Apa saja {section['heading'].lower()} di {article.title}?",
                "input": "",
                "output": section['content']
            })
    
    return qa_pairs


def run_parser():
    """Fungsi utama untuk menjalankan parser"""
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)
    
    parser = HTMLParser()
    all_articles = []
    all_qa_pairs = []
    all_rag_chunks = []
    
    print(f"[*] Memulai parsing untuk cluster: {TARGET_CLUSTERS}")
    print("="*50)
    
    for cluster_name in TARGET_CLUSTERS:
        cluster_path = os.path.join(CLUSTERED_DIR, cluster_name)
        
        if not os.path.exists(cluster_path):
            print(f"[!] Cluster tidak ditemukan: {cluster_path}")
            continue
        
        files = glob(os.path.join(cluster_path, "*.html"))
        print(f"[*] Processing {cluster_name}: {len(files)} files")
        
        for filepath in files:
            article = parser.parse_file(filepath)
            if article:
                # Konversi ke format training
                training_data = create_training_format(article)
                all_articles.append(training_data)
                
                # Generate QA pairs
                qa_pairs = create_qa_pairs(article)
                all_qa_pairs.extend(qa_pairs)
                
                # Collect RAG chunks
                all_rag_chunks.extend(training_data['rag_chunks'])
    
    # === OUTPUT FILES ===
    
    # 1. JSONL untuk artikel lengkap (untuk general fine-tuning)
    articles_path = os.path.join(OUTPUT_DIR, "articles_clean.jsonl")
    with open(articles_path, 'w', encoding='utf-8') as f:
        for article in all_articles:
            f.write(json.dumps(article, ensure_ascii=False) + '\n')
    
    # 2. JSONL untuk QA pairs (untuk instruction tuning / PEFT)
    qa_path = os.path.join(OUTPUT_DIR, "qa_pairs.jsonl")
    with open(qa_path, 'w', encoding='utf-8') as f:
        for qa in all_qa_pairs:
            f.write(json.dumps(qa, ensure_ascii=False) + '\n')
    
    # 3. JSONL untuk RAG chunks (untuk vector database)
    rag_path = os.path.join(OUTPUT_DIR, "rag_chunks.jsonl")
    with open(rag_path, 'w', encoding='utf-8') as f:
        for chunk in all_rag_chunks:
            f.write(json.dumps(chunk, ensure_ascii=False) + '\n')
    
    # 4. Statistik
    stats = {
        "total_articles": len(all_articles),
        "total_qa_pairs": len(all_qa_pairs),
        "total_rag_chunks": len(all_rag_chunks),
        "errors": parser.error_count,
        "processed_at": datetime.now().isoformat(),
        "categories": {},
        "locations": {}
    }
    
    for article in all_articles:
        cat = article['metadata']['category']
        stats['categories'][cat] = stats['categories'].get(cat, 0) + 1
        
        loc = article['metadata']['location']
        if loc:
            stats['locations'][loc] = stats['locations'].get(loc, 0) + 1
    
    stats_path = os.path.join(OUTPUT_DIR, "parsing_stats.json")
    with open(stats_path, 'w', encoding='utf-8') as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)
    
    # === SUMMARY ===
    print("\n" + "="*50)
    print("[+] PARSING SELESAI!")
    print("="*50)
    print(f"    Total Artikel Valid    : {len(all_articles)}")
    print(f"    Total QA Pairs         : {len(all_qa_pairs)}")
    print(f"    Total RAG Chunks       : {len(all_rag_chunks)}")
    print(f"    Errors                 : {parser.error_count}")
    print("\n[+] Output Files:")
    print(f"    - {articles_path}")
    print(f"    - {qa_path}")
    print(f"    - {rag_path}")
    print(f"    - {stats_path}")
    print("\n[+] Distribusi Kategori:")
    for cat, count in sorted(stats['categories'].items(), key=lambda x: -x[1]):
        print(f"    - {cat}: {count}")


if __name__ == "__main__":
    run_parser()