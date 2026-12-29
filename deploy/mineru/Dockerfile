# BuildKit, preloaded openEuler image with python3.12, venv, pip and libgomp.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
USER 0:0
WORKDIR /opt/mineru
ENV PATH=/opt/mineru/venv/bin:/usr/local/bin:/usr/bin:/bin \
    HOME=/tmp XDG_CACHE_HOME=/tmp/cache LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1 HF_HUB_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 MINERU_TELEMETRY_DISABLED=1 DO_NOT_TRACK=1 \
    MINERU_HOME=/tmp/mineru MINERU_MODEL_BASE_DIR=/models MINERU_MODEL_SOURCE=local \
    MINERU_MODEL_SMALL_BACKEND=onnx MINERU_MODEL_ONNX_DEVICE=cpu \
    MINERU_MODEL_VLM_ENGINE=llama-cpp MINERU_MODEL_VLM_MAX_CONCURRENCY=1
COPY requirements.txt worker.py ./
RUN --mount=type=bind,source=wheels,target=/wheels \
    python3.12 -m venv /opt/mineru/venv && \
    python -m pip install --no-cache-dir --no-index --find-links=/wheels --only-binary=:all: --no-deps -r requirements.txt && \
    python -m pip check && \
    python -c 'import onnxruntime as ort; ort.disable_telemetry_events(); import worker; assert worker.version("mineru")==worker.VERSION; from mineru.parser import parse'
USER 10001:10001
ENTRYPOINT ["/opt/mineru/venv/bin/python", "-B", "/opt/mineru/worker.py"]
CMD ["/exchange"]
