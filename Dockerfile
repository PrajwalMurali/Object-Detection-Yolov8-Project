FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    YOLO_CONFIG_DIR=/tmp/.ultralytics \
    MPLCONFIGDIR=/tmp/.matplotlib \
    DJANGO_SETTINGS_MODULE=roadportal.settings

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --upgrade pip \
    && pip install -r requirements.txt \
    && pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu \
    && pip install matplotlib pyyaml requests tqdm psutil polars ultralytics-thop \
    && pip install --no-deps ultralytics

COPY . .

RUN mkdir -p /app/media /app/staticfiles \
    && python manage.py collectstatic --noinput \
    && chmod -R 777 /app

EXPOSE 7860

CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py create_default_users && exec gunicorn roadportal.wsgi:application --bind 0.0.0.0:${PORT:-7860} --workers 2 --threads 4 --timeout 120"]
