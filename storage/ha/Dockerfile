FROM postgres:16-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends python3-venv \
 && python3 -m venv /opt/ha \
 && /opt/ha/bin/pip install --no-cache-dir 'patroni[etcd3]==4.0.6' psycopg2-binary==2.9.10 \
 && rm -rf /var/lib/apt/lists/*
COPY patroni.yml /etc/patroni.yml
USER postgres
ENTRYPOINT ["/opt/ha/bin/patroni", "/etc/patroni.yml"]
