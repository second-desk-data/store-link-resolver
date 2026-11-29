# Store Link Resolver — MCP server
# Builds a self-contained image that runs the server over stdio,
# exactly as the README specifies: python3 mcp_server.py
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Dependencies first, for layer caching. The resolver itself is
# stdlib-only; requirements.txt carries only the MCP SDK.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# No secrets are baked into this image. Live eBay resolution uses the
# operator's own credentials, supplied at runtime only:
#   EBAY_APP_ID, EBAY_CERT_ID, EBAY_EPN_CAMPAIGN_ID
# Without them the server still boots and lists its tools; the
# resolver returns its honest empty envelope.

# stdio is the server's default transport.
CMD ["python3", "mcp_server.py"]
