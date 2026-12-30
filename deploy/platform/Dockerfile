# BuildKit, local context assembled by bundle.sh. No remote syntax frontend.
ARG BASE_IMAGE
FROM ${BASE_IMAGE} AS base
USER 0:0
ENTRYPOINT []
ENV LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 PIP_NO_INDEX=1 UV_OFFLINE=1 \
    UV_PYTHON_DOWNLOADS=never HF_HUB_OFFLINE=1 QWENPAW_TELEMETRY_DISABLED=true \
    PATH=/opt/ictpaw/hub/bin:/usr/local/bin:/usr/bin:/bin
RUN test "$(id -u ictpaw)" = 10001 && test "$(id -g ictpaw)" = 10001 && \
    /usr/bin/python3.11 -c 'import sqlite3,ssl,sys; assert sys.version_info[:2]==(3,11); assert sqlite3.connect(":memory:").execute("SELECT json_valid(?)", ("{}",)).fetchone()==(1,)'

FROM base AS stock
COPY uv /usr/local/bin/uv
COPY source/evolution/locks/q2.txt /tmp/q2.txt
RUN --mount=type=bind,source=wheels,target=/wheels \
    uv venv --offline --no-python-downloads --python /usr/bin/python3.11 /opt/ictpaw/hub && \
    uv pip install --offline --no-index --only-binary :all: --find-links /wheels \
      --link-mode=copy --python /opt/ictpaw/hub/bin/python -r /tmp/q2.txt && \
    uv pip check --python /opt/ictpaw/hub/bin/python --offline && \
    chown -R 0:10001 /opt/ictpaw && chmod -R g+rX,go-w /opt/ictpaw

FROM base AS stock-runtime
COPY --from=stock /opt/ictpaw/hub/ /opt/ictpaw/hub/
COPY source/deploy/docker/runtime.sh /opt/ictpaw/runtime.sh
USER 10001:10001
ENV QWENPAW_CHANNEL_PRESET=light
EXPOSE 8088
ENTRYPOINT ["/bin/bash", "/opt/ictpaw/runtime.sh"]

FROM stock AS stock-hub
ENV HUB_VENV=/opt/ictpaw/hub
RUN --mount=type=bind,source=wheels,target=/wheels \
    uv pip install --offline --no-index --find-links /wheels --only-binary :all: \
      --link-mode=copy --python "$HUB_VENV/bin/python" --no-deps docker==7.1.0 && \
    uv pip check --offline --python "$HUB_VENV/bin/python" && \
    chown -R 0:10001 "$HUB_VENV" && chmod -R g+rX,go-w "$HUB_VENV"
USER 10001:10001
ENV HOME=/var/lib/ictpaw QWENPAW_HUB_DIR=/var/lib/ictpaw/hub \
    QWENPAW_WORKING_DIR=/var/lib/ictpaw/work QWENPAW_SECRET_DIR=/var/lib/ictpaw/secret \
    QWENPAW_DEPENDENCY_STATE_DIR=/var/lib/ictpaw/deps
CMD ["qwenpaw", "hub", "--host", "127.0.0.1", "--port", "18088"]

FROM base AS extensions
ENV BRIDGE_SLOTS=/opt/ictpaw/slots HUB_VENV=/opt/ictpaw/hub \
    ARSI_HOME=/opt/ictpaw/arsi NODE_BIN=/opt/ictpaw/bin/node \
    ARSI_COMMIT=772674874ca0dd1976f421563f2d2155f118719b
WORKDIR /opt/ictpaw/current
COPY source/ ./
COPY uv /usr/local/bin/uv
COPY node /opt/ictpaw/bin/node
ADD arsi.tar.gz /opt/ictpaw/arsi/
RUN --mount=type=bind,source=wheels,target=/wheels \
    sha256sum --quiet -c SHA256SUMS && \
    ICTPAW_SDK_ONLY=1 WHEELHOUSE=/wheels bash deploy/install-offline.sh && \
    chown -R 0:10001 /opt/ictpaw && chmod -R g+rX,go-w /opt/ictpaw

USER 10001:10001
ENV HOME=/var/lib/ictpaw-platform ICTPAW_STATE=/var/lib/ictpaw-platform \
    ICTPAW_RUN=/tmp/ictpaw-run EVO_SLOTS=q2,s2,j2,e2,a1 EVO_START_TIMEOUT=180 EVO_SKILL_TIMEOUT=240
CMD ["python", "-B", "-m", "extensions", "--port", "8088"]
