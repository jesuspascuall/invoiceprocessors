from __future__ import annotations

import os
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, g, session, request, jsonify, flash, redirect, url_for
from flask_compress import Compress
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from app.auth_utils import current_supabase_user
from app.services import profiles as profiles_service
from app.services.i18n import (
    get_language_label,
    get_language_options,
    get_translations,
    normalize_language,
    translate,
)
from app.utils import get_error_message
from app.utils.csrf import generate_csrf_token
from app.utils.log_sanitizer import sanitize_error_details, sanitize_text
from celery.schedules import crontab
from app.celery_utils import celery_init_app

# Initialize limiter (will be configured in create_app)
# In production, REDIS_URL must be set for multi-worker rate limiting
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["2000 per day", "500 per hour"],
)

_LANGUAGE_COOKIE_NAME = "lang_preference"
_LANGUAGE_COOKIE_MAX_AGE = 60 * 60 * 24 * 365
_DEFAULT_LANGUAGE = "en"


def _template_translator(key: str, default: str | None = None, **params):
    try:
        lang = getattr(g, "current_language", None)
    except RuntimeError:
        lang = None
    return translate(lang, key, default=default, **params)





def configure_logging(app: Flask) -> None:
    """
    Configura logging estructurado para la aplicación.
    En producción, usa un RotatingFileHandler para escribir a archivo.
    En desarrollo, usa el handler por defecto de Flask.
    """
    if app.config.get('ENV') == 'production':
        # Crear directorio de logs si no existe
        logs_dir = Path(__file__).resolve().parent.parent / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)

        # Configurar handler con rotación
        handler = RotatingFileHandler(
            logs_dir / 'app.log',
            maxBytes=10485760,  # 10 MB
            backupCount=10
        )
        handler.setLevel(logging.INFO)

        # Formato estructurado
        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )
        handler.setFormatter(formatter)

        # Agregar handler y configurar nivel
        app.logger.addHandler(handler)
        app.logger.setLevel(logging.INFO)
    else:
        # En desarrollo, usar nivel DEBUG
        app.logger.setLevel(logging.DEBUG)


def validate_production_config(app: Flask) -> None:
    """
    Valida que las variables de entorno obligatorias estén presentes en producción.

    Raises:
        RuntimeError: Si faltan variables requeridas o APP_SECRET_KEY es demasiado corta.
    """
    if app.config.get('ENV') == 'production':
        # REDIS_URL es opcional pero recomendado para producción con múltiples workers
        required = ['APP_SECRET_KEY', 'SUPABASE_URL', 'OPENAI_API_KEY', 'GOOGLE_API_KEY']
        missing = [k for k in required if not os.getenv(k)]

        if missing:
            raise RuntimeError(f"Missing required env vars for production: {', '.join(missing)}")

        secret_key = os.getenv('APP_SECRET_KEY', '')
        if len(secret_key) < 32:
            raise RuntimeError("APP_SECRET_KEY must be at least 32 characters in production")

        # Advertir si REDIS_URL no está configurado
        if not os.getenv('REDIS_URL'):
            app.logger.warning(
                "REDIS_URL not configured - using in-memory storage. "
                "This will NOT work correctly with multiple workers. "
                "Consider adding Redis for production use."
            )
    else:
        # En desarrollo, solo advertir si REDIS_URL no está configurado
        if not os.getenv('REDIS_URL'):
            app.logger.warning(
                "REDIS_URL not configured - using in-memory storage. "
                "This is OK for development but will NOT work with multiple workers in production."
            )


def create_app() -> Flask:
    base = Path(__file__).resolve().parent.parent
    # Load .env from webapp directory explicitly (important for Celery worker)
    load_dotenv(base / ".env")
    app = Flask(
        __name__,
        template_folder=str(base / "templates"),
        static_folder=str(base / "app" / "static"),
    )

    # OPTIMIZATION: Override get_send_file_max_age to enable caching for static files
    def get_send_file_max_age(filename):
        """
        Override Flask's default behavior to enable caching for static files.
        Returns cache duration in seconds, or None to disable cache-control.
        """
        # Enable long cache for static files (1 year)
        # The after_request hook will refine this based on version parameter
        return 31536000  # 1 year

    app.get_send_file_max_age = get_send_file_max_age

    up = base / "uploads"
    up.mkdir(parents=True, exist_ok=True)

    # Determinar entorno
    flask_env = os.getenv("FLASK_ENV", "development")
    is_production = flask_env == "production"

    # Configurar ProxyFix para manejar headers de proxy (Railway, etc.)
    # Esto permite que Flask genere URLs correctas con HTTPS detrás de un proxy
    if is_production:
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=1,
            x_proto=1,
            x_host=1,
            x_prefix=1
        )

    # Configurar compresión gzip para reducir tamaño de respuestas
    Compress(app)

    app.config.update(
        ENV=flask_env,
        UPLOAD_DIR=str(up),
        SUPABASE_URL=os.getenv("SUPABASE_URL", ""),
        # Backend can use service role via SUPABASE_API_KEY, frontend uses SUPABASE_ANON_KEY.
        SUPABASE_KEY=os.getenv("SUPABASE_API_KEY", "") or os.getenv("SUPABASE_ANON_KEY", ""),
        SUPABASE_ANON_KEY=os.getenv("SUPABASE_ANON_KEY", ""),
        SUPABASE_SCHEMA=os.getenv("SUPABASE_SCHEMA", "public"),
        SUPABASE_BUCKET=os.getenv("SUPABASE_BUCKET", "invoices"),
        SUPABASE_SIGNED_URL_EXPIRES=int(os.getenv("SUPABASE_SIGNED_URL_EXPIRES", "3600")),
        ALLOWED_EXTENSIONS={"pdf", "xml", "jpg", "jpeg", "png", "tif", "tiff"},
        MAX_CONTENT_LENGTH=32 * 1024 * 1024,
        SECRET_KEY=os.getenv("APP_SECRET_KEY", "dev-secret-key"),
        # Configuración de sesiones seguras
        SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE", "True" if is_production else "False").lower() == "true",
        SESSION_COOKIE_HTTPONLY=os.getenv("SESSION_COOKIE_HTTPONLY", "True").lower() == "true",
        SESSION_COOKIE_SAMESITE=os.getenv("SESSION_COOKIE_SAMESITE", "Lax"),
        ASSET_VERSION=os.getenv("ASSET_VERSION", "1"),
        # Stripe payment configuration
        STRIPE_SECRET_KEY=os.getenv("STRIPE_SECRET_KEY", ""),
        STRIPE_PUBLISHABLE_KEY=os.getenv("STRIPE_PUBLISHABLE_KEY", ""),
        STRIPE_WEBHOOK_SECRET=os.getenv("STRIPE_WEBHOOK_SECRET", ""),
        SUBSCRIPTION_CURRENCY=os.getenv("SUBSCRIPTION_CURRENCY", "EUR"),
        CELERY=dict(
            broker_url=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
            result_backend=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
            task_ignore_result=True,
            # Task routing configuration for priority queues
            task_routes={
                'app.services.invoices.process_invoice_job': {'queue': 'manual_queue'},
                'app.services.email_processor.process_email_file': {'queue': 'email_queue'},
                'app.services.dynamics.tasks.*': {'queue': 'dynamics_queue'},
                'app.services.factusol.tasks.*': {'queue': 'celery'},
            },
            # Default queue for tasks without explicit routing
            task_default_queue='celery',
            # Priority settings (higher number = higher priority)
            task_queue_max_priority=10,
            task_default_priority=5,
            # Celery Beat schedule for periodic tasks
            beat_schedule={
                # Dynamics 365 BC Integration tasks
                'dynamics-vendor-reconciliation': {
                    'task': 'app.services.dynamics.tasks.reconcile_all_vendors',
                    'schedule': crontab(hour=2, minute=0),  # 2 AM daily
                },
                'dynamics-renew-subscriptions': {
                    'task': 'app.services.dynamics.tasks.renew_webhook_subscriptions',
                    'schedule': crontab(hour='*/12'),  # Every 12 hours
                },
                'dynamics-retry-failed-exports': {
                    'task': 'app.services.dynamics.tasks.retry_failed_exports',
                    'schedule': crontab(minute='*/15'),  # Every 15 minutes
                },
                # Factusol Cloud Integration tasks
                'factusol-proveedor-reconciliation': {
                    'task': 'app.services.factusol.tasks.reconcile_all_proveedores',
                    'schedule': crontab(hour=2, minute=30),  # 2:30 AM daily (after Dynamics)
                },
                'factusol-retry-failed-exports': {
                    'task': 'app.services.factusol.tasks.retry_failed_factura_exports',
                    'schedule': crontab(minute='*/15'),  # Every 15 minutes
                },
            },
            # Timezone for beat schedule
            timezone='UTC',
        ),
        # Use Redis for rate limiting only in production to avoid local connection errors
        RATELIMIT_STORAGE_URI=os.getenv("REDIS_URL") if is_production else "memory://",
        # Fail fast on Redis connection issues instead of blocking for OS-level timeout
        RATELIMIT_STORAGE_OPTIONS={"socket_connect_timeout": 5, "socket_timeout": 5} if is_production else {},
        # Allow requests through when Redis is unreachable rather than returning 500
        RATELIMIT_SWALLOW_ERRORS=True,
    )

    if is_production:
        app.config.from_prefixed_env()

    # Initialize Celery
    celery_init_app(app)

    # Validar configuración en producción
    validate_production_config(app)

    # Configurar logging estructurado
    configure_logging(app)

    # Configurar CORS para producción
    cors_origins = os.getenv("CORS_ALLOWED_ORIGINS", "")
    if cors_origins:
        # CORS_ALLOWED_ORIGINS puede ser una lista separada por comas
        # Ejemplo: "https://app.example.com,https://www.example.com"
        origins_list = [origin.strip() for origin in cors_origins.split(",") if origin.strip()]
        CORS(app, origins=origins_list, supports_credentials=True)
    elif is_production:
        # En producción sin CORS configurado, bloquear CORS por defecto
        # Si no tienes frontend separado, esto está bien
        app.logger.info("CORS not configured - using same-origin policy")
    else:
        # En desarrollo, permitir todos los orígenes
        CORS(app, origins="*", supports_credentials=True)

    # Exponer configuración de Supabase a todas las plantillas
    @app.before_request
    def load_active_processor():  # type: ignore[override]
        active = session.get("active_processor") or {}
        g.active_processor = active or None
        if not getattr(g, "supabase_processor_id", None):
            pid = (active.get("id") or active.get("processor_id") or "").strip() if isinstance(active, dict) else ""
            if pid:
                g.supabase_processor_id = pid

    @app.before_request
    def load_language_preferences():  # type: ignore[override]
        g.language_cookie_to_set = None
        language_from_query = normalize_language(request.args.get("lang"))
        user = current_supabase_user(force=False)
        profile_language = None
        if user:
            cached_lang = normalize_language(session.get("profile_language"))
            if cached_lang:
                profile_language = cached_lang
            else:
                try:
                    profile = profiles_service.ensure_profile_exists(user.get("id"))
                    if profile is not None:
                        g.cached_profile = profile
                        resolved = normalize_language((profile or {}).get("language"))
                        if resolved:
                            profile_language = resolved
                        else:
                            profile_language = _DEFAULT_LANGUAGE
                        if session.get("profile_language") != profile_language:
                            session["profile_language"] = profile_language
                            session.modified = True
                except Exception as e:
                    app.logger.warning(f"Could not load profile for language preferences: {type(e).__name__}")
                    profile_language = _DEFAULT_LANGUAGE
        language = profile_language or language_from_query
        if not language:
            cookie_lang = normalize_language(request.cookies.get(_LANGUAGE_COOKIE_NAME))
            if cookie_lang:
                language = cookie_lang
        if not language:
            stored = normalize_language(session.get("preferred_language"))
            language = stored or _DEFAULT_LANGUAGE
        if session.get("preferred_language") != language:
            session["preferred_language"] = language
            session.modified = True

        g.current_language = language
        g.current_language_label = get_language_label(language)
        g.available_languages = get_language_options()

        existing_cookie = normalize_language(request.cookies.get(_LANGUAGE_COOKIE_NAME))
        if user:
            target = profile_language or language
            if target and target != existing_cookie:
                g.language_cookie_to_set = target
        elif language_from_query and language_from_query != existing_cookie:
            g.language_cookie_to_set = language_from_query
        elif not existing_cookie:
            g.language_cookie_to_set = language

    @app.context_processor
    def inject_supabase():  # type: ignore[override]
        import time
        from app.services.subscription_plans import get_subscription_plan, localized_plan_name
        from app.services.usage_tracker import get_usage_info

        active = session.get("active_processor") or {}
        if not isinstance(active, dict):
            active = {}
        active_id = (active.get("id") or active.get("processor_id") or "").strip()
        active_name = (active.get("title") or active.get("name") or "").strip()
        language = getattr(g, "current_language", None) or normalize_language(session.get("preferred_language")) or _DEFAULT_LANGUAGE
        translations = get_translations(language)
        available_languages = getattr(g, "available_languages", get_language_options())
        subscription_strings = translations.get("subscription", {}) if isinstance(translations, dict) else {}

        # Get user usage info and subscription plan
        # OPTIMIZATION: Use session cache to avoid DB queries on every request
        usage_info = None
        subscription_plan_name = None
        profile = None
        plan = None
        user = current_supabase_user(force=False)
        if user:
            user_id = user.get("id")
            cache_key_prefix = f"user_cache_{user_id}"
            cache_timestamp_key = f"{cache_key_prefix}_timestamp"
            current_time = time.time()
            cache_ttl = 60  # 1 minute cache (reduced from 5 minutes for faster usage counter updates)

            # Check if cache is still valid
            cached_timestamp = session.get(cache_timestamp_key, 0)
            cache_is_valid = (current_time - cached_timestamp) < cache_ttl

            if cache_is_valid:
                # Use cached data
                profile = session.get(f"{cache_key_prefix}_profile")
                plan = session.get(f"{cache_key_prefix}_plan")
                usage_info = session.get(f"{cache_key_prefix}_usage")
                subscription_plan_name = session.get(f"{cache_key_prefix}_plan_name")
            else:
                # Refresh cache from database
                try:
                    # Try to reuse profile from previous calls (load_language_preferences)
                    profile = getattr(g, "cached_profile", None)
                    if not profile:
                        profile = profiles_service.ensure_profile_exists(user_id)
                        if profile:
                            g.cached_profile = profile
                except Exception as e:
                    app.logger.warning(f"Could not load user profile: {type(e).__name__}")
                    profile = None

                if profile:
                    try:
                        plan_id = profile.get("subscription_plan_id")
                        if plan_id:
                            # Optimization: cache plan in g to avoid re-fetching if possible
                            plan = getattr(g, "cached_plan", None)
                            if not plan or plan.get("id") != plan_id:
                                plan = get_subscription_plan(plan_id)
                                g.cached_plan = plan
                    except Exception as e:
                        app.logger.warning(f"Could not load subscription plan: {type(e).__name__}")
                        plan = None

                    # Calculate usage using shared service logic
                    usage_info = get_usage_info(
                        user_id=user_id,
                        profile_override=profile,
                        plan_override=plan
                    )

                    if plan:
                        subscription_plan_name = localized_plan_name(plan, strings=subscription_strings)

                # Store in session cache
                session[cache_timestamp_key] = current_time
                session[f"{cache_key_prefix}_profile"] = profile
                session[f"{cache_key_prefix}_plan"] = plan
                session[f"{cache_key_prefix}_usage"] = usage_info
                session[f"{cache_key_prefix}_plan_name"] = subscription_plan_name
                session.modified = True

        return {
            "SUPABASE_URL": app.config.get("SUPABASE_URL", ""),
            "SUPABASE_ANON_KEY": app.config.get("SUPABASE_ANON_KEY", ""),
            "active_processor": active or None,
            "active_processor_id": active_id or None,
            "active_processor_name": active_name or None,
            "current_language": language,
            "current_lang": language,
            "current_language_label": get_language_label(language),
            "available_languages": available_languages,
            "trans": _template_translator,
            "translate": _template_translator,
            "ui_translations": translations,
            "menu_strings": translations.get("menu", {}),
            "common_strings": translations.get("common", {}),
            "user_usage_info": usage_info,
            "subscription_plan_name": subscription_plan_name,
        }

    @app.after_request
    def sync_language_cookie(response):  # type: ignore[override]
        language = getattr(g, "language_cookie_to_set", None)
        if language:
            response.set_cookie(
                _LANGUAGE_COOKIE_NAME,
                language,
                max_age=_LANGUAGE_COOKIE_MAX_AGE,
                samesite=app.config.get("SESSION_COOKIE_SAMESITE", "Lax"),
                secure=app.config.get("SESSION_COOKIE_SECURE", False),
                httponly=False,
            )
        return response

    @app.after_request
    def set_cache_headers(response):  # type: ignore[override]
        """
        OPTIMIZATION: Set appropriate cache headers for static resources.
        Reduces render-blocking time by ~100ms according to performance insights.
        """
        # Skip if it's not a GET or HEAD request
        if request.method not in ('GET', 'HEAD'):
            return response

        path = request.path

        # Static assets with version parameter: long cache
        if path.startswith('/static/'):
            if 'v=' in request.query_string.decode() or app.config.get('ASSET_VERSION') in request.query_string.decode():
                # With version: cache for 1 year (immutable)
                response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
            else:
                # Without version: cache for 1 hour with revalidation
                response.headers['Cache-Control'] = 'public, max-age=3600, must-revalidate'

        # mailbox-page.js: cache for 1 hour
        elif '/mailbox-page.js' in path:
            response.headers['Cache-Control'] = 'public, max-age=3600'

        # HTML pages for authenticated users: short cache with revalidation
        elif path.startswith('/mailbox/') and any(path.endswith(tab) for tab in ['campos', 'exportar', 'contactos']):
            response.headers['Cache-Control'] = 'private, max-age=60, must-revalidate'

        return response
    app.jinja_env.globals["csrf_token"] = generate_csrf_token
    from .blueprints.home import bp as home_bp
    from .blueprints.mailbox import bp as mailbox_bp
    from .blueprints.auth import bp as auth_bp
    from .blueprints.health import bp as health_bp
    from .blueprints.profile import bp as profile_bp
    from .blueprints.stripe_api import bp as stripe_bp
    from .blueprints.mailbox.integrations import integrations_bp
    from .blueprints.mailbox.dynamics import dynamics_bp
    from .blueprints.mailbox.factusol import factusol_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(home_bp)
    app.register_blueprint(mailbox_bp)
    app.register_blueprint(integrations_bp)
    app.register_blueprint(dynamics_bp)
    app.register_blueprint(factusol_bp)
    app.register_blueprint(health_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(stripe_bp)

    # Inicializar rate limiter
    limiter.init_app(app)

    # Manejador de excepciones global
    @app.errorhandler(Exception)
    def handle_exception(e):
        """Maneja excepciones no capturadas y muestra mensajes amigables al usuario."""
        # Don't catch HTTPException - let Flask handle it normally (404, 403, etc.)
        if isinstance(e, HTTPException):
            return e

        # Log técnico (server-side) con stack trace sanitizado
        import traceback
        error_details = {
            "error_type": type(e).__name__,
            "error_message": str(e),
            "path": request.path,
            "method": request.method,
            "user_agent": request.headers.get('User-Agent', 'Unknown'),
        }
        # Sanitize error details to prevent credential/token exposure in logs
        safe_details = sanitize_error_details(error_details)
        app.logger.error(f"Unhandled exception: {safe_details}", exc_info=True)

        # In development, show detailed error in console (still sanitized)
        if app.debug:
            sanitized_trace = sanitize_text(traceback.format_exc())
            app.logger.error(f"Full stack trace:\n{sanitized_trace}")
            # In debug mode, show actual error to help debugging
            if request.is_json:
                return jsonify({"error": str(e), "type": type(e).__name__}), 500
            flash(f"Error: {type(e).__name__}: {str(e)}", "error")
            return redirect(url_for('home.index'))

        # Mensaje genérico para usuario en producción
        if request.is_json:
            return jsonify({"error": get_error_message('database_error')}), 500

        flash(get_error_message('database_error'), "error")
        return redirect(url_for('home.index'))

    return app
