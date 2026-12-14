from django.db import transaction
from django.db.models import Exists, OuterRef

from shop.catalog_cache import invalidate_catalog_cache
from shop.models import Group, Product


def _has_visible_products():
    return Exists(Product.objects.visible().filter(group_id=OuterRef("pk")))


def public_groups():
    return Group.objects.filter(_has_visible_products())


def public_group_tree_nodes():
    # Keep the path to a visible subgroup, even if its parent has no products of its own.
    groups = Group.objects.annotate(has_products=_has_visible_products())
    parents = {group.pk: group.parent_id for group in groups}
    keep = set()
    for group in groups:
        if group.has_products:
            current = group.pk
            while current is not None and current not in keep:
                keep.add(current)
                current = parents.get(current)
    return [group for group in groups if group.pk in keep]


def set_catalog_visibility(queryset, *, hidden):
    with transaction.atomic(using=queryset.db):
        changed = list(queryset.select_for_update().exclude(is_hidden=hidden).only("id", "name"))
        if changed:
            queryset.model.objects.using(queryset.db).filter(pk__in=[obj.pk for obj in changed]).update(is_hidden=hidden)
            invalidate_catalog_cache(using=queryset.db)
        return changed
