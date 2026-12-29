ARG PROGRAM=overlay
ARG WEB=web
FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /build
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY jars.txt .
RUN mkdir lib && while read -r digest path; do test -z "$digest" && continue; dest="lib/${path##*/}"; curl -fsSL --retry 3 "https://repo.maven.apache.org/maven2/$path" -o "$dest" && echo "$digest  $dest" | sha256sum -c - || exit 1; done < jars.txt
RUN jlink --add-modules java.base,java.management,java.logging,java.sql,jdk.unsupported,java.instrument,jdk.management --strip-debug --no-header-files --no-man-pages --output /jre
RUN curl -fsSL --retry 3 https://registry.npmjs.org/@openai/codex/-/codex-0.179.0-linux-x64.tgz -o codex.tgz && echo "e3edec707b872f22e4c2f7ae20489f4ef05e349abe3fae98d52fdefdbe83849d3b7a0a1bb34ca37cba83b7878b82b287a868e364e6463c2ec3e84c6519604ca8  codex.tgz" | sha512sum -c - && tar xzf codex.tgz package/vendor/x86_64-unknown-linux-musl/bin/codex
RUN curl -fsSL --retry 3 https://storage.googleapis.com/antigravity-public/antigravity-cli/1.6.4-4620199824064512/linux-x64/cli_linux_x64.tar.gz -o agy.tar.gz && echo "ec5844c3130cd78b9ccdb10ec9bf6f6ec960933b4cc3efe7c23c6a80b4635591d2a4b3cc9d8e25c5afe0b60adddca3452cbea67112bade42f09240ad5e1d3272  agy.tar.gz" | sha512sum -c - && tar xzf agy.tar.gz antigravity && rm agy.tar.gz
# Our own code last: a change in it downloads nothing again.
COPY Replay.java Scene.java ./
RUN javac -proc:none -cp 'lib/*' Replay.java Scene.java
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN --mount=type=cache,id=dota-next,target=/web/.next/cache NEXT_TELEMETRY_DISABLED=1 npm run build
# The window the player keeps over the game: one .exe, cross-built for Windows so nobody needs the tools for it.
FROM messense/cargo-xwin:latest@sha256:f6767984464ce67e6647fa159194c302985bb82516f722576349b65a9d106e53 AS overlay
RUN cargo xwin cache xwin
WORKDIR /src
COPY overlay/ ./
COPY gsi.cfg /
# Crates and compiled dependencies stay between builds (downloading them took minutes), only the program is compiled.
# touch: cargo goes by file times, and a file restored from a backup may look older than what was built last.
ENV CARGO_TARGET_DIR=/target
RUN --mount=type=cache,id=dota-crates,target=/usr/local/cargo/registry --mount=type=cache,id=dota-target,target=/target \
    touch src/main.rs && cargo test --locked && cargo xwin build --locked --release --target x86_64-pc-windows-msvc && mkdir /out && cp /target/x86_64-pc-windows-msvc/release/DotaCoach.exe /out/
# tests/run.sh passes PROGRAM=nothing and WEB=nothing: the tests need neither, its types are checked on their own.
FROM node:22-slim AS nothing
RUN mkdir -p /out /web/out/_next
FROM ${PROGRAM} AS program
FROM ${WEB} AS site
# pi runs the coach chat.
FROM node:22-slim AS pi
RUN npm install -g --ignore-scripts @earendil-works/pi-coding-agent@1.11.0
FROM python:3.12-slim
# deploy.sh removes the images of earlier deploys by it.
LABEL app=dota-coach
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir /data /activity && chown 10001:10001 /data /activity
COPY --from=build /jre /jre
COPY --from=build /build/lib /app/lib
COPY --from=build /build/*.class /app/
COPY --from=build /build/package/vendor/x86_64-unknown-linux-musl/bin/codex /usr/local/bin/codex
COPY --from=build /build/antigravity /usr/local/bin/agy
COPY --from=pi /usr/local/bin/node /usr/local/bin/node
COPY --from=pi /usr/local/lib/node_modules/@earendil-works /usr/local/lib/node_modules/@earendil-works
RUN ln -s ../lib/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js /usr/local/bin/pi && pi --version && chmod 755 /usr/local/bin/agy && agy --version
RUN mkdir /codex /agy && chown 10001:10001 /codex /agy && chmod 700 /codex /agy
ENV CODEX_HOME=/codex PI_CODING_AGENT_DIR=/codex/pi AGY_HOME=/agy AGY_CLI_DISABLE_AUTO_UPDATE=1 AGY_CLI_FORCE_FILE_TOKEN_STORAGE=1
COPY --from=program /out /app/overlay
COPY *.py pi-websearch.ts gsi.cfg etalon.json ./
COPY --from=site /web/out ./web
USER 10001:10001
CMD ["python","-Bu","server.py"]
