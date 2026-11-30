import os
import json
import time
import urllib.request
import csv

# Load .env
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

QUERY_SEARCH = """
query searchProduct($query: String!) {
  products(first: 5, query: $query) {
    edges {
      node {
        id
        title
        handle
        descriptionHtml
        description
        status
        vendor
        productType
        tags
        seo {
          title
          description
        }
        collections(first: 10) {
          edges {
            node {
              id
              title
              handle
            }
          }
        }
        images(first: 20) {
          edges {
            node {
              id
              url
              altText
              width
              height
            }
          }
        }
        variants(first: 10) {
          edges {
            node {
              id
              title
              sku
              barcode
              price
              compareAtPrice
              taxable
              inventoryQuantity
              inventoryItem {
                id
                tracked
                inventoryLevels(first: 5) {
                  edges {
                    node {
                      location {
                        id
                        name
                      }
                      quantities(names: ["available"]) {
                        name
                        quantity
                      }
                    }
                  }
                }
              }
            }
          }
        }
        metafields(first: 100) {
          edges {
            node {
              id
              namespace
              key
              value
              type
              description
            }
          }
        }
      }
    }
  }
}
"""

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
        res = json.loads(resp.read().decode("utf-8"))
        cost = res.get("extensions", {}).get("cost", {})
        throttle = cost.get("throttleStatus", {})
        available = throttle.get("currentlyAvailable", 1000)
        restore_rate = throttle.get("restoreRate", 100)
        if available < 300:
            sleep_time = (500 - available) / restore_rate
            time.sleep(max(sleep_time, 0.5))
        return res

SKUS_RAW = """
9791388177033
9791388177026
9791388177019
9791388177002
9791387749040
9791387749033
9791387749026
9791387749002
9791387662325
9791387662318
9791387595500
9791387595470
9789587458367
9789587457148
9789586892049
9789586892018
9789586891998
9788497779869
9788497779197
9788497778541
9788497778497
9788497778305
9788497777964
9788497776820
9788497775977
9788497775663
9788497775267
9788497774932
9788497774154
9788491118787
9788491118190
9788491117834
9788491117551
9788491115908
9788491112549
9788491110224
9788491110217
9788477209140
9788469644454
9788419252951
9788416192656
9788416192649
9788416192625
9788416192281
9788415968962
9788415955375
9788410439283
9788410391444
9788410391437
9788410239944
9788410239555
9788410121492
9786289765335
9786289565034
9786287874411
9786287551381
9786072130586
9786072130562
9781400351459
9781400351411
8477200297
7708028025700
7708028025120
1000017368
1000017177
1000017126
1000014888
1000005115
1000002849
1000000994
1000000509
1000000203
1000000106
"""

def main():
    skus = [s.strip() for s in SKUS_RAW.strip().splitlines() if s.strip()]
    print(f"Total SKUs a buscar en Shopify: {len(skus)}")

    encontrados = []
    no_encontrados = []
    productos_completos = []

    for idx, sku in enumerate(skus, 1):
        print(f"[{idx}/{len(skus)}] Buscando SKU '{sku}'...", end=" ", flush=True)
        # 1. Probar con barcode:{sku} OR sku:{sku}
        res = query_shopify(QUERY_SEARCH, {"query": f"barcode:{sku} OR sku:{sku}"})
        edges = res.get("data", {}).get("products", {}).get("edges", [])
        
        # 2. Si no encuentra, intentar búsqueda general por el término sku
        if not edges:
            res = query_shopify(QUERY_SEARCH, {"query": f"{sku}"})
            edges = res.get("data", {}).get("products", {}).get("edges", [])

        if not edges:
            print("❌ NO ENCONTRADO")
            no_encontrados.append(sku)
            continue

        # Encontrar la mejor coincidencia
        matched_node = None
        for edge in edges:
            node = edge["node"]
            variants = node.get("variants", {}).get("edges", [])
            for v_edge in variants:
                v = v_edge["node"]
                if str(v.get("sku", "")).strip() == sku or str(v.get("barcode", "")).strip() == sku:
                    matched_node = node
                    break
            if matched_node:
                break
        
        if not matched_node and edges:
            matched_node = edges[0]["node"]

        prod_id = matched_node["id"]
        title = matched_node["title"]
        handle = matched_node["handle"]
        
        # Extraer variante
        v_edges = matched_node.get("variants", {}).get("edges", [])
        variant = v_edges[0]["node"] if v_edges else {}
        price = variant.get("price", "0.00")
        stock = variant.get("inventoryQuantity", 0)
        taxable = variant.get("taxable", False)
        var_sku = variant.get("sku", "")
        var_barcode = variant.get("barcode", "")

        # Extraer metacampos
        meta_dict = {}
        for m_edge in matched_node.get("metafields", {}).get("edges", []):
            m = m_edge["node"]
            meta_dict[f"{m['namespace']}.{m['key']}"] = m["value"]

        # Extraer imágenes
        img_edges = matched_node.get("images", {}).get("edges", [])
        img_urls = [img["node"]["url"] for img in img_edges]

        print(f"✅ ENCONTRADO: '{title[:35]}' (ID: {prod_id.split('/')[-1]}, Stock: {stock}, Precio: {price}, Imágenes: {len(img_urls)})")
        
        item_backup = {
            "sku_buscado": sku,
            "product_id": prod_id,
            "title": title,
            "handle": handle,
            "descriptionHtml": matched_node.get("descriptionHtml", ""),
            "vendor": matched_node.get("vendor", ""),
            "productType": matched_node.get("productType", ""),
            "tags": matched_node.get("tags", []),
            "status": matched_node.get("status", "ACTIVE"),
            "seo": matched_node.get("seo", {}),
            "variant": {
                "id": variant.get("id"),
                "sku": var_sku or sku,
                "barcode": var_barcode or sku,
                "price": price,
                "compareAtPrice": variant.get("compareAtPrice"),
                "taxable": taxable,
                "inventoryQuantity": stock,
                "inventoryItem": variant.get("inventoryItem", {})
            },
            "metafields": meta_dict,
            "metafields_raw": [m["node"] for m in matched_node.get("metafields", {}).get("edges", [])],
            "images": img_urls,
            "collections": [c["node"]["title"] for c in matched_node.get("collections", {}).get("edges", [])],
            "raw_product": matched_node
        }
        productos_completos.append(item_backup)
        encontrados.append(sku)
        time.sleep(0.05)

    print("\n" + "=" * 60)
    print(f"📊 RESULTADO DE LA RECOLECCIÓN:")
    print(f"  • Total solicitados: {len(skus)}")
    print(f"  • Encontrados en Shopify: {len(encontrados)}")
    print(f"  • No encontrados: {len(no_encontrados)}")
    if no_encontrados:
        print(f"  • SKUs no encontrados: {no_encontrados}")
    print("=" * 60)

    # Guardar en archivo JSON de respaldo
    out_json = "respaldo_73_skus_shopify.json"
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump({
            "fecha_recoleccion": time.strftime("%Y-%m-%d %H:%M:%S"),
            "total_solicitados": len(skus),
            "total_encontrados": len(encontrados),
            "total_no_encontrados": len(no_encontrados),
            "skus_no_encontrados": no_encontrados,
            "productos": productos_completos
        }, f, indent=2, ensure_ascii=False)
    print(f"💾 Respaldo JSON guardado en: {out_json}")

    # Guardar resumen en CSV
    out_csv = "resumen_73_skus_recolectados.csv"
    with open(out_csv, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "SKU Buscado", "Encontrado", "Shopify ID", "Título", "Handle", 
            "Precio", "Stock", "Impuesto (Taxable)", "Imágenes", 
            "Meta Autor", "Meta Editorial", "Meta Categoría", "Meta Páginas", "Meta Presentación"
        ])
        for p in productos_completos:
            m = p["metafields"]
            writer.writerow([
                p["sku_buscado"],
                "SÍ",
                p["product_id"],
                p["title"],
                p["handle"],
                p["variant"]["price"],
                p["variant"]["inventoryQuantity"],
                "SÍ" if p["variant"]["taxable"] else "NO",
                len(p["images"]),
                m.get("custom.autor", ""),
                m.get("custom.editorial", ""),
                m.get("custom.categoria", ""),
                m.get("custom.paginas", ""),
                m.get("custom.presentacion", "")
            ])
        for sku in no_encontrados:
            writer.writerow([sku, "NO", "", "", "", "", "", "", "", "", "", "", "", ""])

    print(f"📄 Resumen CSV guardado en: {out_csv}")

if __name__ == "__main__":
    main()
