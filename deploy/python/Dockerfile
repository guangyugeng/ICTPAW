ARG BASE_IMAGE
FROM ${BASE_IMAGE}
USER 0
ENV LANG=C.UTF-8 PIP_NO_INDEX=1 PYTHONNOUSERSITE=1 UV_OFFLINE=1 UV_PYTHON_DOWNLOADS=never
COPY worker.py /opt/sop/worker.py
COPY requirements.txt /opt/sop/requirements.txt
RUN --mount=type=bind,source=wheels,target=/wheels \
    --mount=type=bind,source=uv,target=/tmp/uv \
    /tmp/uv venv --offline --python /usr/bin/python3.11 /opt/sop/venv && \
    /tmp/uv pip install --python /opt/sop/venv/bin/python --offline --no-index --only-binary :all: \
      --link-mode=copy --find-links /wheels -r /opt/sop/requirements.txt && \
    /tmp/uv pip check --offline --python /opt/sop/venv/bin/python && \
    chmod -R a-w /opt/sop && test -x /usr/bin/env && test -x /bin/sh && test -x /usr/bin/tail
WORKDIR /tmp
USER 10001:10001
RUN /opt/sop/venv/bin/python -I -B -c 'import os,numpy,pandas,openpyxl,docx,pptx,pymupdf,matplotlib; assert (os.getuid(),os.getgid())==(10001,10001) and os.access("/tmp", os.W_OK)'
ENTRYPOINT []
CMD ["tail","-f","/dev/null"]
