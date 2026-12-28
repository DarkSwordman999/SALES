FROM postgres:16-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends age \
    && rm -rf /var/lib/apt/lists/*
COPY --chmod=755 archive.sh restore.sh seed.sh standby.sh /usr/local/bin/
