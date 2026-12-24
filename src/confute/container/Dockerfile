FROM ghcr.io/astral-sh/uv:0.13.17-python3.14-trixie-slim

ENV UV_SYSTEM_PYTHON=1 UV_NO_CACHE=1
RUN uv pip install --quiet pytest==9.2.0
COPY witness.py /confute/

# The network is on during this step, so the code of the pull request is not here.
# Only its lists of dependencies are, and --no-build refuses every package that
# would have to run code of its own to be installed.
COPY lists /lists
WORKDIR /lists
RUN uv pip install --quiet --no-build -r requirements.txt

WORKDIR /code
ENV HOME=/tmp PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
ENTRYPOINT ["python", "/confute/witness.py"]
