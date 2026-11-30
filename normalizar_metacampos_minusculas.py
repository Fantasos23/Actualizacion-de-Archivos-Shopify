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

def rest_delete_metafield(meta_numeric_id):
    req = urllib.request.Request(
        f"{REST_BASE_URL}/metafields/{meta_numeric_id}.json",
        headers=HEADERS,
        method="DELETE"
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status in (200, 204)
    except Exception:
        return False

Q_GET_METAS = """
query getMetas($id: ID!) {
  product(id: $id) {
    id
    title
    metafields(first: 30) {
      edges {
        node {
          id
          namespace
          key
          value
          type
        }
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
    print("🔄 NORMALIZANDO METACAMPOS A MINÚSCULAS EN LOS 73 PRODUCTOS")
    print("=" * 70)

    with open("resultado_recreacion_73_skus.json", "r", encoding="utf-8") as f:
        recreados = json.load(f)

    prods = recreados["detalle"]
    total = len(prods)
    corregidos = 0

    TARGET_KEYS = {"Editorial": "editorial", "Categoria": "categoria", "Autor": "autor"}

    for idx, p in enumerate(prods, 1):
        pid = p["product_id"]
        sku = p["sku"]
        title = p["title"]

        print(f"[{idx}/{total}] Normalizando '{title[:30]}' ({sku})...", end=" ", flush=True)

        res = query_shopify(Q_GET_METAS, {"id": pid})
        p_data = res.get("data", {}).get("product")
        if not p_data:
            print("❌ Error consultando producto")
            continue

        meta_edges = p_data.get("metafields", {}).get("edges", [])

        # Detectar metacampos a transformar
        to_set_lowercase = []
        to_delete_ids = []

        existing_keys = {m["node"]["key"]: m["node"] for m in meta_edges if m["node"]["namespace"] == "custom"}

        for old_k, new_k in TARGET_KEYS.items():
            if old_k in existing_keys:
                node = existing_keys[old_k]
                val = node["value"]
                to_set_lowercase.append({
                    "ownerId": pid,
                    "namespace": "custom",
                    "key": new_k,
                    "value": str(val),
                    "type": node.get("type", "single_line_text_field")
                })
                numeric_id = node["id"].split("/")[-1]
                to_delete_ids.append(numeric_id)

        # 1. Crear los metacampos en minúsculas
        if to_set_lowercase:
            res_set = query_shopify(MUT_SET_METAS, {"metafields": to_set_lowercase})
            errs = res_set.get("data", {}).get("metafieldsSet", {}).get("userErrors", [])
            if errs:
                print(f"⚠️ Error creando minúsculas: {errs}", end=" ")

        # 2. Eliminar los metacampos con mayúscula inicial
        del_count = 0
        for m_id in to_delete_ids:
            if rest_delete_metafield(m_id):
                del_count += 1

        corregidos += 1
        print(f"✅ OK ({len(to_set_lowercase)} normalizados a minúsculas, {del_count} eliminados)")
        time.sleep(0.08)

    print("\n" + "=" * 70)
    print(f"🎉 COMPLETADO: Metacampos de {corregidos} productos normalizados a minúsculas.")
    print("=" * 70)

    # Actualizar respaldo_73_skus_shopify.json con las claves en minúsculas
    with open("respaldo_73_skus_shopify.json", "r", encoding="utf-8") as f:
        respaldo = json.load(f)

    for prod in respaldo["productos"]:
        # Metafields dict
        m_dict = prod.get("metafields", {})
        for old_k, new_k in TARGET_KEYS.items():
            full_old = f"custom.{old_k}"
            full_new = f"custom.{new_k}"
            if full_old in m_dict:
                m_dict[full_new] = m_dict.pop(full_old)

        # Metafields raw list
        for m_item in prod.get("metafields_raw", []):
            if m_item.get("namespace") == "custom" and m_item.get("key") in TARGET_KEYS:
                m_item["key"] = TARGET_KEYS[m_item["key"]]

    with open("respaldo_73_skus_shopify.json", "w", encoding="utf-8") as f:
        json.dump(respaldo, f, indent=2, ensure_ascii=False)
    print("💾 Respaldo JSON local 'respaldo_73_skus_shopify.json' actualizado con claves en minúsculas.")

if __name__ == "__main__":
    main()
