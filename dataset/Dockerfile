FROM python:3.11-slim

WORKDIR /build
COPY requirements.txt .
# CPU-only torch first — otherwise pip drags in multi-GB CUDA wheels on aarch64.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir -r requirements.txt

# Bake the embedding model into the image so dataset builds start offline-ready.
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"

COPY build_dataset.py .
# Prebuilt, pre-indexed golden dataset (extracted by default; REBUILD=1 regenerates).
COPY prebuilt/ /build/prebuilt/
ENV LANC_WAREHOUSE=/data/lance/warehouse \
    LANC_DATASET=news \
    SAMPLE_SIZE=20000

CMD ["python", "build_dataset.py"]
