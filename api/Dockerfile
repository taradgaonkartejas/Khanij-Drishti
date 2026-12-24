FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# Rasterio's manylinux wheel links against Expat at runtime on slim images.
COPY --from=python:3.12 /usr/lib/x86_64-linux-gnu/libexpat.so.1* /usr/lib/x86_64-linux-gnu/
COPY requirements.txt .
# GeoTIFF wheels (notably NumPy) can download slowly in constrained build environments.
RUN pip install --no-cache-dir --retries 10 --timeout 900 -r requirements.txt
# GPU=1 swaps in the CUDA build of ONNX Runtime for the AI change detector (about 3 GB larger).
ARG GPU=0
RUN if [ "$GPU" = "1" ]; then pip uninstall -y onnxruntime \
    && pip install --no-cache-dir --retries 10 --timeout 900 "onnxruntime-gpu[cuda,cudnn]==1.22.0"; fi
COPY app ./app
EXPOSE 8000
# Load the data on first start, then serve.
CMD ["sh", "-c", "python -m app.load --if-empty && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
