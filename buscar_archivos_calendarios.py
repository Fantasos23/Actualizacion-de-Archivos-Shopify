import os
import urllib.request
import urllib.parse
import json
import time
from pathlib import Path

env_path = Path(__file__).parent / ".env"
if env_path.exists():
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

SHOP_URL = os.getenv("SHOPIFY_SHOP_URL", "libreriatroya-com.myshopify.com").replace("https://", "").replace("http://", "").strip("/")
ACCESS_TOKEN = os.getenv("SHOPIFY_API_TOKEN", "")
API_VERSION = "2024-04"
GRAPHQL_URL = f"https://{SHOP_URL}/admin/api/{API_VERSION}/graphql.json"

HEADERS = {
    "X-Shopify-Access-Token": ACCESS_TOKEN,
    "Content-Type": "application/json"
}

def query_shopify(graphql_query, variables=None):
    payload = {"query": graphql_query}
    if variables:
        payload["variables"] = variables
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers=HEADERS
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))

QUERY_FILES = """
query getFiles($first: Int!, $after: String, $query: String) {
  files(first: $first, after: $after, query: $query) {
    pageInfo {
      hasNextPage
      endCursor
    }
    edges {
      node {
        id
        createdAt
        ... on MediaImage {
          id
          image {
            url
            originalSrc
          }
        }
        ... on GenericFile {
          id
          url
        }
      }
    }
  }
}
"""

def search_files(term):
    print(f"\n--- Buscando archivos con término: '{term}' ---")
    res = query_shopify(QUERY_FILES, {"first": 50, "query": term})
    edges = res.get("data", {}).get("files", {}).get("edges", [])
    print(f"Total encontrados: {len(edges)}")
    for e in edges:
        node = e["node"]
        url = None
        if "image" in node and node["image"]:
            url = node["image"].get("url") or node["image"].get("originalSrc")
        elif "url" in node:
            url = node.get("url")
        print(f"  ID: {node.get('id')} | URL: {url}")
    return edges

if __name__ == "__main__":
    search_files("7708028025700")
    search_files("7708028025120")
    search_files("WhatsAppImage2026-09-11")
    search_files("7708028025")
