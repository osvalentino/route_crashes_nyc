# Hugging Face Space (Docker SDK). Built from the folder assembled by app/build_space.sh.
FROM python:3.12-slim

RUN useradd -m -u 1000 user
WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=user . .

# Writable caches (GeoSearch, ORS responses, scored results) live inside the app folder or /tmp.
ENV CRASHCOMMUTE_ROOT=/home/user/app \
    PYTHONPATH=/home/user/app/src \
    APP_CACHE_DIR=/tmp/crashcommute_app_cache \
    PYTHONUNBUFFERED=1
USER user
EXPOSE 7860

# ORS_API_KEY comes from the Space secret of the same name (never from files).
CMD ["panel", "serve", "app/app.py", "--address", "0.0.0.0", "--port", "7860", \
     "--allow-websocket-origin", "*", "--num-procs", "1", "--warm"]
