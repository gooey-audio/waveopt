# Headless pipelines: one horn-cli binary for `box bem`, `box bem-merge` and
# `box search` (docs/enclosure-headless.md), and `wg evaluate`, the waveguide
# search worker (mesh, solve, score one design; tools/wgsearch). No Python,
# browser or studio. The Modal backend builds the same binary in a sandbox
# (tools/wgsearch/src/modal.ts) instead of pulling this image.
#
#   docker build -t horn-cli .
#   docker run --rm -v "$PWD/runs:/work/runs" horn-cli box search specs/ehr1.toml --out runs/ehr1
#   echo '<design json>' | docker run -i --rm horn-cli wg evaluate - --tier full
#
# Build for the host CPU with --build-arg RUSTFLAGS="-C target-cpu=native"
# (only for images that run on the machine type they were built on).

FROM rust:1-bookworm AS build
ARG RUSTFLAGS=""
ENV RUSTFLAGS=${RUSTFLAGS}
WORKDIR /src
COPY Cargo.toml Cargo.lock ./
COPY crates ./crates
RUN cargo build --release --locked -p horn-cli && strip target/release/horn-cli

FROM debian:bookworm-slim
# curl: `blob:` designs; ca-certificates for it.
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=build /src/target/release/horn-cli /usr/local/bin/horn-cli
WORKDIR /work
COPY specs ./specs
COPY examples/enclosures ./examples/enclosures
ENTRYPOINT ["horn-cli"]
CMD ["--help"]
