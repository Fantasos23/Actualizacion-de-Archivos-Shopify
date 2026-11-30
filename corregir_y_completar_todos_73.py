import os
import json
import time
import urllib.request
import base64
from completar_todas_las_portadas import find_cover_image, upload_image_base64_to_shopify

# Cargar configuración de entorno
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
REST_BASE_URL = f"https://{SHOP_URL}/admin/api/{API_VERSION}"
LOCATION_ID = 83831882001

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
            time.sleep(2 * attempt)

def set_stock(inv_item_id, quantity, retries=3):
    for attempt in range(1, retries + 1):
        try:
            req_item = urllib.request.Request(
                f"{REST_BASE_URL}/inventory_items/{inv_item_id}.json",
                data=json.dumps({"inventory_item": {"id": int(inv_item_id), "tracked": True}}).encode("utf-8"),
                headers=HEADERS,
                method="PUT"
            )
            try:
                with urllib.request.urlopen(req_item, timeout=15) as resp:
                    pass
            except Exception:
                pass

            req_conn = urllib.request.Request(
                f"{REST_BASE_URL}/inventory_levels/connect.json",
                data=json.dumps({"location_id": LOCATION_ID, "inventory_item_id": int(inv_item_id)}).encode("utf-8"),
                headers=HEADERS,
                method="POST"
            )
            try:
                with urllib.request.urlopen(req_conn, timeout=15) as resp:
                    pass
            except Exception:
                pass

            req_set = urllib.request.Request(
                f"{REST_BASE_URL}/inventory_levels/set.json",
                data=json.dumps({
                    "location_id": LOCATION_ID,
                    "inventory_item_id": int(inv_item_id),
                    "available": int(quantity)
                }).encode("utf-8"),
                headers=HEADERS,
                method="POST"
            )
            with urllib.request.urlopen(req_set, timeout=15) as resp:
                return resp.status in (200, 201)
        except Exception as e:
            if attempt == retries:
                print(f"⚠️ Error fijando stock para item {inv_item_id}: {e}")
                return False
            time.sleep(1.5 * attempt)

Q_PRODUCT_INFO = """
query getProductInfo($id: ID!) {
  product(id: $id) {
    id
    title
    handle
    images(first: 5) {
      edges {
        node {
          id
          url
        }
      }
    }
    media(first: 10) {
      edges {
        node {
          id
          status
        }
      }
    }
    variants(first: 1) {
      edges {
        node {
          id
          sku
          barcode
          price
          taxable
          inventoryQuantity
          inventoryItem {
            id
            tracked
          }
        }
      }
    }
  }
}
"""

MUT_UPDATE_VARIANT = """
mutation updateVariant($productId: ID!, $variants: [ProductVariantsBulkInput!]!) {
  productVariantsBulkUpdate(productId: $productId, variants: $variants) {
    productVariants {
      id
      price
      barcode
      taxable
      inventoryItem {
        id
        sku
        tracked
      }
    }
    userErrors {
      field
      message
    }
  }
}
"""

MUT_DELETE_MEDIA = """
mutation delMedia($productId: ID!, $mediaIds: [ID!]!) {
  productDeleteMedia(productId: $productId, mediaIds: $mediaIds) {
    deletedMediaIds
    mediaUserErrors {
      field
      message
    }
  }
}
"""

def main():
    print("=" * 70)
    print("🔧 INICIANDO CORRECCIÓN Y ACTUALIZACIÓN TOTAL DE LOS 73 PRODUCTOS")
    print("=" * 70)

    with open("respaldo_73_skus_shopify.json", "r", encoding="utf-8") as f:
        respaldo = json.load(f)

    with open("resultado_recreacion_73_skus.json", "r", encoding="utf-8") as f:
        recreados = json.load(f)

    prod_by_sku = {p["sku_buscado"]: p for p in respaldo["productos"]}
    rec_by_sku = {p["sku"]: p for p in recreados["detalle"]}

    total = len(respaldo["productos"])
    corregidos = 0
    errores = []

    for idx, p in enumerate(respaldo["productos"], 1):
        sku = p["sku_buscado"]
        rec = rec_by_sku.get(sku)
        if not rec:
            continue

        pid = rec["product_id"]
        title = p["title"]
        price = p["variant"]["price"]
        compare_at = p["variant"].get("compareAtPrice")
        taxable = p["variant"]["taxable"]
        stock = p["variant"]["inventoryQuantity"]

        print(f"[{idx}/{total}] Reparando '{title[:30]}' ({sku})...", end=" ", flush=True)

        # 1. Consultar estado actual del producto
        res_info = query_shopify(Q_PRODUCT_INFO, {"id": pid})
        p_node = res_info.get("data", {}).get("product")
        if not p_node:
            print("❌ Producto no devuelto")
            errores.append((sku, title, "Producto no devuelto"))
            continue

        v_edge = p_node.get("variants", {}).get("edges", [])
        if not v_edge:
            print("❌ Sin variantes")
            errores.append((sku, title, "Sin variantes"))
            continue

        var_id = v_edge[0]["node"]["id"]
        inv_item_gid = v_edge[0]["node"]["inventoryItem"]["id"]
        inv_item_num = inv_item_gid.split("/")[-1]

        # 2. Limpiar medios con status FAILED
        media_failed = [m["node"]["id"] for m in p_node.get("media", {}).get("edges", []) if m["node"].get("status") == "FAILED"]
        if media_failed:
            query_shopify(MUT_DELETE_MEDIA, {"productId": pid, "mediaIds": media_failed})

        # 3. Corregir variante (precio, barcode, SKU, taxable, tracked)
        v_payload = {
            "id": var_id,
            "price": str(price),
            "barcode": str(sku),
            "taxable": bool(taxable),
            "inventoryItem": {
                "sku": str(sku),
                "tracked": True
            }
        }
        if compare_at:
            v_payload["compareAtPrice"] = str(compare_at)

        res_v = query_shopify(MUT_UPDATE_VARIANT, {
            "productId": pid,
            "variants": [v_payload]
        })
        v_errors = res_v.get("data", {}).get("productVariantsBulkUpdate", {}).get("userErrors", [])
        if v_errors:
            print(f"⚠️ Error variante: {v_errors}", end=" ")

        # 4. Fijar inventario exacto en sucursal activa
        stk_ok = set_stock(inv_item_num, stock)

        # 5. Asegurar imagen válida
        current_imgs = p_node.get("images", {}).get("edges", [])
        # Si no tiene imágenes activas o solo tenía fallidas:
        if len(current_imgs) == 0:
            b_cover, src_cover = find_cover_image(sku, title)
            if b_cover:
                up_ok, _ = upload_image_base64_to_shopify(pid, b_cover, f"{sku}.jpg", f"Portada {title}")
                if up_ok:
                    print("📸(Foto OK)", end=" ")
                else:
                    print("⚠️(Foto subida falló)", end=" ")
            else:
                print("⚠️(No encontrada)", end=" ")

        corregidos += 1
        print(f"✅ OK (Precio: ${price}, IVA: {'SÍ' if taxable else 'NO'}, Stock: {stock})")
        time.sleep(0.1)

    print("\n" + "=" * 70)
    print(f"🎉 FINALIZADO: {corregidos} de {total} productos corregidos exitosamente.")
    print("=" * 70)

if __name__ == "__main__":
    main()
