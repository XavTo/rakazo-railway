FROM ghcr.io/elie222/rakazo/app@sha256:9a12299a900ce8ea9cd6460a2a963c90be9b9fc0c77b3f7e68ff0373f2985b22
USER root
COPY patch.mjs /tmp/patch.mjs
RUN node /tmp/patch.mjs
USER node
