import os
import json
import time
import urllib.request

env_vars = {}
if os.path.exists(".env"):
    with open(".env", "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env_vars[k.strip()] = v.strip().strip("\"'")

SHOP_URL = env_vars.get("SHOPIFY_SHOP_URL", "libreriatroya-com.myshopify.com")
API_TOKEN = env_vars.get("SHOPIFY_API_TOKEN")
API_VERSION = "2024-04"
GRAPHQL_URL = f"https://{SHOP_URL}/admin/api/{API_VERSION}/graphql.json"

HEADERS = {
    "X-Shopify-Access-Token": API_TOKEN,
    "Content-Type": "application/json"
}

def query_shopify(graphql_query, variables=None, retries=3):
    payload = {"query": graphql_query}
    if variables:
        payload["variables"] = variables
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(
                GRAPHQL_URL,
                data=json.dumps(payload).encode("utf-8"),
                headers=HEADERS
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                res = json.loads(resp.read().decode("utf-8"))
                cost = res.get("extensions", {}).get("cost", {})
                throttle = cost.get("throttleStatus", {})
                available = throttle.get("currentlyAvailable", 1000)
                restore_rate = throttle.get("restoreRate", 100)
                if available < 350:
                    time.sleep(max((500 - available) / restore_rate, 0.5))
                return res
        except Exception as e:
            if attempt == retries:
                raise e
            time.sleep(1.5 * attempt)

Q_FIND_PRODUCT = """
query findProduct($query: String!) {
  products(first: 2, query: $query) {
    edges {
      node {
        id
        title
      }
    }
  }
}
"""

MUT_SET_METAS = """
mutation setMeta($metafields: [MetafieldsSetInput!]!) {
  metafieldsSet(metafields: $metafields) {
    metafields {
      id
      namespace
      key
      value
    }
    userErrors {
      field
      message
    }
  }
}
"""

def main():
    print("=" * 70)
    print("✨ APLICANDO METACAMPOS EN MINÚSCULAS (autor, editorial, categoria)")
    print("=" * 70)

    with open("respaldo_73_skus_shopify.json", "r", encoding="utf-8") as f:
        respaldo = json.load(f)

    productos = respaldo["productos"]
    total = len(productos)
    exitosos = 0
    fallidos = 0

    for idx, p in enumerate(productos, 1):
        sku = p["sku_buscado"]
        title = p["title"]
        m_dict = p.get("metafields", {})

        autor_val = m_dict.get("custom.autor") or m_dict.get("custom.Autor") or ""
        editorial_val = m_dict.get("custom.editorial") or m_dict.get("custom.Editorial") or ""
        categoria_val = m_dict.get("custom.categoria") or m_dict.get("custom.Categoria") or ""

        print(f"[{idx}/{total}] Asignando '{title[:28]}' ({sku})...", end=" ", flush=True)

        # Buscar el ID actual en vivo del producto
        res_find = query_shopify(Q_FIND_PRODUCT, {"query": f"barcode:{sku} OR sku:{sku}"})
        edges = res_find.get("data", {}).get("products", {}).get("edges", [])
        if not edges:
            print("❌ Producto no encontrado en vivo")
            fallidos += 1
            continue

        prod_id = edges[0]["node"]["id"]

        meta_payload = []
        if autor_val:
            meta_payload.append({
                "ownerId": prod_id,
                "namespace": "custom",
                "key": "autor",
                "value": str(autor_val),
                "type": "single_line_text_field"
            })
        if editorial_val:
            meta_payload.append({
                "ownerId": prod_id,
                "namespace": "custom",
                "key": "editorial",
                "value": str(editorial_val),
                "type": "single_line_text_field"
            })
        if categoria_val:
            meta_payload.append({
                "ownerId": prod_id,
                "namespace": "custom",
                "key": "categoria",
                "value": str(categoria_val),
                "type": "single_line_text_field"
            })

        if not meta_payload:
            print("ℹ️ Sin metacampos que asignar")
            exitosos += 1
            continue

        res_set = query_shopify(MUT_SET_METAS, {"metafields": meta_payload})
        errs = res_set.get("data", {}).get("metafieldsSet", {}).get("userErrors", [])
        if errs:
            print(f"⚠️ Error: {errs}")
            fallidos += 1
        else:
            exitosos += 1
            print(f"✅ OK (autor='{autor_val[:12]}', editorial='{editorial_val[:12]}', categoria='{categoria_val[:12]}')")

        time.sleep(0.08)

    print("\n" + "=" * 70)
    print(f"🎉 FINALIZADO:")
    print(f"  • Exitosos: {exitosos} de {total}")
    print(f"  • Fallidos: {fallidos}")
    print("=" * 70)

if __name__ == "__main__":
    main()
