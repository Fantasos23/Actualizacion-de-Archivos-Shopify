import os
import urllib.request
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

def query_shopify(payload):
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers=HEADERS
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))

QUERY_FILES = """
query getFiles($first: Int!, $after: String) {
  files(first: $first, after: $after) {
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

targets = [
    "7708028025700",
    "7708028025120",
    "7708028025",
    "10.18.55",
    "10.18.58",
    "ovejita",
    "ovejitas",
    "rosado",
    "azul"
]

all_matching_files = []
cursor = None
page = 1
total_scanned = 0

print("Iniciando escaneo de la biblioteca de archivos de Shopify...")

while True:
    variables = {"first": 250}
    if cursor:
        variables["after"] = cursor
    
    res = query_shopify({"query": QUERY_FILES, "variables": variables})
    if "errors" in res:
        print("Error en query:", res["errors"])
        break
        
    files_data = res.get("data", {}).get("files", {})
    edges = files_data.get("edges", [])
    if not edges:
        break
        
    total_scanned += len(edges)
    for e in edges:
        node = e["node"]
        url = None
        if "image" in node and node["image"]:
            url = node["image"].get("url") or node["image"].get("originalSrc")
        elif "url" in node:
            url = node.get("url")
            
        if url:
            for t in targets:
                if t.lower() in url.lower():
                    all_matching_files.append({
                        "target": t,
                        "id": node["id"],
                        "url": url,
                        "createdAt": node.get("createdAt")
                    })
                    print(f"🎯 COINCIDENCIA [{t}]: {url}")
                    break

    page_info = files_data.get("pageInfo", {})
    if not page_info.get("hasNextPage"):
        break
    cursor = page_info.get("endCursor")
    print(f"Página {page} procesada ({total_scanned} archivos escaneados hasta ahora)...")
    page += 1
    time.sleep(0.1)

print("\n" + "="*60)
print(f"ESCANEO COMPLETADO: {total_scanned} archivos analizados en {page} páginas.")
print(f"Total de coincidencias encontradas: {len(all_matching_files)}")
print("="*60)
for m in all_matching_files:
    print(f"[{m['target']}] ({m['createdAt']}) ID: {m['id']} -> {m['url']}")
