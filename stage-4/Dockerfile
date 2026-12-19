FROM python:3.12-slim

WORKDIR /app

# Every runtime dependency is installed at build time; no network is needed at run time.
RUN pip install --no-cache-dir tzdata

COPY app.py service.py timeutil.py passwords.py ./
COPY static ./static
COPY demo ./demo

ENV PORT=8080
EXPOSE 8080

CMD ["python", "-u", "app.py"]
