FROM python:3.11-slim

WORKDIR /srv
COPY requirements.txt .
# CPU-only torch first — otherwise pip drags in multi-GB CUDA wheels on aarch64.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir -r requirements.txt

# Bake the embedding model into the image so the app starts offline-ready.
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"

COPY main.py .
COPY static/ static/

EXPOSE 8080
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]
