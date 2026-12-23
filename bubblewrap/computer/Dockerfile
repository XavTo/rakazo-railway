FROM ghcr.io/elie222/rakazo/computer@sha256:cbcadd402794b0fa51c601b42524b667b7fb2a466b9ad44ea84cc07405b233f4
USER root
ENV LD_PRELOAD=""
RUN apt-get update && apt-get install -y --no-install-recommends bubblewrap socat iproute2 python3-aiohttp && rm -rf /var/lib/apt/lists/* \
 && install -d /app/etc && cp -a /etc/. /app/etc/ \
 && printf '127.0.0.1 localhost\n::1 localhost\n' > /app/etc/hosts && : > /app/etc/resolv.conf
# This Railway runtime supports user namespaces. Keep Chrome's own sandbox active.
RUN grep -q '^FLAGS="--no-sandbox ' /usr/local/bin/rakazo-browser \
 && sed -i 's/^FLAGS="--no-sandbox /FLAGS="/' /usr/local/bin/rakazo-browser
COPY *.py /app/
USER 1000:1000
CMD ["/usr/bin/python3", "-u", "/app/supervisor.py"]
