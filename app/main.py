import os
from functools import lru_cache

from flask import Flask, jsonify
from google.cloud import firestore


@lru_cache(maxsize=1)
def message_document():
    client = firestore.Client(project=os.environ["PROJECT_ID"], database=os.environ["FIRESTORE_DB"])
    return client.document("messages/home")


def read_message():
    snapshot = message_document().get(timeout=4, retry=None)
    return snapshot.get("text")


def create_app(reader=read_message):
    app = Flask(__name__)

    @app.after_request
    def secure(response):
        response.headers.update({
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
        })
        return response

    @app.get("/healthz")
    def health():
        return "ok", 200, {"Content-Type": "text/plain"}

    @app.get("/")
    def home():
        return app.send_static_file("index.html")

    @app.get("/api/message")
    def message():
        try:
            value = reader()
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Invalid message")
        except Exception as error:
            app.logger.error("Message lookup failed (%s)", type(error).__name__)
            return jsonify(error="Message unavailable"), 503
        return jsonify(message=value)

    return app
