from datetime import timedelta

from pydantic_settings import BaseSettings, SettingsConfigDict

class Config(BaseSettings):
    # ================================
    # API KEYS
    # ================================
    OPENAI_API_KEY: str
    GROQ_API_KEY: str
    GOOGLE_API_KEY: str

    # ================================
    # DATABASE
    # ================================
    DATABASE_URL: str

    # ================================
    # REDIS
    # ================================
    REDIS_URL: str

    # ================================
    # S3
    # ================================
    S3_ENDPOINT_URL: str
    S3_ACCESS_KEY: str
    S3_SECRET_KEY: str
    S3_BUCKET: str

    # ================================
    # EMBEDDINGS
    # ================================
    EMBEDDING_DIM: int = 1536
    EMBEDDING_MODEL: str = "text-embedding-3-small"


    # ================================
    # INGESTION
    # ================================
    MAX_UPLOAD_BYTES: int = 25 * 1024 * 1024  # 25 MB
    MAX_FILENAME_LENGTH: int = 200
    # A PENDING/PROCESSING version whose latest job hasn't moved for this long is
    # considered stuck (e.g. worker killed) and may be retried.
    STALE_AFTER: timedelta = timedelta(minutes=15)

    # Extension -> canonical MIME type (browsers report MIME types unreliably).
    ALLOWED_TYPES: dict[str, str] = {
        ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".txt": "text/plain",
        ".md": "text/markdown",
        ".csv": "text/csv",
    }

    # ================================
    # CONNECTED SOURCES (web pages, Google Drive, Notion, Confluence)
    # ================================
    # Headless-browser service (apps/renderer) for JavaScript-built pages. Empty = plain HTTP only.
    RENDERER_URL: str = ""
    # Off by default so a pasted URL can't make the server read internal services (SSRF).
    # Turn on only for an intranet you trust; the renderer has its own copy of this flag.
    SOURCE_ALLOW_PRIVATE_NETWORKS: bool = False
    SOURCE_MAX_ITEMS: int = 200  # documents one sync may bring in
    SOURCE_FETCH_TIMEOUT_SECONDS: float = 30.0
    WEB_CRAWL_MAX_PAGES: int = 100  # upper bound for a site crawl's max_pages
    WEB_CRAWL_DELAY_SECONDS: float = 1.0  # pause between pages, to be polite to the site
    # Google Drive: a service-account key file; share folders with its email. Without it only
    # single files shared as "anyone with the link" can be added.
    GOOGLE_SERVICE_ACCOUNT_FILE: str = ""
    NOTION_TOKEN: str = ""  # internal integration secret; share pages with the integration
    CONFLUENCE_BASE_URL: str = ""  # e.g. https://your-team.atlassian.net (Cloud)
    CONFLUENCE_EMAIL: str = ""
    CONFLUENCE_API_TOKEN: str = ""

    # ================================
    # CHUNKING
    # ================================
    CHUNK_MAX_TOKENS: int = 600
    CHUNK_OVERLAP_TOKENS: int = 80
    MAX_CHUNKS_PER_DOCUMENT: int = 10_000  # cost/time guard for embedding

    # ================================
    # LLM / RETRIEVAL
    # ================================
    LLM_PROVIDER: str = "openai"
    LLM_MODEL: str = "gpt-4.1"
    LLM_REASONING_EFFORT: str | None = None
    LLM_MAX_OUTPUT_TOKENS: int = 2000
    RETRIEVAL_TOP_K: int = 6
    RETRIEVAL_MIN_SCORE: float = 0.2  # eval: 0.3 refused answerable questions; the model refuses unanswerable ones itself
    CHAT_HISTORY_MESSAGES: int = 6
    RETRIEVAL_FOLLOW_UP: bool = True  # second search for facts the first results point to (one extra LLM call)
    # Model for that check; empty = LLM_MODEL. gpt-4.1-mini was tried and rejected: it issued queries
    # for 22/48 eval questions (vs 2), added noise chunks and was slower overall. See eval/README.md.
    LLM_FOLLOW_UP_MODEL: str | None = None
    # "vector" or "hybrid". Vector won on both eval question sets once the corpus held only the demo
    # pack (see eval/README.md); hybrid stays available for corpora with many exact codes and names.
    RETRIEVAL_MODE: str = "vector"

    # ================================
    # AUTH
    # ================================
    SESSION_COOKIE_NAME: str = "ekp_session"
    SESSION_TTL_DAYS: int = 7
    COOKIE_SECURE: bool = False      # set True behind HTTPS
    COOKIE_SAMESITE: str = "lax"     # "none" if the client and API are on different sites (needs COOKIE_SECURE=True)
    COOKIE_DOMAIN: str | None = None
    CORS_ORIGINS: str = "http://localhost:3000"   # comma-separated
    ALLOW_SIGNUP: bool = True

    # ================================
    # DAILY USAGE LIMITS (bounded cost when anyone can sign up)
    # ================================
    # Per account per UTC day (*_PER_USER) and for all accounts together (*_TOTAL); 0 = no limit.
    # None in development; docker-compose.prod.yml sets them. A question calls the LLM; an upload,
    # a retry or a source sync embeds text. Scheduled syncs are not counted.
    QUOTA_QUESTIONS_PER_USER: int = 0
    QUOTA_QUESTIONS_TOTAL: int = 0
    QUOTA_UPLOADS_PER_USER: int = 0
    QUOTA_UPLOADS_TOTAL: int = 0
    QUOTA_SOURCE_SYNCS_PER_USER: int = 0
    QUOTA_SOURCE_SYNCS_TOTAL: int = 0
    QUOTA_EXEMPT_EMAILS: str = ""  # comma-separated accounts with no limits, e.g. the owner's

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

app_config = Config()