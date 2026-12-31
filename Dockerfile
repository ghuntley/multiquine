FROM python:3.12-slim

LABEL org.opencontainers.image.title="Multiquine (mqc)" \
      org.opencontainers.image.description="General O(N) Multiquine DSL Compiler, verified 5-way Pentaquine (125/125 oracle proofs), extended 7-way Heptaquine, and live in-browser Wasm 3D Pentagram visualiser." \
      org.opencontainers.image.source="https://github.com/ghuntley/multiquine"

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl tar xz-utils \
    && rm -rf /var/lib/apt/lists/*

# Install Wasmer 7.6.0 (auto-detect x86_64 vs aarch64)
ARG WASMER_VERSION=v7.6.0
RUN ARCH="$(uname -m)" \
    && case "$ARCH" in \
         x86_64)  WASMER_ARCH="amd64" ;; \
         aarch64) WASMER_ARCH="arm64" ;; \
         *) echo "Unsupported arch: $ARCH" && exit 1 ;; \
       esac \
    && curl -fsSL "https://github.com/wasmerio/wasmer/releases/download/${WASMER_VERSION}/wasmer-linux-${WASMER_ARCH}.tar.gz" \
       | tar -xz -C /usr/local \
    && wasmer --version

WORKDIR /app
COPY . /app

# Run offline verification of K5 Pentaquine (125/125 oracle checks) on build if desired:
#   docker run --rm multiquine python3 verify.py
EXPOSE 8765
CMD ["python3", "web/serve.py", "8765"]
