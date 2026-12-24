FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /build
COPY jars.txt .
RUN mkdir lib && while read digest path; do test -z "$digest" && continue; dest="lib/${path##*/}"; curl -fsSL --retry 3 "https://repo.maven.apache.org/maven2/$path" -o "$dest" && echo "$digest  $dest" | sha256sum -c - || exit 1; done < jars.txt
RUN jlink --add-modules java.base,java.management,java.logging,java.sql,jdk.unsupported,java.instrument,jdk.management --strip-debug --no-header-files --no-man-pages --output /jre
COPY Replay.java Scene.java ./
RUN javac -proc:none -cp 'lib/*' Replay.java Scene.java
RUN curl -fsSL --retry 3 https://registry.npmjs.org/@openai/codex/-/codex-0.179.0-linux-x64.tgz -o codex.tgz && echo "e3edec707b872f22e4c2f7ae20489f4ef05e349abe3fae98d52fdefdbe83849d3b7a0a1bb34ca37cba83b7878b82b287a868e364e6463c2ec3e84c6519604ca8  codex.tgz" | sha512sum -c - && tar xzf codex.tgz package/vendor/x86_64-unknown-linux-musl/bin/codex
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN NEXT_TELEMETRY_DISABLED=1 npm run build
# pi runs the coach chat.
FROM node:22-slim AS pi
RUN npm install -g --ignore-scripts @earendil-works/pi-coding-agent@1.11.0
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir /data && chown 10001:10001 /data
COPY --from=build /jre /jre
COPY --from=build /build/lib /app/lib
COPY --from=build /build/*.class /app/
COPY --from=build /build/package/vendor/x86_64-unknown-linux-musl/bin/codex /usr/local/bin/codex
COPY --from=pi /usr/local/bin/node /usr/local/bin/node
COPY --from=pi /usr/local/lib/node_modules/@earendil-works /usr/local/lib/node_modules/@earendil-works
RUN ln -s ../lib/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js /usr/local/bin/pi && pi --version
RUN mkdir /codex && chown 10001:10001 /codex && chmod 700 /codex
ENV CODEX_HOME=/codex PI_CODING_AGENT_DIR=/codex/pi
COPY *.py pi-websearch.ts ./
COPY --from=web /web/out ./web
USER 10001:10001
CMD ["python","-Bu","server.py"]

