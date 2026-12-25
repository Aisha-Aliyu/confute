FROM ghcr.io/astral-sh/uv:0.14.0-python3.14-trixie-slim@sha256:e77ac878fd4efce2e1def4c187ce5c96b81ad57ef7a744adb29e668650479e02

ENV UV_SYSTEM_PYTHON=1 UV_NO_CACHE=1
RUN uv pip install --quiet --no-build --exclude-newer "7 days" pytest==9.2.0
COPY witness.py /confute/

# The network is on during this step, so the code of the pull request is not here.
# Only what it depends on is, without any options, and --no-build refuses every
# package that would have to run code of its own to be installed.
COPY requirements.txt constraints.txt /lists/
RUN uv pip install --quiet --no-build -r /lists/requirements.txt -c /lists/constraints.txt

WORKDIR /code
ENV HOME=/tmp PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
