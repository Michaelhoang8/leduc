# The forecast API. Bake in an exported champion:
#   python -m leduc.mlops.pipeline export --out model && docker build -t leduc-forecast .
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY leduc/ leduc/
RUN pip install --no-cache-dir ".[serve]"
COPY model/ /model/
ENV LEDUC_MODEL_DIR=/model
USER 10001
EXPOSE 8077
CMD ["uvicorn", "leduc.mlops.serve:app", "--host", "0.0.0.0", "--port", "8077"]
