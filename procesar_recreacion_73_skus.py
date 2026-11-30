import os
import json
import time
import urllib.request
import csv

# Cargar .env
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
        if available < 350:
            time.sleep(max((500 - available) / restore_rate, 0.5))
        return res

def set_inventory_rest(inventory_item_id, quantity):
    try:
        # 1. Asegurar tracked: True en inventory_item
        req_item = urllib.request.Request(
            f"{REST_BASE_URL}/inventory_items/{inventory_item_id}.json",
            data=json.dumps({"inventory_item": {"id": int(inventory_item_id), "tracked": True}}).encode("utf-8"),
            headers=HEADERS,
            method="PUT"
        )
        try:
            with urllib.request.urlopen(req_item) as resp:
                pass
        except Exception:
            pass

        # 2. Conectar location si no está conectada
        req_conn = urllib.request.Request(
            f"{REST_BASE_URL}/inventory_levels/connect.json",
            data=json.dumps({"location_id": LOCATION_ID, "inventory_item_id": int(inventory_item_id)}).encode("utf-8"),
            headers=HEADERS,
            method="POST"
        )
        try:
            with urllib.request.urlopen(req_conn) as resp:
                pass
        except Exception:
            pass

        # 3. Fijar nivel de inventario
        req_set = urllib.request.Request(
            f"{REST_BASE_URL}/inventory_levels/set.json",
            data=json.dumps({
                "location_id": LOCATION_ID,
                "inventory_item_id": int(inventory_item_id),
                "available": int(quantity)
            }).encode("utf-8"),
            headers=HEADERS,
            method="POST"
        )
        with urllib.request.urlopen(req_set) as resp:
            return resp.status in (200, 201)
    except Exception as e:
        print(f"⚠️ Error fijando stock para item {inventory_item_id}: {e}")
        return False

# Mutaciones GraphQL
DELETE_MUTATION = """
mutation delProd($input: ProductDeleteInput!) {
  productDelete(input: $input) {
    deletedProductId
    userErrors {
      field
      message
    }
  }
}
"""

CREATE_MUTATION = """
mutation createProd($input: ProductInput!, $media: [CreateMediaInput!]) {
  productCreate(input: $input, media: $media) {
    product {
      id
      title
      handle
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
            inventoryItem {
              id
            }
          }
        }
      }
    }
    userErrors {
      field
      message
    }
  }
}
"""

BULK_VARIANT_MUTATION = """
mutation productVariantsBulkUpdate($productId: ID!, $variants: [ProductVariantsBulkInput!]!) {
  productVariantsBulkUpdate(productId: $productId, variants: $variants) {
    productVariants {
      id
      price
      barcode
      taxable
      sku
      inventoryItem {
        id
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

CREATE_MEDIA_MUTATION = """
mutation productCreateMedia($productId: ID!, $media: [CreateMediaInput!]!) {
  productCreateMedia(productId: $productId, media: $media) {
    media {
      id
      status
    }
    mediaUserErrors {
      field
      message
    }
  }
}
"""

def main():
    print("=" * 70)
    print("🔄 INICIANDO PROCESO DE ELIMINACIÓN Y RECREACIÓN DE 73 SKUs EN SHOPIFY")
    print("=" * 70)

    # 1. Cargar respaldo recolectado
    with open("respaldo_73_skus_shopify.json", "r", encoding="utf-8") as f:
        data = json.load(f)

    productos = data["productos"]
    print(f"📦 Total productos en el respaldo: {len(productos)}")

    # ========================================================
    # PASO 1: ELIMINACIÓN DE PRODUCTOS EXISTENTES
    # ========================================================
    print("\n--- PASO 1: ELIMINANDO PRODUCTOS EXISTENTES EN SHOPIFY ---")
    deleted_ids = []
    delete_errors = []

    for idx, p in enumerate(productos, 1):
        prod_id = p["product_id"]
        title = p["title"]
        sku = p["sku_buscado"]
        print(f"[{idx}/{len(productos)}] Eliminando '{title[:32]}' ({sku})...", end=" ", flush=True)

        try:
            res = query_shopify(DELETE_MUTATION, {"input": {"id": prod_id}})
            errors = res.get("data", {}).get("productDelete", {}).get("userErrors", [])
            if not errors:
                deleted_ids.append(prod_id)
                print("✅ ELIMINADO")
            else:
                print(f"❌ Error: {errors}")
                delete_errors.append((prod_id, title, errors))
        except Exception as e:
            print(f"❌ Excepción: {e}")
            delete_errors.append((prod_id, title, str(e)))
        time.sleep(0.08)

    print(f"\nResumen eliminación: {len(deleted_ids)} eliminados. Errores: {len(delete_errors)}")

    # Esperar unos segundos para permitir que Shopify limpie índices
    print("\n⏳ Esperando 5 segundos para asentamiento de índices en Shopify...")
    time.sleep(5)

    # ========================================================
    # PASO 2: RECREACIÓN DE PRODUCTOS CON TODOS SUS DATOS
    # ========================================================
    print("\n--- PASO 2: RECREANDO PRODUCTOS CON TODOS LOS DATOS DILIGENCIADOS ---")
    recreated_results = []
    success_count = 0
    fail_count = 0

    for idx, p in enumerate(productos, 1):
        sku = p["sku_buscado"]
        title = p["title"]
        handle = p["handle"]
        desc_html = p.get("descriptionHtml") or f"<p>{title}</p>"
        vendor = p.get("vendor") or "Librería Troya"
        product_type = p.get("productType") or "Libros"
        tags = p.get("tags") or []
        price = str(p["variant"].get("price") or "0.00")
        compare_at = p["variant"].get("compareAtPrice")
        taxable = bool(p["variant"].get("taxable", False))
        stock = int(p["variant"].get("inventoryQuantity") or 0)
        images = p.get("images") or []

        print(f"[{idx}/{len(productos)}] Creando '{title[:32]}' (SKU: {sku}, Stock: {stock}, IVA: {taxable})...", end=" ", flush=True)

        # Construir metacampos limpios
        metafields_input = []
        for m in p.get("metafields_raw", []):
            ns = m.get("namespace")
            k = m.get("key")
            v = m.get("value")
            t = m.get("type")
            if ns == "judgeme":
                continue
            if v is not None and str(v).strip():
                metafields_input.append({
                    "namespace": ns,
                    "key": k,
                    "value": str(v),
                    "type": t
                })

        # Construir media input
        media_input = []
        for img_url in images:
            if img_url and str(img_url).startswith("http"):
                media_input.append({
                    "originalSource": img_url,
                    "mediaContentType": "IMAGE",
                    "alt": f"Portada {title}"
                })

        prod_input = {
            "title": title,
            "handle": handle,
            "descriptionHtml": desc_html,
            "status": "ACTIVE",
            "vendor": vendor,
            "productType": product_type,
            "tags": tags,
            "metafields": metafields_input
        }

        # 2.1 Crear producto en Shopify
        new_prod = None
        user_errors = []
        try:
            res_c = query_shopify(CREATE_MUTATION, {
                "input": prod_input,
                "media": media_input if media_input else None
            })
            c_data = res_c.get("data", {}).get("productCreate", {})
            user_errors = c_data.get("userErrors", [])
            new_prod = c_data.get("product")

            # Fallback inteligente si el handle ya existiera
            if user_errors and any("handle" in str(e.get("field", [])).lower() or "handle" in str(e.get("message", "")).lower() for e in user_errors):
                prod_input["handle"] = f"{handle}-{sku}"
                res_c = query_shopify(CREATE_MUTATION, {
                    "input": prod_input,
                    "media": media_input if media_input else None
                })
                c_data = res_c.get("data", {}).get("productCreate", {})
                user_errors = c_data.get("userErrors", [])
                new_prod = c_data.get("product")

                if user_errors and any("handle" in str(e.get("field", [])).lower() or "handle" in str(e.get("message", "")).lower() for e in user_errors):
                    prod_input.pop("handle", None)
                    res_c = query_shopify(CREATE_MUTATION, {
                        "input": prod_input,
                        "media": media_input if media_input else None
                    })
                    c_data = res_c.get("data", {}).get("productCreate", {})
                    user_errors = c_data.get("userErrors", [])
                    new_prod = c_data.get("product")

        except Exception as ex:
            user_errors = [{"field": ["network"], "message": str(ex)}]

        if not new_prod:
            print(f"❌ Error al crear: {user_errors}")
            fail_count += 1
            recreated_results.append({
                "sku": sku,
                "title": title,
                "status": "ERROR_CREACION",
                "errors": user_errors
            })
            continue

        new_prod_id = new_prod["id"]
        new_handle = new_prod["handle"]
        v_edges = new_prod.get("variants", {}).get("edges", [])
        new_var_id = v_edges[0]["node"]["id"] if v_edges else None
        inv_item_id = None
        if v_edges and v_edges[0]["node"].get("inventoryItem"):
            inv_item_id = v_edges[0]["node"]["inventoryItem"].get("id")

        # 2.2 Actualizar variante con SKU, barcode, price, compareAtPrice, taxable
        variant_payload = {
            "id": new_var_id,
            "sku": str(sku),
            "barcode": str(sku),
            "price": str(price),
            "taxable": taxable,
            "inventoryItem": {
                "sku": str(sku),
                "tracked": True
            }
        }
        if compare_at:
            variant_payload["compareAtPrice"] = str(compare_at)

        res_v = query_shopify(BULK_VARIANT_MUTATION, {
            "productId": new_prod_id,
            "variants": [variant_payload]
        })
        v_res = res_v.get("data", {}).get("productVariantsBulkUpdate", {})
        v_errors = v_res.get("userErrors", [])
        if v_errors:
            print(f"⚠️ Alerta en variante: {v_errors}", end=" ")

        # Obtener inventory_item_id numérico de la variante actualizada
        p_vars = v_res.get("productVariants", [])
        if p_vars and p_vars[0].get("inventoryItem"):
            inv_item_gid = p_vars[0]["inventoryItem"]["id"]
            inv_item_id = inv_item_gid.split("/")[-1]
        elif inv_item_id:
            inv_item_id = inv_item_id.split("/")[-1]

        # 2.3 Fijar inventario exacto en la sucursal activa
        stock_ok = False
        if inv_item_id:
            stock_ok = set_inventory_rest(inv_item_id, stock)

        # 2.4 Verificar si las imágenes se vincularon; si no, llamar productCreateMedia
        media_edges = new_prod.get("media", {}).get("edges", [])
        if len(media_edges) == 0 and media_input:
            res_m = query_shopify(CREATE_MEDIA_MUTATION, {
                "productId": new_prod_id,
                "media": media_input
            })
            m_errs = res_m.get("data", {}).get("productCreateMedia", {}).get("mediaUserErrors", [])
            if not m_errs:
                print("📸(Img vinculadas)", end=" ")
            else:
                print(f"⚠️(Error img: {m_errs})", end=" ")

        success_count += 1
        print(f"✅ OK -> ID: {new_prod_id.split('/')[-1]} | Stock: {stock} ({'OK' if stock_ok else 'WARN'}) | IVA: {'SÍ' if taxable else 'NO'}")

        recreated_results.append({
            "sku": sku,
            "title": title,
            "handle": new_handle,
            "product_id": new_prod_id,
            "price": price,
            "stock": stock,
            "taxable": taxable,
            "images_count": len(images),
            "status": "RECREADO_OK"
        })
        time.sleep(0.1)

    print("\n" + "=" * 70)
    print("📊 RESUMEN FINAL DE RECREACIÓN:")
    print(f"  • Total productos procesados: {len(productos)}")
    print(f"  • Creados con éxito: {success_count}")
    print(f"  • Fallidos: {fail_count}")
    print("=" * 70)

    # Guardar reporte de resultados
    out_file = "resultado_recreacion_73_skus.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump({
            "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
            "total_procesados": len(productos),
            "exitosos": success_count,
            "fallidos": fail_count,
            "detalle": recreated_results
        }, f, indent=2, ensure_ascii=False)
    print(f"💾 Reporte guardado en: {out_file}")

if __name__ == "__main__":
    main()
