# Headless enclosure pipeline: one horn-cli binary for `box bem`, `box bem-merge`
# and `box search` (docs/enclosure-headless.md). No Python, browser or studio.
#
#   docker build -t horn-cli .
#   docker run --rm -v "$PWD/runs:/work/runs" horn-cli box search specs/ehr1.toml --out runs/ehr1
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
