from shop.models import Product
from shop.services.public_assets import public_url
from shop.product_presenters import serialize_public_group_summary, serialize_public_product_summary
from shop.seo import build_group_seo
from shop.services.catalog_ranking import ranked
from shop.services.catalog_visibility import group_branch_ids, public_group_tree_nodes


def build_group_tree(groups, city=None):
    id_to_node = {
        group.id: {
            "id": group.id,
            "parent_id": group.parent_id,
            "name": group.name,
            "slug": group.slug,
            "description": group.description,
            "media": public_url(group.media),
            "seo": build_group_seo(group, city=city),
            "children": [],
        }
        for group in groups
    }

    roots = []
    for group in groups:
        node = id_to_node[group.id]
        if group.parent_id and group.parent_id in id_to_node:
            id_to_node[group.parent_id]["children"].append(node)
        else:
            roots.append(node)

    return roots


def build_group_with_products_payload(group, *, city=None):
    nodes = public_group_tree_nodes()
    branch = group_branch_ids(ids=[group.pk], nodes=nodes)
    products = ranked(Product.objects.visible().filter(group_id__in=branch)).select_related(
        "group", "brand"
    ).prefetch_related("media_files")
    products_list = [
        serialize_public_product_summary(product, city=city)
        for product in products
    ]
    category = serialize_public_group_summary(group, city=city)
    if not products_list:
        category["seo"]["robots"] = "noindex,nofollow" if "nofollow" in category["seo"]["robots"].lower() else "noindex,follow"
    elif not (group.seo_description or "").strip():
        brands = sorted({p.brand.name for p in products if p.brand_id})
        if brands:
            category["seo"]["description"] = category["seo"]["og_description"] = (
                f"{group.name}: {', '.join(brands[:5])}. "
                "Сравните характеристики и подберите материалы в Новатех."
            )[:200]
    return {
        "category": category,
        "children": [
            serialize_public_group_summary(child, city=city) for child in nodes if child.parent_id == group.pk
        ],
        "products": products_list,
    }


def build_brand_grouped_products_payload(brand, *, city=None):
    products = (Product.objects.visible().filter(brand=brand).select_related("group", "brand")
                .prefetch_related("media_files").order_by("name", "id"))
    grouped = {}
    group_order = {}
    for product in products:
        if product.group:
            category_key = product.group.slug
            group_order[category_key] = (0, product.group.sort_order, product.group.name.casefold(), product.group_id)
            if category_key not in grouped:
                grouped[category_key] = {
                    **serialize_public_group_summary(product.group, city=city),
                    "products": [],
                }
        else:
            category_key = "uncategorized"
            group_order[category_key] = (1, 0, "", 0)
            if category_key not in grouped:
                grouped[category_key] = {
                    "id": None,
                    "slug": None,
                    "name": None,
                    "parent_id": None,
                    "products": [],
                }

        grouped[category_key]["products"].append(
            serialize_public_product_summary(product, city=city, brand_slug=brand.slug)
        )

    return {
        "brand": {
            "id": brand.id,
            "name": brand.name,
            "slug": brand.slug,
            "media": public_url(brand.media),
        },
        "categories": [grouped[key] for key in sorted(grouped, key=group_order.__getitem__)],
    }
