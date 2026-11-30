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

def set_inventory_rest(inventory_item_id, quantity, retries=3):
    for attempt in range(1, retries + 1):
        try:
            # 1. Tracked True
            req_item = urllib.request.Request(
                f"{REST_BASE_URL}/inventory_items/{inventory_item_id}.json",
                data=json.dumps({"inventory_item": {"id": int(inventory_item_id), "tracked": True}}).encode("utf-8"),
                headers=HEADERS,
                method="PUT"
            )
            try:
                with urllib.request.urlopen(req_item, timeout=15) as resp:
                    pass
            except Exception:
                pass

            # 2. Connect location
            req_conn = urllib.request.Request(
                f"{REST_BASE_URL}/inventory_levels/connect.json",
                data=json.dumps({"location_id": LOCATION_ID, "inventory_item_id": int(inventory_item_id)}).encode("utf-8"),
                headers=HEADERS,
                method="POST"
            )
            try:
                with urllib.request.urlopen(req_conn, timeout=15) as resp:
                    pass
            except Exception:
                pass

            # 3. Set stock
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
            with urllib.request.urlopen(req_set, timeout=15) as resp:
                return resp.status in (200, 201)
        except Exception as e:
            if attempt == retries:
                print(f"⚠️ Error fijando stock para item {inventory_item_id}: {e}")
                return False
            time.sleep(1.5 * attempt)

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
    print("🔄 REANUDANDO CREACIÓN DE PRODUCTOS PENDIENTES (LOTE 58 AL 73)")
    print("=" * 70)

    with open("respaldo_73_skus_shopify.json", "r", encoding="utf-8") as f:
        data = json.load(f)

    with open("resultado_recreacion_73_skus.json", "r", encoding="utf-8") as f:
        current_res = json.load(f)

    # Identificar SKUs ya exitosos
    exitosos_skus = {x["sku"]: x for x in current_res["detalle"] if x.get("status") == "RECREADO_OK"}
    print(f"Productos ya creados exitosamente: {len(exitosos_skus)}")

    productos_a_procesar = [p for p in data["productos"] if p["sku_buscado"] not in exitosos_skus]
    print(f"Productos pendientes a crear: {len(productos_a_procesar)}")

    # 1. Corregir producto 57 (stock) si está presente
    p57 = exitosos_skus.get("9786072130586")
    if p57:
        print("Revisando stock de producto 57 (9786072130586)...")
        # Obtener inventory_item_id de la variante
        try:
            r57 = query_shopify("""
            query getVariant($id: ID!) {
              product(id: $id) {
                variants(first: 1) {
                  edges {
                    node {
                      inventoryItem {
                        id
                      }
                    }
                  }
                }
              }
            }
            """, {"id": p57["product_id"]})
            v_edges = r57.get("data", {}).get("product", {}).get("variants", {}).get("edges", [])
            if v_edges:
                inv_gid = v_edges[0]["node"]["inventoryItem"]["id"]
                inv_num = inv_gid.split("/")[-1]
                ok_stock = set_inventory_rest(inv_num, p57["stock"])
                print(f"Stock de producto 57 corregido: {'OK' if ok_stock else 'WARN'}")
        except Exception as e:
            print(f"Aviso en producto 57: {e}")

    # 2. Procesar pendientes
    nuevos_exitosos = 0
    nuevos_fallidos = 0

    for idx, p in enumerate(productos_a_procesar, 1):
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

        print(f"[{idx}/{len(productos_a_procesar)}] Creando '{title[:32]}' (SKU: {sku}, Stock: {stock}, IVA: {taxable})...", end=" ", flush=True)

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
            nuevos_fallidos += 1
            continue

        new_prod_id = new_prod["id"]
        new_handle = new_prod["handle"]
        v_edges = new_prod.get("variants", {}).get("edges", [])
        new_var_id = v_edges[0]["node"]["id"] if v_edges else None
        inv_item_id = None
        if v_edges and v_edges[0]["node"].get("inventoryItem"):
            inv_item_id = v_edges[0]["node"]["inventoryItem"].get("id")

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
        p_vars = v_res.get("productVariants", [])
        if p_vars and p_vars[0].get("inventoryItem"):
            inv_item_gid = p_vars[0]["inventoryItem"]["id"]
            inv_item_id = inv_item_gid.split("/")[-1]
        elif inv_item_id:
            inv_item_id = inv_item_id.split("/")[-1]

        stock_ok = False
        if inv_item_id:
            stock_ok = set_inventory_rest(inv_item_id, stock)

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

        nuevos_exitosos += 1
        print(f"✅ OK -> ID: {new_prod_id.split('/')[-1]} | Stock: {stock} ({'OK' if stock_ok else 'WARN'}) | IVA: {'SÍ' if taxable else 'NO'}")

        # Guardar en detalle
        exitosos_skus[sku] = {
            "sku": sku,
            "title": title,
            "handle": new_handle,
            "product_id": new_prod_id,
            "price": price,
            "stock": stock,
            "taxable": taxable,
            "images_count": len(images),
            "status": "RECREADO_OK"
        }
        time.sleep(0.12)

    # Actualizar archivo final
    lista_final = list(exitosos_skus.values())
    with open("resultado_recreacion_73_skus.json", "w", encoding="utf-8") as f:
        json.dump({
            "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
            "total_procesados": len(data["productos"]),
            "exitosos": len(lista_final),
            "fallidos": len(data["productos"]) - len(lista_final),
            "detalle": lista_final
        }, f, indent=2, ensure_ascii=False)

    print("\n" + "=" * 70)
    print(f"🎉 PROCESO FINALIZADO:")
    print(f"  • Total en tienda recreados con éxito: {len(lista_final)} de {len(data['productos'])}")
    print("=" * 70)

if __name__ == "__main__":
    main()
