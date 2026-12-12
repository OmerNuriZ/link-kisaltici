# Link Kısaltıcı

Uzun bağlantıları kısa kodlara dönüştüren, tıklamaları sayan ve QR kod üreten küçük bir web uygulaması. FastAPI ve SQLite ile çalışır; arayüzü sade HTML/CSS/JavaScript'tir.

## Ne yapar?

Verilen bir URL için rastgele 6 karakterlik bir kod ya da seçilen özel bir kısa ad üretir. Kısa adrese gelen istekleri asıl adrese yönlendirir, tıklamaları kaydeder ve isteğe bağlı geçerlilik süresi uygular.

## Özellikler

- Rastgele 6 karakterlik kod veya 3–32 karakterlik özel kısa ad (harf, rakam, `_`, `-`)
- İsteğe bağlı geçerlilik süresi (1–3650 gün); süresi dolan linkler `410` döner
- Toplam ve günlük tıklama istatistikleri
- PNG biçiminde QR kod
- Web arayüzü: link oluşturma, kopyalama, listeleme, istatistik ve QR görüntüleme
- En fazla 2048 karakterlik `http`/`https` URL kabulü
- Şifreli link (scrypt ile hash'lenir) ve tıklama sınırı
- Tarayıcı, cihaz ve kaynak istatistiği (IP adresi saklanmaz)
- Link silme ve arama, özet kutuları, koyu/açık tema
- Üç sayfa: ana sayfa, linklerim (arama ve süzme), istatistik; okunur 404/410 sayfaları

## Teknoloji

- Python, FastAPI, Uvicorn
- SQLite (`links.db`, ilk çalıştırmada otomatik oluşturulur)
- `qrcode[pil]`
- Sade HTML, CSS ve JavaScript
- Testler: pytest, httpx

## Kurulum ve çalıştırma

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app:app --reload
```

### Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --reload
```

Ardından tarayıcıda **http://localhost:8000** adresini açın.

Veritabanı yolu `LINKS_DB` ortam değişkeniyle değiştirilebilir; varsayılan olarak proje dizinindeki `links.db` kullanılır.

## Test

```bash
pytest
```

## API

| Yöntem | Yol | Açıklama |
| --- | --- | --- |
| `POST` | `/api/links` | Link oluşturur. Gövde: `url`, isteğe bağlı `alias`, `expires_days` → `201` |
| `GET` | `/api/links` | Tüm linkleri tıklama sayılarıyla listeler |
| `GET` | `/api/links/{code}/stats` | Toplam ve günlük tıklama istatistikleri |
| `GET` | `/api/links/{code}/qr` | Link için PNG QR kod döndürür |
| `GET` | `/{code}` | Asıl adrese `302` yönlendirir ve tıklamayı kaydeder |
| `GET` | `/` | Web arayüzünü sunar |
| `POST` | `/{code}` | Şifreli linkte şifreyi doğrular |
| `DELETE` | `/api/links/{code}` | Linki ve tıklamalarını siler → `204` |
| `GET` | `/api/summary` | Toplam link, tıklama, bugünkü tıklama, en popüler link |
| `GET` | `/api/stats` | Tüm linklerin tıklama dökümü |
| `GET` | `/linkler`, `/istatistik` | Diğer sayfalar |

Kullanımda olan bir `alias` için `409`, bulunmayan bir kod için `404`, süresi dolmuş bir link için `410` döner.

## Bilinen sınırlar

- Giriş sistemi yoktur; arayüz ve API kimlik doğrulaması yapmaz.
- Link şifresi yalnız yönlendirmeyi korur: arayüze erişen herkes hedef adresi görür. Şifre deneme sınırı yoktur.
- Yalnızca yerel kullanım için tasarlanmıştır; internete açık bir sunucuda kullanılmak üzere değildir.
- QR kod, isteğin geldiği adresi (ör. `http://localhost:8000/...`) kodlar; bu nedenle telefon kamerasıyla okutulduğunda açılmaz.

---

# Link Shortener

A small web application that turns long URLs into short codes, counts clicks and generates QR codes. It runs on FastAPI and SQLite, with a plain HTML/CSS/JavaScript frontend.

## What it does

For a given URL it generates a random 6-character code or uses a custom alias. Requests to the short address are redirected to the original URL, clicks are recorded, and an optional expiry period is enforced.

## Features

- Random 6-character code or custom alias of 3–32 characters (letters, digits, `_`, `-`)
- Optional expiry (1–3650 days); expired links return `410`
- Total and daily click statistics
- QR code as PNG
- Web interface: create links, copy them, list them, view statistics and QR codes
- Accepts `http`/`https` URLs up to 2048 characters
- Password-protected links (hashed with scrypt) and click limits
- Browser, device and referrer statistics (no IP addresses stored)
- Delete and search links, summary cards, dark/light theme
- Three pages: home, my links (search and filter), statistics; readable 404/410 pages

## Tech stack

- Python, FastAPI, Uvicorn
- SQLite (`links.db`, created automatically on first run)
- `qrcode[pil]`
- Plain HTML, CSS and JavaScript
- Tests: pytest, httpx

## Setup and run

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app:app --reload
```

### Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --reload
```

Then open **http://localhost:8000** in your browser.

The database path can be changed with the `LINKS_DB` environment variable; by default `links.db` in the project directory is used.

## Tests

```bash
pytest
```

## API

| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/api/links` | Creates a link. Body: `url`, optional `alias`, `expires_days` → `201` |
| `GET` | `/api/links` | Lists all links with click counts |
| `GET` | `/api/links/{code}/stats` | Total and daily click statistics |
| `GET` | `/api/links/{code}/qr` | Returns a PNG QR code for the link |
| `GET` | `/{code}` | Redirects to the original URL with `302` and records the click |
| `GET` | `/` | Serves the web interface |
| `POST` | `/{code}` | Checks the password of a protected link |
| `DELETE` | `/api/links/{code}` | Deletes the link and its clicks → `204` |
| `GET` | `/api/summary` | Total links, clicks, today's clicks, most popular link |
| `GET` | `/api/stats` | Click breakdown across all links |
| `GET` | `/linkler`, `/istatistik` | Other pages |

An alias already in use returns `409`, an unknown code returns `404`, and an expired link returns `410`.

## Known limitations

- There is no login system; neither the interface nor the API performs authentication.
- A link password protects only the redirect: anyone with access to the interface can see the target URL. There is no limit on password attempts.
- It is intended for local use only and is not meant to be deployed on a public server.
- The QR code encodes the address the request came from (e.g. `http://localhost:8000/...`), so it will not open when scanned with a phone camera.
