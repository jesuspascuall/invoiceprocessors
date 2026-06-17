"""WSGI entrypoint for production servers like Railway or Render."""

from app import create_app

app = create_app()
