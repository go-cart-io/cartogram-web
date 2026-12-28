import re
import secrets

import handlers
import settings
from flask import abort, jsonify, make_response, render_template, request

# Only these categories can appear in the analytics document's URL or title.
PAGES = {
    "main.index": "home",
    "main.cookies": "cookies",
    "main.contact": "contact",
    "cartogram.create_cartogram": "create",
    "cartogram.edit_cartogram": "edit",
    "cartogram.get_cartogram": "example",
    "cartogram.get_cartogram_by_name": "example",
    "cartogram.cartogram_by_key": "shared",
}

# These are collection destinations. Only the tag loader may supply scripts.
REGIONAL_SOURCES = "https://*.google-analytics.com https://*.analytics.google.com"


def measurement_id():
    value = settings.CARTOGRAM_GA_TRACKING_ID
    return value if re.fullmatch(r"G-[A-Z0-9]{4,20}", value) else None


def consent():
    if request.origin and request.origin != request.host_url.rstrip("/"):
        abort(403)
    choice = request.form.get("consent")
    if choice not in ("yes", "no"):
        return jsonify(error="Invalid choice"), 400

    response = jsonify(error="none")
    response.set_cookie(
        "tracking",
        "track" if choice == "yes" else "do_not_track",
        max_age=31536000,
        secure=True,
        httponly=True,
        samesite="Lax",
    )
    if choice == "no":
        # Only the server configuration may supply names for Set-Cookie.
        names = ["_ga", "_gid", "_gat"]
        if stream := measurement_id():
            names.append("_ga_" + stream.removeprefix("G-"))
        for name in names:
            if name not in request.cookies:
                continue
            response.delete_cookie(name, secure=True)
            if request.host.split(":")[0] in ("go-cart.io", "www.go-cart.io"):
                response.delete_cookie(name, domain="go-cart.io", secure=True)
    response.cache_control.no_store = True
    return response


def determine_tracking_action(request):
    preference = request.cookies.get("tracking")
    return {
        "action": (
            preference if preference in ("track", "do_not_track") else "demand_consent"
        ),
        "enabled": bool(measurement_id()),
        "page": (
            "preview"
            if request.endpoint == "cartogram.cartogram_by_key"
            and request.view_args.get("mode") == "preview"
            else PAGES.get(request.endpoint)
        ),
    }


def frame(page):
    # Re-check the HttpOnly preference even on cached pages and after a tab restore.
    tracking_id = measurement_id()
    if (
        not tracking_id
        or request.cookies.get("tracking") != "track"
        or page not in {*PAGES.values(), "preview"}
        or request.query_string
    ):
        abort(404)
    nonce = secrets.token_urlsafe(24)
    response = make_response(
        render_template(
            "analytics.html",
            page=page,
            tracking_id=tracking_id,
            nonce=nonce,
            maps=[m["key"] for m in handlers.get_sorted_handler_names()],
        )
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'; "
        f"script-src 'nonce-{nonce}' https://www.googletagmanager.com; "
        f"connect-src {REGIONAL_SOURCES} https://analytics.google.com https://www.googletagmanager.com; "
        f"img-src {REGIONAL_SOURCES}"
    )
    response.cache_control.no_store = True
    return response
