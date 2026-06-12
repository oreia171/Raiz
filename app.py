from __future__ import annotations

import base64
import copy
import hashlib
import html
import json
import mimetypes
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlparse

try:
    import psycopg
except ImportError:  # pragma: no cover
    psycopg = None

ROOT_DIR = Path(__file__).resolve().parent
ASSETS_DIR = ROOT_DIR / "assets"
BOOTSTRAP_FILE = ROOT_DIR / "bootstrap" / "site-content.json"
DATA_DIR = ROOT_DIR / "data"
STATE_FILE = DATA_DIR / "site-content.json"
UPLOADS_DIR = DATA_DIR / "uploads"
INDEX_TEMPLATE = ROOT_DIR / "index.html"
PANEL_TEMPLATE = ROOT_DIR / "painel.html"
SESSION_COOKIE = "raiz_session"
SESSION_TTL = int(os.getenv("SESSION_TTL_SECONDS", "43200"))
HSTS_MAX_AGE = os.getenv("HSTS_MAX_AGE", "86400")
MAX_JSON_BODY = 8 * 1024 * 1024
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
STATE_KEY = "site"

STORE_LOCK = threading.Lock()
SESSIONS: dict[str, dict[str, float | str]] = {}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


DEFAULT_STATE = load_json(BOOTSTRAP_FILE)


def clone_default_state() -> dict:
    return copy.deepcopy(DEFAULT_STATE)


class FileStorage:
    def ensure(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        if not STATE_FILE.exists():
            state = clone_default_state()
            state["updatedAt"] = now_iso()
            self.save(state)

    def load(self) -> dict:
        self.ensure()
        try:
            state = load_json(STATE_FILE)
        except (json.JSONDecodeError, OSError):
            state = clone_default_state()
            state["updatedAt"] = now_iso()
            self.save(state)
        return normalize_state(state)

    def save(self, state: dict) -> None:
        payload = normalize_state(state)
        payload["updatedAt"] = now_iso()
        STATE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


class PostgresStorage:
    def __init__(self, database_url: str):
        if psycopg is None:
            raise RuntimeError("psycopg nao esta instalado, mas DATABASE_URL foi definido.")
        self.database_url = database_url

    def connect(self):
        return psycopg.connect(self.database_url)

    def ensure(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS app_state (
                      key TEXT PRIMARY KEY,
                      payload JSONB NOT NULL,
                      updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )
                cursor.execute("SELECT payload::text FROM app_state WHERE key = %s", (STATE_KEY,))
                row = cursor.fetchone()
                if not row:
                    payload = normalize_state(clone_default_state())
                    payload["updatedAt"] = now_iso()
                    cursor.execute(
                        """
                        INSERT INTO app_state (key, payload, updated_at)
                        VALUES (%s, %s::jsonb, NOW())
                        """,
                        (STATE_KEY, json.dumps(payload, ensure_ascii=False))
                    )
            connection.commit()

    def load(self) -> dict:
        self.ensure()
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT payload::text FROM app_state WHERE key = %s", (STATE_KEY,))
                row = cursor.fetchone()
        if not row:
            state = clone_default_state()
        else:
            state = json.loads(row[0])
        return normalize_state(state)

    def save(self, state: dict) -> None:
        payload = normalize_state(state)
        payload["updatedAt"] = now_iso()
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO app_state (key, payload, updated_at)
                    VALUES (%s, %s::jsonb, NOW())
                    ON CONFLICT (key)
                    DO UPDATE SET payload = EXCLUDED.payload, updated_at = NOW()
                    """,
                    (STATE_KEY, json.dumps(payload, ensure_ascii=False))
                )
            connection.commit()


def normalize_state(state: dict) -> dict:
    normalized = copy.deepcopy(state or {})
    normalized.setdefault("settings", copy.deepcopy(DEFAULT_STATE["settings"]))
    normalized.setdefault("catalog", copy.deepcopy(DEFAULT_STATE["catalog"]))
    normalized.setdefault("finance", [])
    normalized.setdefault("faq", copy.deepcopy(DEFAULT_STATE["faq"]))
    normalized.setdefault("updatedAt", now_iso())
    return normalized


STORAGE = PostgresStorage(DATABASE_URL) if DATABASE_URL else FileStorage()


def ensure_runtime_state() -> None:
    STORAGE.ensure()


def load_state() -> dict:
    return STORAGE.load()


def save_state(state: dict) -> None:
    STORAGE.save(state)


def deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def compact_spaces(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def keep_length(value: str, size: int) -> str:
    return compact_spaces(value)[:size]


def sanitize_bool(value, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "on", "yes", "sim"}
    return default


def sanitize_details(details) -> list[dict]:
    normalized = []
    for detail in details or []:
        label = keep_length(detail.get("label", ""), 80)
        value = keep_length(detail.get("value", ""), 180)
        if label or value:
            normalized.append({"label": label, "value": value})
        if len(normalized) == 4:
            break
    return normalized


def clamp_int(value, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(minimum, min(maximum, number))


def infer_group(raw_item: dict) -> str:
    existing = keep_length(raw_item.get("group", ""), 50)
    if existing:
        return existing
    text = compact_spaces(f"{raw_item.get('title', '')} {raw_item.get('tag', '')}").lower()
    mapping = [
        ("janela", "Janela"),
        ("aparador", "Aparador"),
        ("rack", "Rack"),
        ("gaveteiro", "Armario"),
        ("armario", "Armario"),
        ("tabua", "Tabua"),
        ("bancada", "Bancada"),
        ("mesa", "Mesa")
    ]
    for needle, label in mapping:
        if needle in text:
            return label
    return "Catalogo"


def save_data_url_image(image_value: str, item_id: str) -> str:
    match = re.match(r"^data:(image\/[a-zA-Z0-9.+-]+);base64,([A-Za-z0-9+/=\n\r]+)$", image_value)
    if not match:
        return ""
    mime_type, encoded = match.groups()
    extension = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
        "image/svg+xml": ".svg"
    }.get(mime_type)
    if not extension:
        return ""
    binary = base64.b64decode(encoded)
    digest = hashlib.sha1(binary).hexdigest()[:14]
    filename = f"{item_id}-{digest}{extension}"
    target = UPLOADS_DIR / filename
    target.write_bytes(binary)
    return f"/uploads/{filename}"


def sanitize_catalog(catalog) -> list[dict]:
    normalized = []
    for raw_item in catalog or []:
        title = keep_length(raw_item.get("title", ""), 120)
        tag = keep_length(raw_item.get("tag", ""), 80)
        if not title or not tag:
            continue
        item_id = keep_length(raw_item.get("id", ""), 80) or secrets.token_hex(6)
        image_value = str(raw_item.get("image", "") or "").strip()
        if image_value.startswith("data:image/"):
            image_value = save_data_url_image(image_value, item_id)
        elif image_value and not image_value.startswith("/uploads/"):
            image_value = ""
        normalized.append({
            "id": item_id,
            "title": title,
            "tag": tag,
            "group": infer_group(raw_item),
            "stock": keep_length(raw_item.get("stock", ""), 80),
            "photoClass": keep_length(raw_item.get("photoClass", ""), 60) or "photo-center-table",
            "image": image_value,
            "description": keep_length(raw_item.get("description", ""), 480),
            "visible": sanitize_bool(raw_item.get("visible"), True),
            "featured": sanitize_bool(raw_item.get("featured"), False),
            "details": sanitize_details(raw_item.get("details"))
        })
    return normalized


def sanitize_settings(settings: dict) -> dict:
    defaults = DEFAULT_STATE["settings"]
    merged = deep_merge(defaults, settings or {})
    section_defaults = defaults.get("homeSectionsOrder", ["intro", "madeiras", "destaques", "sob-medida", "catalogo", "processo", "faq", "contato"])
    raw_order = merged.get("homeSectionsOrder", section_defaults)
    valid_sections = ["intro", "madeiras", "destaques", "sob-medida", "catalogo", "processo", "faq", "contato"]
    if not isinstance(raw_order, list):
        raw_order = section_defaults
    order = [section for section in raw_order if section in valid_sections]
    for section in valid_sections:
        if section not in order:
            order.append(section)
    return {
        "siteName": keep_length(merged.get("siteName", defaults["siteName"]), 80),
        "seoTitle": keep_length(merged.get("seoTitle", defaults["seoTitle"]), 120),
        "seoDescription": keep_length(merged.get("seoDescription", defaults["seoDescription"]), 220),
        "heroTitle": keep_length(merged.get("heroTitle", defaults["heroTitle"]), 120),
        "heroCopy": keep_length(merged.get("heroCopy", defaults["heroCopy"]), 280),
        "contactTitle": keep_length(merged.get("contactTitle", defaults["contactTitle"]), 120),
        "contactSlogan": keep_length(merged.get("contactSlogan", defaults["contactSlogan"]), 180),
        "address": keep_length(merged.get("address", defaults["address"]), 220),
        "whatsapp": re.sub(r"\D", "", str(merged.get("whatsapp", defaults["whatsapp"]) or defaults["whatsapp"]))[:20],
        "instagram": keep_length(merged.get("instagram", defaults["instagram"]), 220),
        "businessHours": keep_length(merged.get("businessHours", defaults["businessHours"]), 220),
        "city": keep_length(merged.get("city", defaults["city"]), 80),
        "state": keep_length(merged.get("state", defaults["state"]), 30),
        "catalogHomeMode": keep_length(merged.get("catalogHomeMode", defaults.get("catalogHomeMode", "teaser")), 20) or "teaser",
        "catalogHomeCount": clamp_int(merged.get("catalogHomeCount", defaults.get("catalogHomeCount", 6)), 6, 1, 24),
        "catalogPerPage": clamp_int(merged.get("catalogPerPage", defaults.get("catalogPerPage", 8)), 8, 3, 24),
        "catalogColumnsDesktop": clamp_int(merged.get("catalogColumnsDesktop", defaults.get("catalogColumnsDesktop", 2)), 2, 1, 3),
        "catalogCardScale": clamp_int(merged.get("catalogCardScale", defaults.get("catalogCardScale", 100)), 100, 80, 130),
        "catalogPageMode": keep_length(merged.get("catalogPageMode", defaults.get("catalogPageMode", "grouped")), 20) or "grouped",
        "homeSectionsOrder": order
    }


def sanitize_number(value) -> float:
    try:
        return round(float(value or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def sanitize_sales(sales) -> list[dict]:
    normalized = []
    for raw_sale in sales or []:
        sale_id = keep_length(raw_sale.get("id", ""), 80) or secrets.token_hex(6)
        customer = keep_length(raw_sale.get("customer", ""), 120)
        product = keep_length(raw_sale.get("product", ""), 120)
        if not customer and not product:
            continue
        normalized.append({
            "id": sale_id,
            "product": product,
            "amount": sanitize_number(raw_sale.get("amount")),
            "discount": sanitize_number(raw_sale.get("discount")),
            "paymentMethod": keep_length(raw_sale.get("paymentMethod", ""), 50),
            "paymentStatus": keep_length(raw_sale.get("paymentStatus", ""), 50),
            "date": keep_length(raw_sale.get("date", ""), 20),
            "customer": customer,
            "document": keep_length(raw_sale.get("document", ""), 40),
            "phone": keep_length(raw_sale.get("phone", ""), 40),
            "customerAddress": keep_length(raw_sale.get("customerAddress", ""), 220),
            "invoiceStatus": keep_length(raw_sale.get("invoiceStatus", ""), 50),
            "invoiceNumber": keep_length(raw_sale.get("invoiceNumber", ""), 50),
            "notes": keep_length(raw_sale.get("notes", ""), 400)
        })
    return normalized


def json_script(value: dict | list) -> str:
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")


def parse_cookies(header_value: str | None) -> SimpleCookie:
    cookies = SimpleCookie()
    if header_value:
        cookies.load(header_value)
    return cookies


def cleanup_sessions() -> None:
    now = time.time()
    expired = [token for token, data in SESSIONS.items() if data["expires"] < now]
    for token in expired:
        SESSIONS.pop(token, None)


def build_base_url(handler: "RaizHandler") -> str:
    configured = os.getenv("SITE_URL", "").strip().rstrip("/")
    if configured:
        return configured
    scheme = handler.headers.get("X-Forwarded-Proto") or ("https" if handler.server.server_port == 443 else "http")
    host = handler.headers.get("X-Forwarded-Host") or handler.headers.get("Host") or f"localhost:{handler.server.server_port}"
    return f"{scheme}://{host}".rstrip("/")


def business_phone_display(number: str) -> str:
    digits = re.sub(r"\D", "", number or "")
    if len(digits) == 13 and digits.startswith("55"):
        return f"+55 ({digits[2:4]}) {digits[4:9]}-{digits[9:]}"
    if len(digits) == 11:
        return f"({digits[:2]}) {digits[2:7]}-{digits[7:]}"
    return digits


def escape_attr(value: str) -> str:
    return html.escape(str(value or ""), quote=True)


def visible_catalog(catalog: list[dict]) -> list[dict]:
    return [item for item in catalog if item.get("visible", True)]


def filter_catalog_by_group(catalog: list[dict], group: str) -> list[dict]:
    if not group or group == "Todos":
        return catalog
    return [item for item in catalog if item.get("group", "Catalogo") == group]


def catalog_groups(catalog: list[dict]) -> list[str]:
    found = []
    for item in catalog:
        group = item.get("group", "Catalogo")
        if group not in found:
            found.append(group)
    return found


def build_catalog_card(item: dict, whatsapp_number: str) -> str:
    details_html = "".join(
        f"<div><dt>{html.escape(detail['label'])}</dt><dd>{html.escape(detail['value'])}</dd></div>"
        for detail in item.get("details", [])
        if detail.get("label") or detail.get("value")
    )
    stock_html = f'<span class="catalog-stock">{html.escape(item.get("stock", ""))}</span>' if item.get("stock") else ""
    featured_html = '<span class="catalog-featured">Destaque</span>' if item.get("featured") else ""
    group_html = f'<span class="catalog-group">{html.escape(item.get("group", "Catalogo"))}</span>'
    message = quote(f"Ola, quero orcamento de {item['title']}")
    media_html = (
        f'<img class="catalog-photo-image" src="{escape_attr(item["image"])}" alt="{escape_attr(item["title"])}" loading="lazy" decoding="async" width="960" height="600">'
        if item.get("image")
        else ""
    )
    photo_class = escape_attr(item.get("photoClass", "photo-center-table"))
    photo_state = " has-image" if item.get("image") else ""
    return f"""
        <article class="catalog-card">
          <div class="catalog-photo {photo_class}{photo_state}" aria-label="{escape_attr(item['title'])}">
            {media_html}
          </div>
          <div class="catalog-info">
            <span class="catalog-tag">{html.escape(item['tag'])}</span>
            {group_html}
            {featured_html}
            <h3>{html.escape(item['title'])}</h3>
            <p>{html.escape(item['description'])}</p>
            {stock_html}
            <dl>{details_html}</dl>
            <a class="catalog-link" href="https://wa.me/{escape_attr(whatsapp_number)}?text={message}" target="_blank" rel="noopener">Orcar esta peca</a>
          </div>
        </article>
    """


def pagination_links(base_path: str, current_page: int, total_pages: int, anchor: str = "", extra_query: dict | None = None) -> str:
    if total_pages <= 1:
        return ""
    links = []
    extra_query = extra_query or {}
    for page_number in range(1, total_pages + 1):
        query = extra_query | {"page": page_number}
        href = f"{base_path}?{urlencode(query)}{anchor}"
        class_name = "pagination-link is-active" if page_number == current_page else "pagination-link"
        links.append(f'<a class="{class_name}" href="{escape_attr(href)}">{page_number}</a>')
    return f'<nav class="catalog-pagination" aria-label="Paginacao do catalogo">{"".join(links)}</nav>'


def render_catalog_items(catalog: list[dict], whatsapp_number: str) -> str:
    if not catalog:
        return '<p class="panel-empty">Nenhum item visivel no catalogo no momento.</p>'
    parts = []
    for item in catalog:
        parts.append(build_catalog_card(item, whatsapp_number))
    return "".join(parts)


def render_catalog_group_links(base_path: str, groups: list[str], active_group: str) -> str:
    if not groups:
        return ""
    links = ['<a class="catalog-filter is-active" href="/catalogo">Todos</a>' if active_group == "Todos" else '<a class="catalog-filter" href="/catalogo">Todos</a>']
    for group in groups:
        href = f"{base_path}?{urlencode({'grupo': group})}"
        class_name = "catalog-filter is-active" if group == active_group else "catalog-filter"
        links.append(f'<a class="{class_name}" href="{escape_attr(href)}">{html.escape(group)}</a>')
    return f'<div class="catalog-filters">{"".join(links)}</div>'


def render_home_catalog_section(catalog: list[dict], settings: dict, whatsapp_number: str, page: int) -> tuple[str, str, str]:
    mode = settings["catalogHomeMode"]
    per_page = settings["catalogPerPage"]
    count = settings["catalogHomeCount"]
    visible_items = visible_catalog(catalog)
    if mode == "pagination":
        total_pages = max(1, (len(visible_items) + per_page - 1) // per_page)
        current_page = max(1, min(page, total_pages))
        start = (current_page - 1) * per_page
        end = start + per_page
        items_html = render_catalog_items(visible_items[start:end], whatsapp_number)
        nav_html = pagination_links("/", current_page, total_pages, "#catalogo")
        cta_html = '<a class="button secondary catalog-section-cta" href="/catalogo">Abrir catalogo completo</a>'
        return items_html, nav_html, cta_html
    if mode == "teaser":
        items_html = render_catalog_items(visible_items[:count], whatsapp_number)
        cta_html = '<a class="button secondary catalog-section-cta" href="/catalogo">Ver mais no catalogo</a>'
        return items_html, "", cta_html
    items_html = render_catalog_items(visible_items, whatsapp_number)
    return items_html, "", ""


def render_faq_html(faq: list[dict]) -> str:
    return "".join(
        f"""
        <article class="faq-card">
          <h3>{html.escape(item['question'])}</h3>
          <p>{html.escape(item['answer'])}</p>
        </article>
        """
        for item in faq
    )


def build_structured_data(settings: dict, catalog: list[dict], faq: list[dict], base_url: str) -> list[dict]:
    visible_items = [item for item in catalog if item.get("visible", True)]
    local_business = {
        "@context": "https://schema.org",
        "@type": "LocalBusiness",
        "name": settings["siteName"],
        "description": settings["seoDescription"],
        "url": base_url,
        "telephone": business_phone_display(settings["whatsapp"]),
        "image": f"{base_url}/assets/img/hero-madeireira-raiz.png",
        "address": {
            "@type": "PostalAddress",
            "streetAddress": settings["address"],
            "addressLocality": settings["city"],
            "addressRegion": settings["state"],
            "addressCountry": "BR"
        },
        "sameAs": [settings["instagram"]],
        "areaServed": settings["city"],
        "hasOfferCatalog": {
            "@type": "OfferCatalog",
            "name": "Catalogo Madeireira Raiz",
            "itemListElement": [
                {
                    "@type": "Offer",
                    "itemOffered": {
                        "@type": "Product",
                        "name": item["title"],
                        "description": item["description"],
                        "category": item["tag"]
                    }
                }
                for item in visible_items[:12]
            ]
        }
    }
    faq_page = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": item["question"],
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": item["answer"]
                }
            }
            for item in faq
        ]
    }
    return [local_business, faq_page]


def section_order_map(settings: dict) -> dict[str, int]:
    order = settings.get("homeSectionsOrder", [])
    return {section: index + 1 for index, section in enumerate(order)}


class RaizHandler(BaseHTTPRequestHandler):
    server_version = "MadeireiraRaiz/1.0"

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "camera=(), geolocation=(), microphone=()")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "; ".join([
                "default-src 'self'",
                "base-uri 'self'",
                "connect-src 'self'",
                "form-action 'self'",
                "frame-ancestors 'none'",
                "img-src 'self' data:",
                "script-src 'self'",
                "style-src 'self'",
                "object-src 'none'"
            ])
        )
        scheme = self.headers.get("X-Forwarded-Proto") or "http"
        if scheme == "https":
            self.send_header("Strict-Transport-Security", f"max-age={HSTS_MAX_AGE}; includeSubDomains")
        super().end_headers()

    def log_message(self, fmt: str, *args) -> None:
        print(f"[{self.log_date_time_string()}] {self.address_string()} {fmt % args}")

    def read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length > MAX_JSON_BODY:
            raise ValueError("Payload muito grande.")
        raw = self.rfile.read(length or 0)
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def send_bytes(self, content: bytes, content_type: str, status: int = 200, cache_control: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", cache_control)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def send_text(self, content: str, content_type: str, status: int = 200, cache_control: str = "no-store") -> None:
        self.send_bytes(content.encode("utf-8"), content_type, status=status, cache_control=cache_control)

    def send_json(self, payload: dict, status: int = 200) -> None:
        self.send_text(json.dumps(payload, ensure_ascii=False), "application/json; charset=utf-8", status=status, cache_control="no-store")

    def not_found(self) -> None:
        self.send_text("Nao encontrado", "text/plain; charset=utf-8", status=404)

    def unauthorized(self, message: str = "Nao autenticado.") -> None:
        self.send_json({"error": message}, status=401)

    def bad_request(self, message: str) -> None:
        self.send_json({"error": message}, status=400)

    def get_session(self) -> dict | None:
        cleanup_sessions()
        cookies = parse_cookies(self.headers.get("Cookie"))
        morsel = cookies.get(SESSION_COOKIE)
        if not morsel:
            return None
        token = morsel.value
        session = SESSIONS.get(token)
        if not session or session["expires"] < time.time():
            SESSIONS.pop(token, None)
            return None
        return session

    def require_session(self) -> dict | None:
        session = self.get_session()
        if not session:
            self.unauthorized()
            return None
        return session

    def set_session_cookie(self, token: str) -> None:
        secure = (self.headers.get("X-Forwarded-Proto") or "http") == "https"
        cookie = f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_TTL}"
        if secure:
            cookie += "; Secure"
        self.send_header("Set-Cookie", cookie)

    def clear_session_cookie(self) -> None:
        secure = (self.headers.get("X-Forwarded-Proto") or "http") == "https"
        cookie = f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
        if secure:
            cookie += "; Secure"
        self.send_header("Set-Cookie", cookie)

    def serve_static_file(self, base_dir: Path, relative_path: str, cache_control: str = "public, max-age=3600") -> None:
        target = (base_dir / relative_path.lstrip("/")).resolve()
        if not str(target).startswith(str(base_dir.resolve())) or not target.is_file():
            self.not_found()
            return
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_bytes(target.read_bytes(), content_type, cache_control=cache_control)

    def render_index_page(self) -> None:
        state = load_state()
        settings = sanitize_settings(state.get("settings", {}))
        catalog = sanitize_catalog(state.get("catalog", []))
        faq = state.get("faq", DEFAULT_STATE["faq"])
        query = parse_qs(urlparse(self.path).query)
        home_catalog_page = clamp_int(query.get("page", ["1"])[0], 1, 1, 999)
        base_url = build_base_url(self)
        whatsapp_number = settings["whatsapp"]
        whatsapp_url = f"https://wa.me/{whatsapp_number}"
        maps_url = f"https://www.google.com/maps/search/?api=1&query={quote(settings['address'])}"
        catalog_html, catalog_nav_html, catalog_cta_html = render_home_catalog_section(catalog, settings, whatsapp_number, home_catalog_page)
        faq_html = render_faq_html(faq)
        order_map = section_order_map(settings)
        structured_data = json_script(build_structured_data(settings, catalog, faq, base_url))
        site_data = json_script({
            "settings": settings,
            "catalog": catalog,
            "faq": faq
        })
        replacements = {
            "{{SEO_TITLE}}": html.escape(settings["seoTitle"]),
            "{{SEO_DESCRIPTION}}": html.escape(settings["seoDescription"]),
            "{{CANONICAL_URL}}": escape_attr(f"{base_url}/"),
            "{{OG_IMAGE_URL}}": escape_attr(f"{base_url}/assets/img/hero-madeireira-raiz.png"),
            "{{SITE_NAME}}": html.escape(settings["siteName"]),
            "{{CITY}}": html.escape(settings["city"]),
            "{{STATE}}": html.escape(settings["state"]),
            "{{HERO_TITLE}}": html.escape(settings["heroTitle"]),
            "{{HERO_COPY}}": html.escape(settings["heroCopy"]),
            "{{CONTACT_TITLE}}": html.escape(settings["contactTitle"]),
            "{{CONTACT_SLOGAN}}": html.escape(settings["contactSlogan"]),
            "{{ADDRESS}}": html.escape(settings["address"]),
            "{{BUSINESS_HOURS}}": html.escape(settings["businessHours"]),
            "{{WHATSAPP_NUMBER}}": escape_attr(whatsapp_number),
            "{{WHATSAPP_URL}}": escape_attr(whatsapp_url),
            "{{INSTAGRAM_URL}}": escape_attr(settings["instagram"]),
            "{{MAPS_URL}}": escape_attr(maps_url),
            "{{CATALOG_HTML}}": catalog_html,
            "{{CATALOG_NAV_HTML}}": catalog_nav_html,
            "{{CATALOG_CTA_HTML}}": catalog_cta_html,
            "{{FAQ_HTML}}": faq_html,
            "{{CATALOG_COLUMNS}}": str(settings["catalogColumnsDesktop"]),
            "{{CATALOG_CARD_SCALE}}": f"{settings['catalogCardScale'] / 100:.2f}",
            "{{ORDER_INTRO}}": str(order_map.get("intro", 1)),
            "{{ORDER_MADEIRAS}}": str(order_map.get("madeiras", 2)),
            "{{ORDER_DESTAQUES}}": str(order_map.get("destaques", 3)),
            "{{ORDER_SOB_MEDIDA}}": str(order_map.get("sob-medida", 4)),
            "{{ORDER_CATALOGO}}": str(order_map.get("catalogo", 5)),
            "{{ORDER_PROCESSO}}": str(order_map.get("processo", 6)),
            "{{ORDER_FAQ}}": str(order_map.get("faq", 7)),
            "{{ORDER_CONTATO}}": str(order_map.get("contato", 8)),
            "{{STRUCTURED_DATA_JSON}}": structured_data,
            "{{SITE_DATA_JSON}}": site_data
        }
        content = INDEX_TEMPLATE.read_text(encoding="utf-8")
        for placeholder, value in replacements.items():
            content = content.replace(placeholder, value)
        self.send_text(content, "text/html; charset=utf-8", cache_control="no-store")

    def render_catalog_page(self) -> None:
        state = load_state()
        settings = sanitize_settings(state.get("settings", {}))
        catalog = sanitize_catalog(state.get("catalog", []))
        visible_items = visible_catalog(catalog)
        query = parse_qs(urlparse(self.path).query)
        active_group = keep_length(query.get("grupo", ["Todos"])[0], 50) or "Todos"
        if settings["catalogPageMode"] != "grouped":
            active_group = "Todos"
        page = clamp_int(query.get("page", ["1"])[0], 1, 1, 999)
        filtered = filter_catalog_by_group(visible_items, active_group)
        per_page = settings["catalogPerPage"]
        total_pages = max(1, (len(filtered) + per_page - 1) // per_page)
        current_page = max(1, min(page, total_pages))
        start = (current_page - 1) * per_page
        end = start + per_page
        page_items = filtered[start:end]
        base_url = build_base_url(self)
        whatsapp_url = f"https://wa.me/{settings['whatsapp']}"
        filters_html = render_catalog_group_links("/catalogo", catalog_groups(visible_items), active_group if settings["catalogPageMode"] == "grouped" else "Todos")
        pagination_html = pagination_links("/catalogo", current_page, total_pages, "", {"grupo": active_group} if active_group != "Todos" else {})
        cards_html = render_catalog_items(page_items, settings["whatsapp"])
        content = f"""<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="{html.escape(settings['seoDescription'])}">
  <meta name="robots" content="index,follow,max-image-preview:large">
  <meta name="theme-color" content="#11100e">
  <link rel="canonical" href="{escape_attr(base_url)}/catalogo">
  <link rel="stylesheet" href="/assets/css/styles.css">
  <title>Catalogo | {html.escape(settings['siteName'])}</title>
</head>
<body class="catalog-page-body" style="--catalog-columns:{settings['catalogColumnsDesktop']}; --catalog-card-scale:{settings['catalogCardScale'] / 100:.2f};">
  <header class="site-header is-scrolled">
    <a class="brand" href="/" aria-label="Madeireira Raiz">
      <img src="/assets/img/logo-madeireira-raiz.svg" alt="Madeireira Raiz" class="brand-logo" width="138" height="69">
    </a>
    <nav class="site-nav" aria-label="Navegacao principal">
      <a href="/">Inicio</a>
      <a href="/#catalogo">Home</a>
      <a href="/catalogo">Catalogo</a>
      <a href="/#contato">Contato</a>
    </nav>
    <a class="header-action" href="{escape_attr(whatsapp_url)}" target="_blank" rel="noopener">WhatsApp</a>
  </header>
  <main class="catalog-page-main">
    <section class="section catalog-page-hero">
      <p class="eyebrow">Catalogo completo</p>
      <h1>Escolha por grupo, navegue por paginas e leve o cliente direto para o WhatsApp.</h1>
      <p>Use os filtros abaixo para ver mesas, armarios, aparadores, janelas, racks e outras pecas da Madeireira Raiz.</p>
      {filters_html if settings["catalogPageMode"] == "grouped" else ""}
    </section>
    <section class="section">
      <div class="catalog-grid">
        {cards_html}
      </div>
      {pagination_html}
    </section>
  </main>
  <a class="floating-whatsapp" href="{escape_attr(whatsapp_url)}" target="_blank" rel="noopener" aria-label="Abrir conversa no WhatsApp">WhatsApp</a>
  <script src="/assets/js/main.js" defer></script>
</body>
</html>"""
        self.send_text(content, "text/html; charset=utf-8", cache_control="no-store")

    def render_panel_page(self) -> None:
        payload = json_script({
            "defaults": {
                "settings": DEFAULT_STATE["settings"],
                "catalog": DEFAULT_STATE["catalog"],
                "finance": DEFAULT_STATE["finance"]
            }
        })
        content = PANEL_TEMPLATE.read_text(encoding="utf-8").replace("{{SITE_DATA_JSON}}", payload)
        self.send_response(200)
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content.encode("utf-8"))

    def handle_robots(self) -> None:
        base_url = build_base_url(self)
        robots = "\n".join([
            "User-agent: *",
            "Allow: /",
            "Disallow: /painel",
            "Disallow: /painel.html",
            "Disallow: /api/",
            "",
            f"Sitemap: {base_url}/sitemap.xml"
        ])
        self.send_text(robots, "text/plain; charset=utf-8", cache_control="public, max-age=3600")

    def handle_sitemap(self) -> None:
        state = load_state()
        base_url = build_base_url(self)
        lastmod = state.get("updatedAt", now_iso())
        xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>{base_url}/</loc>
    <lastmod>{lastmod}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>1.0</priority>
  </url>
  <url>
    <loc>{base_url}/catalogo</loc>
    <lastmod>{lastmod}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>0.9</priority>
  </url>
</urlset>
"""
        self.send_text(xml, "application/xml; charset=utf-8", cache_control="public, max-age=3600")

    def handle_auth_session(self) -> None:
        session = self.get_session()
        if not session:
            self.send_json({"authenticated": False})
            return
        self.send_json({"authenticated": True, "user": {"code": session["code"], "role": session["role"]}})

    def handle_auth_login(self) -> None:
        try:
            payload = self.read_json_body()
        except (ValueError, json.JSONDecodeError):
            self.bad_request("Nao foi possivel ler os dados de login.")
            return
        code = keep_length(payload.get("sellerCode", ""), 60)
        password = str(payload.get("password", "") or "")
        expected_code = os.getenv("PANEL_USER", "admin").strip()
        expected_password = os.getenv("PANEL_PASSWORD", "mudar-agora-123").strip()
        role = os.getenv("PANEL_ROLE", "Administrador").strip() or "Administrador"
        if code != expected_code or password != expected_password:
            self.unauthorized("Codigo ou senha incorretos.")
            return
        token = secrets.token_urlsafe(32)
        SESSIONS[token] = {
            "code": code,
            "role": role,
            "expires": time.time() + SESSION_TTL
        }
        self.send_response(200)
        self.set_session_cookie(token)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(json.dumps({"authenticated": True, "user": {"code": code, "role": role}}, ensure_ascii=False).encode("utf-8"))

    def handle_auth_logout(self) -> None:
        session = self.get_session()
        if session:
            cookies = parse_cookies(self.headers.get("Cookie"))
            token = cookies.get(SESSION_COOKIE)
            if token:
                SESSIONS.pop(token.value, None)
        self.send_response(200)
        self.clear_session_cookie()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def handle_panel_bootstrap(self) -> None:
        session = self.require_session()
        if not session:
            return
        state = load_state()
        payload = {
            "user": {"code": session["code"], "role": session["role"]},
            "settings": sanitize_settings(state.get("settings", {})),
            "catalog": sanitize_catalog(state.get("catalog", [])),
            "finance": sanitize_sales(state.get("finance", [])),
            "defaults": {
                "settings": DEFAULT_STATE["settings"],
                "catalog": DEFAULT_STATE["catalog"],
                "finance": DEFAULT_STATE["finance"]
            }
        }
        self.send_json(payload)

    def update_state(self, key: str, value) -> None:
        with STORE_LOCK:
            state = load_state()
            state[key] = value
            save_state(state)

    def handle_catalog_save(self) -> None:
        if not self.require_session():
            return
        try:
            payload = self.read_json_body()
        except (ValueError, json.JSONDecodeError):
            self.bad_request("Catalogo invalido.")
            return
        catalog = sanitize_catalog(payload.get("catalog"))
        self.update_state("catalog", catalog)
        self.send_json({"ok": True, "catalog": catalog})

    def handle_settings_save(self) -> None:
        if not self.require_session():
            return
        try:
            payload = self.read_json_body()
        except (ValueError, json.JSONDecodeError):
            self.bad_request("Configuracoes invalidas.")
            return
        settings = sanitize_settings(payload.get("settings", {}))
        self.update_state("settings", settings)
        self.send_json({"ok": True, "settings": settings})

    def handle_finance_save(self) -> None:
        if not self.require_session():
            return
        try:
            payload = self.read_json_body()
        except (ValueError, json.JSONDecodeError):
            self.bad_request("Financeiro invalido.")
            return
        finance = sanitize_sales(payload.get("finance"))
        self.update_state("finance", finance)
        self.send_json({"ok": True, "finance": finance})

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in {"/", "/index.html"}:
            self.render_index_page()
            return
        if path == "/catalogo":
            self.render_catalog_page()
            return
        if path in {"/painel", "/painel.html"}:
            self.render_panel_page()
            return
        if path == "/robots.txt":
            self.handle_robots()
            return
        if path == "/sitemap.xml":
            self.handle_sitemap()
            return
        if path == "/api/auth/session":
            self.handle_auth_session()
            return
        if path == "/api/panel/bootstrap":
            self.handle_panel_bootstrap()
            return
        if path.startswith("/assets/"):
            self.serve_static_file(ASSETS_DIR, path.removeprefix("/assets/"))
            return
        if path.startswith("/uploads/"):
            self.serve_static_file(UPLOADS_DIR, path.removeprefix("/uploads/"))
            return
        self.not_found()

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/auth/login":
            self.handle_auth_login()
            return
        if path == "/api/auth/logout":
            self.handle_auth_logout()
            return
        self.not_found()

    def do_PUT(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/panel/catalog":
            self.handle_catalog_save()
            return
        if path == "/api/panel/settings":
            self.handle_settings_save()
            return
        if path == "/api/panel/finance":
            self.handle_finance_save()
            return
        self.not_found()


def run() -> None:
    ensure_runtime_state()
    port = int(os.getenv("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), RaizHandler)
    print(f"Madeireira Raiz ouvindo na porta {port}")
    server.serve_forever()


if __name__ == "__main__":
    run()
