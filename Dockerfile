FROM python:3.12-slim

WORKDIR /app

# no dependencies to install: the package is stdlib-only by design, and the
# doctor check fails the build if that ever stops being true
COPY pyproject.toml README.md ./
COPY nestbase ./nestbase
COPY configs ./configs
COPY prompts ./prompts
COPY recipes ./recipes
COPY examples ./examples
COPY scripts ./scripts
COPY tests ./tests
COPY Makefile ./

RUN pip install --no-cache-dir -e . \
 && python -m nestbase doctor

ENV NESTBASE_ROOT=/data/artifacts
VOLUME ["/data/artifacts"]

EXPOSE 8686
ENTRYPOINT ["python", "-m", "nestbase"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8686"]
