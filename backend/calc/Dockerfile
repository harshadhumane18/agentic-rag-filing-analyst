# Calculator sandbox: stdlib Python + one module. Build context: backend/
FROM python:3.12.15-slim-bookworm
RUN useradd --create-home --uid 10002 calc
WORKDIR /app
COPY src/filing_analyst/__init__.py filing_analyst/__init__.py
COPY src/filing_analyst/agent/calc_expr.py filing_analyst/agent/calc_expr.py
COPY calc/server.py server.py
RUN touch filing_analyst/agent/__init__.py
USER calc
EXPOSE 8080
CMD ["python", "-I", "-c", "import sys; sys.path.insert(0, '/app'); import server; server.make_server().serve_forever()"]
